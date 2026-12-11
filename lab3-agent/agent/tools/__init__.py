"""Local LangChain tools (none in Lab 3).

Marc's agent routes every message through the deterministic graph in `agent/dispatch.py`, so it
has no model-called tools. The Lab 3 tools (memory and Genie) are wired in `agent/agent.py` and
`agent/memory_rules.py`. `runtime/ui.py` reads `all_tools()` for the Tools pane.
"""


def all_tools() -> list:
    return []
