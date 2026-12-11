"""Marc's dispatch agent, turn by turn: route the message, then run the matching graph path.

The runtime adapter (`runtime/adapter.py`) calls `handle_turn` with the session ID and the actor
it resolved from the signed-in user. This module decides what to do with the message and keeps
the conversation state in the LangGraph checkpointer (see `dispatch.py`).
"""
from __future__ import annotations

import uuid

from langgraph.types import Command

from databricks_agentkit.langgraph import checkpointer, thread_config
from databricks_agentkit.runtime import configure_tracing

from . import dispatch, fleet, memory_rules, router

# The chat app's model picker needs a default. This agent is deterministic and never calls a model,
# so the value is only a label for the UI.
MODEL = "system.ai.claude-sonnet-5-5"

HELP = (
    "I'm Marc's dispatch agent. Try:\n"
    "- **\"Build my dispatch plan\"**, or **\"plan for Friday\"**: rank the machines to service\n"
    "- **\"Plan without Mission\"**: a what-if that leaves one store out\n"
    "- **\"Why is CBM-003 ranked first?\"**: explain a machine's score\n"
    "- **\"Approve CBM-003\"** or **\"Reject CBM-003\"**: decide on a machine in the plan\n"
    "- **\"Mission is closed Fridays, never dispatch there on Fridays\"**: a rule I'll remember\n"
    "- **\"What's the weekly revenue by store?\"**: a question for the sales data"
)

_graph = None


def graph():
    """One compiled graph per process, using the configured checkpointer (session store or memory)."""
    global _graph
    if _graph is None:
        _graph = dispatch.build_graph(checkpointer=checkpointer())
    return _graph


def configure() -> None:
    """Call once at startup, after the environment is loaded (see runtime/main.py).

    Tracing is set up without LangChain autolog. `dispatch.py` opens one span per node itself. With
    autolog on as well, every node is recorded twice, and the approval pause shows up as an error.
    """
    configure_tracing()


async def _values(cfg) -> dict:
    return (await graph().aget_state(cfg)).values


async def _has_plan(cfg) -> bool:
    return bool((await _values(cfg)).get("ranked"))


async def _build_plan(cfg, *, day: str, excluded: list[str], actor: str) -> dict:
    """Run assess -> score and pause at the approval gate. Rules come from memory (trusted code)."""
    await graph().ainvoke({
        "dispatch_day": day,
        "excluded_locations": excluded,
        "rules": memory_rules.load_rules(actor),
        "preferences": memory_rules.load_preferences(actor),
    }, cfg)
    return await _values(cfg)


def _rules_applied(values: dict) -> list[str]:
    return [f"{row['location']} left out: {row['skip_reason']}"
            for row in values.get("ranked", []) if str(row.get("skip_reason") or "").startswith("closed")]


async def _what_if(intent, *, actor: str, fork) -> str:
    """Copy this chat into a new session, then plan the what-if in the copy. This chat is untouched."""
    if not intent.excluded:
        return "Tell me which store to leave out, for example **\"What if we leave out Mission?\"**."
    if fork is None:
        return ("A what-if chat is made in the deployed app, where chats are managed sessions. "
                "Here, say **\"plan without Mission\"** to see that what-if in this chat.")
    what_if_id = f"what-if-{uuid.uuid4().hex[:8]}"
    stored = await fork(what_if_id)  # the runtime adapter copies this chat for the verified user
    values = await _build_plan(thread_config(stored, actor), day=intent.day or router.today(),
                               excluded=intent.excluded, actor=actor)
    left_out = " and ".join(intent.excluded)
    skipped = [r["location"] for r in values.get("ranked", []) if r.get("location") in intent.excluded]
    return (f"Made a what-if chat, **{what_if_id}**, from this plan with **{left_out}** left out "
            f"({len(skipped)} machine(s) skipped there). Your original chat is unchanged. Open "
            f"**{what_if_id}** from the **Sessions** card in the app, and approve in it to see the "
            "stores you left out refused.")


async def handle_turn(text: str, *, session_id: str, actor: str, fork=None) -> str:
    """One chat message. `fork` is an async callable(public_id) -> stored session ID, supplied by the
    runtime adapter for a verified user (None locally). It is how a what-if gets its own chat."""
    cfg = thread_config(session_id, actor)
    intent = router.route(text)

    if intent.name == "help":
        return HELP

    if intent.name == "qa":
        return fleet.answer_question(text)

    if intent.name == "what_if":
        return await _what_if(intent, actor=actor, fork=fork)

    if intent.name == "remember":
        if not intent.rule_location or not intent.day:
            return ("I can remember a closure rule if it names a store and a day, e.g. "
                    "**\"Mission is closed Fridays\"**.")
        where = memory_rules.remember_rule(actor, intent.rule_location, intent.day)
        return (f"Got it. I'll remember that **{intent.rule_location} is closed on "
                f"{intent.day}s**, and apply it in every new chat. Saved to: {where}.")

    if intent.name == "dispatch_plan":
        values = await _build_plan(cfg, day=intent.day or router.today(),
                                   excluded=intent.excluded, actor=actor)
        return dispatch.format_plan(values, _rules_applied(values), values.get("preferences", []),
                                    intent.day or router.today())

    if intent.name == "explain":
        if not await _has_plan(cfg):
            await _build_plan(cfg, day=router.today(), excluded=[], actor=actor)
        values = await _values(cfg)
        mid = intent.machine_id
        row = next((r for r in values["ranked"] if r["machine_id"] == mid), None)
        if row is None:
            return f"I don't have {mid or 'that machine'} in the current plan."
        rank = values["ranked"].index(row) + 1
        return (f"**{mid} ({row['location']})** is ranked #{rank} with score "
                f"**{row['priority_score']}**: {row['unresolved_faults']} unresolved fault(s) → "
                f"{4.0 * row['unresolved_faults']:g} pts, plus ${row['revenue_at_risk']:,}/wk at risk "
                f"→ {row['revenue_at_risk'] / 1000:g} pts. Formula: 4·faults + revenue/1000.")

    if intent.name in ("approve", "reject"):
        if not await _has_plan(cfg):
            return ("I don't have a dispatch plan in progress for this chat. Say "
                    "**\"build my dispatch plan\"** first, then approve or reject a machine.")
        values = await _values(cfg)
        mid = intent.machine_id
        row = next((r for r in values["ranked"] if r["machine_id"] == mid), None)
        if row is None:
            return f"{mid or 'That machine'} isn't in the current plan."
        if intent.name == "approve" and row.get("skip_reason"):
            return (f"I won't raise an order for {mid}: it's {row['skip_reason']}. "
                    "Reject it, or ask for a plan without that store.")
        already = any(e.get("machine_id") == mid for e in values.get("executed", []))
        await graph().ainvoke(Command(resume={"machine_id": mid, "decision": intent.name}), cfg)
        if intent.name == "reject":
            return (f"Rejected **{mid}**. It's dropped from this chat's plan and won't be "
                    "recommended again here.")
        order = next((e for e in (await _values(cfg)).get("executed", [])
                      if e.get("machine_id") == mid), None)
        if order is None:
            return f"I couldn't raise an order for {mid}."
        return dispatch.format_order(dict(order, status="exists" if already else order.get("status")))

    return HELP
