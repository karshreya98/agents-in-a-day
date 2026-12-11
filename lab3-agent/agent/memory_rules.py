"""Long-term memory for Marc: the rules he asks the agent to remember, and the preferences the pipeline learns.

Memory is per ACTOR (the signed-in user). The runtime adapter passes the actor in from trusted
code; the model never chooses it. Everything here reads or writes the managed memory store named
by AGENT_MEMORY_STORE (set by `agentbricks deploy`). In `agentbricks dev` that variable is unset,
so an in-process dictionary stands in: it works for a local chat but is NOT durable.
"""
from __future__ import annotations

import os
import re
from typing import Any

# One memory entry per rule, under this prefix, e.g. /rules/closed-days/mission-friday.md.
RULES_PREFIX = "/rules/closed-days/"
_RULE_LINE = re.compile(r"^(?P<loc>.+?) is closed on (?P<day>[A-Za-z]+)$")

# Memory history (`agentbricks memory changes list`) shows who wrote each entry. The agent tags its
# writes with its own source, and the description says why the entry exists.
AGENT_SOURCE = "MANAGED_MEMORY_ENTRY_SOURCE_TYPE_AGENT"
DREAMER_SOURCE = "MANAGED_MEMORY_ENTRY_SOURCE_TYPE_DREAMER"  # written by the memory pipeline
RULE_DESCRIPTION = "Saved by the agent when Marc asked it to remember a closure rule in chat."

# Dev-only fallback (see module docstring). Keyed by actor, lines like "Mission is closed on Friday".
_LOCAL: dict[str, list[str]] = {}


def _store_id() -> str | None:
    return os.environ.get("AGENT_MEMORY_STORE") or None


def _managed_store():
    from databricks_agentkit.client import AgentKitClient
    from databricks_agentkit.runtime.workspace import workspace_client

    return AgentKitClient(workspace_client()).memory_stores.get(_store_id())


def rule_path(location: str, day: str) -> str:
    """The entry path for one rule, e.g. /rules/closed-days/mission-friday.md."""
    slug = f"{location}-{day}".lower().replace(" ", "-")
    return f"{RULES_PREFIX}{slug}.md"


def _write_managed_rule(actor: str, location: str, day: str, line: str) -> None:
    """Create the rule's entry, tagged as written by the agent. Saving the same rule twice is a no-op."""
    from databricks_agentbricks.errors import AgentCliError

    try:
        _managed_store().add(actor_id=actor, path=rule_path(location, day), content=line,
                             description=RULE_DESCRIPTION, source_type=AGENT_SOURCE)
    except AgentCliError as exc:
        if exc.error_code != "ALREADY_EXISTS":
            raise


def remember_rule(actor: str, location: str, day: str) -> str:
    """Store "<location> is closed on <day>" for this actor. Returns where it was stored."""
    line = f"{location} is closed on {day}"
    if _store_id():
        _write_managed_rule(actor, location, day, line)
        return f"managed memory ({rule_path(location, day)})"
    lines = _LOCAL.setdefault(actor, [])
    if line not in lines:
        lines.append(line)
    return "local dev memory (not durable)"


def _clean(line: str) -> str:
    """One memory line without Markdown bullets or heading marks, e.g. "- Mission is closed on Friday"."""
    return line.strip().lstrip("-*#").strip()


def _memory_lines(actor: str, path_prefix: str | None = None) -> list[str]:
    if not _store_id():
        return []
    found = _managed_store().list(actor_id=actor, path_prefix=path_prefix, page_size=50)
    lines = [line for memory in found for line in (memory.content or "").splitlines()
             if line.strip() and not line.strip().startswith("#")]
    return [_clean(line) for line in lines if _clean(line)]


def load_rules(actor: str) -> list[dict[str, Any]]:
    """Parsed rules, e.g. [{"location": "Mission", "closed_day": "Friday"}].

    The pipeline can consolidate the agent's rule entries into one file under /rules/, so read every
    entry under /rules/ and match on the line's wording, not on its path.
    """
    if _store_id():
        lines = _memory_lines(actor, path_prefix="/rules/")
    else:
        lines = list(_LOCAL.get(actor, []))
    rules = []
    for line in lines:
        m = _RULE_LINE.match(line)
        if m:
            rules.append({"location": m.group("loc").strip(), "closed_day": m.group("day").capitalize()})
    return rules


def load_preferences(actor: str) -> list[str]:
    """Preferences the memory pipeline wrote from what Marc stated in chats.

    Only entries the pipeline wrote (source DREAMER) count. The agent's own rule entries, including
    the consolidated rule file, are read by load_rules instead.
    """
    if not _store_id():
        return []
    lines = []
    for memory in _managed_store().list(actor_id=actor, page_size=50):
        if memory.source_type != DREAMER_SOURCE:
            continue
        for raw in (memory.content or "").splitlines():
            line = _clean(raw)
            if raw.strip() and not raw.strip().startswith("#") and line and not _RULE_LINE.match(line):
                lines.append(line)
    return lines[:5]
