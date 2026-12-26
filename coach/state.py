from typing import TypedDict

class TurnState(TypedDict):
    question: str
    history: list[str]
    today: str
    raw_plan: str | None
    tool_calls: list[dict]
    facts: list[dict]
    answer: str | None
    error: str | None
    status: str

def new_turn(question, history, today):
    return {
        "question": question,
        "history": list(history),
        "today": str(today),
        "raw_plan": None,
        "tool_calls": [],
        "facts": [],
        "answer": None,
        "error": None,
        "status": "pending",
    }
