from langgraph.graph import END, START, StateGraph

from .state import TurnState

def build_graph(nodes):
    builder = StateGraph(TurnState)
    for name in ('select_tools', 'validate_plan', 'execute_tools', 'explain'):
        builder.add_node(name, nodes[name])
    builder.add_edge(START, 'select_tools')
    def route(state):
        return 'error' if state['status'] == 'error' else 'ok'
    builder.add_conditional_edges('select_tools', route,
                                  {'ok': 'validate_plan', 'error': END})
    builder.add_conditional_edges('validate_plan', route,
                                  {'ok': 'execute_tools', 'error': END})
    builder.add_conditional_edges('execute_tools', route,
                                  {'ok': 'explain', 'error': END})
    builder.add_edge('explain', END)
    return builder.compile()
