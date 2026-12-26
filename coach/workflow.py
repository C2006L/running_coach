import sqlite3
from datetime import date

from .planner import build_tool_plan
from .prompts import explanation_messages, selection_messages

def build_nodes(model_fn, registry, on_facts):
    def select_tools(state):
        try:
            raw_plan = model_fn(selection_messages(state["question"], state["history"], state["today"]), True)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return {"error": str(exc), "status": "error"}
        return {"raw_plan": raw_plan}

    def validate_plan(state):
        try:
            calls = build_tool_plan(state["raw_plan"], state["question"], today=date.fromisoformat(state["today"]))
        except (ValueError, KeyError, TypeError) as exc:
            return {"error": str(exc), "status": "error"}
        return {"tool_calls": calls}

    def execute_tools(state):
        facts = []
        try:
            for call in state["tool_calls"]:
                facts.append(registry.execute(call))
        except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
            return {"facts": facts, "error": str(exc), "status": "error"}
        on_facts(facts)
        return {"facts": facts}

    def explain(state):
        try:
            answer = model_fn(explanation_messages(state["question"], state["facts"]), False)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            return {"error": str(exc), "status": "error"}
        return {"answer": answer, "status": "ok"}

    return {
        "select_tools": select_tools,
        "validate_plan": validate_plan,
        "execute_tools": execute_tools,
        "explain": explain,
    }

def run_turn(state, nodes):
    current = dict(state)
    for key in ("history", "tool_calls", "facts"):
        if isinstance(state.get(key), list):
            current[key] = list(state[key])
    for name in ("select_tools", "validate_plan", "execute_tools", "explain"):
        update = nodes[name](current)
        current.update(update)
        if current.get("status") == "error":
            break
    return current
