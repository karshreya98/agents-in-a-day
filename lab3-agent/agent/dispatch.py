"""Marc's dispatch agent as an explicit LangGraph StateGraph (the control flow you own).

    assess -> score -> approval_gate <-> execute
                       (interrupt)     (write-back, only after approval)

- `assess` loads the fleet (which machines have unresolved faults, and what they are worth).
- `score` ranks machines with plain Python, applies the rules Marc stated (memory), the what-if
  exclusions, and his past decisions, and drafts a message for each machine worth dispatching.
- `approval_gate` calls `interrupt()`: the graph PAUSES here and its state is checkpointed.
  Marc's "approve CBM-003" resumes it. Nothing is written before that.
- `execute` raises the service order for an approved machine, or records a rejection.

The checkpointer decides WHERE the paused graph is kept. It is `checkpointer()` from
`databricks_agentkit.langgraph`: the managed Session Store when one is bound (deploy),
in-process memory in `agentbricks dev`. Each conversation is one LangGraph thread (the session).
"""
from __future__ import annotations

import functools
import re
from typing import Any, Optional, TypedDict

import mlflow
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import fleet

# Marc's scoring policy: deterministic Python, not a prompt the model might ignore.
FAULT_WEIGHT = 4.0          # points per unresolved fault
REVENUE_WEIGHT = 1.0        # points per $1,000/wk of revenue at risk
DISPATCH_THRESHOLD = 10.0   # a machine must score at least this to make the plan


class PlanState(TypedDict, total=False):
    dispatch_day: str                 # e.g. "Friday"
    excluded_locations: list[str]     # what-if: "plan without Mission"
    rules: list[dict[str, str]]       # rules Marc stated, loaded from memory by trusted code
    preferences: list[str]            # learned preferences shown to Marc (display only)
    fleet: list[dict[str, Any]]
    ranked: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    executed: list[dict[str, Any]]    # service orders raised in this conversation
    rejected: list[str]               # machine ids Marc rejected in this conversation
    summary: str
    decision: Optional[dict[str, Any]]


# --- Tracing: one span per node, nested under the request's root `invoke` span -----
# Each node opens its own span. Autolog is off (see agent.py `configure`), so each node appears once.
# The `approval_gate` node raises GraphInterrupt as normal control flow to pause the graph. We
# catch it inside the span so the pause isn't logged as an error, then re-raise it.
def _traced_node(name: str):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(state: PlanState) -> dict:
            with mlflow.start_span(name=name, span_type="CHAIN") as span:
                span.set_inputs(dict(state))
                try:
                    out = fn(state)
                except GraphInterrupt as pause:
                    span.set_outputs({"status": "paused for human approval"})
                    _pause = pause
                else:
                    span.set_outputs(out)
                    return out
            raise _pause
        return wrapper
    return decorator


def priority(row: dict[str, Any]) -> float:
    return round(FAULT_WEIGHT * row["unresolved_faults"]
                 + REVENUE_WEIGHT * row["revenue_at_risk"] / 1000, 2)


# --- Nodes -----------------------------------------------------------------
@_traced_node("assess")
def assess(state: PlanState) -> dict:
    """Load which machines have unresolved faults and what each store is worth."""
    return {"fleet": fleet.load_fleet()}


@_traced_node("score")
def score(state: PlanState) -> dict:
    """Rank machines, apply Marc's rules and decisions, and draft messages."""
    day = (state.get("dispatch_day") or "").lower()
    excluded = {loc.lower() for loc in state.get("excluded_locations", [])}
    closed = {r["location"].lower() for r in state.get("rules", [])
              if r.get("closed_day", "").lower() == day}
    serviced_ids = {e.get("machine_id") for e in state.get("executed", [])}
    rejected = set(state.get("rejected", []))

    ranked = sorted(state["fleet"], key=priority, reverse=True)
    actions = []
    for row in ranked:
        row["priority_score"] = priority(row)
        row["serviced"] = row["machine_id"] in serviced_ids
        row["skip_reason"] = None
        loc = row["location"].lower()
        if loc in excluded:
            row["skip_reason"] = "left out by your what-if"
        elif loc in closed:
            row["skip_reason"] = f"closed on {state.get('dispatch_day')} (your rule)"
        elif row["machine_id"] in rejected:
            row["skip_reason"] = "you rejected it earlier"
        if row["serviced"] or row["skip_reason"]:
            continue
        if row["unresolved_faults"] and row["priority_score"] >= DISPATCH_THRESHOLD:
            row["draft_message"] = _draft_message(row)
            row["needs_approval"] = True
            actions.append(row)

    summary = (f"{len(ranked)} machines assessed, "
               f"{len(actions)} recommended for {state.get('dispatch_day') or 'dispatch'}"
               + (f" ({len(serviced_ids)} already serviced)." if serviced_ids else "."))
    return {"ranked": ranked, "actions": actions, "summary": summary}


@_traced_node("approval_gate")
def approval_gate(state: PlanState) -> dict:
    """Human-in-the-loop interrupt: the graph pauses here until Marc approves or rejects."""
    decision = interrupt({
        "summary": state.get("summary", ""),
        "actions": state.get("actions", []),
        "executed": state.get("executed", []),
    })
    return {"decision": decision or {}}


@_traced_node("execute")
def execute(state: PlanState) -> dict:
    """The accountable action. Reached only after Marc decides at the gate.

    Approve raises one service order. Reject records the decision. Either way the plan in state is
    updated, so the next look at the plan shows the machine as done or dropped.
    """
    decision = state.get("decision") or {}
    mid = decision.get("machine_id")
    executed = list(state.get("executed", []))
    rejected = list(state.get("rejected", []))
    if decision.get("decision") == "reject":
        if mid and mid not in rejected:
            rejected.append(mid)
        return {"rejected": rejected, "decision": None,
                **_drop_from_plan(state, mid, reason="you rejected it")}
    if not any(e.get("machine_id") == mid for e in executed):  # approving twice is a no-op
        row = next((r for r in state.get("ranked", []) if r["machine_id"] == mid), None)
        if row is not None and not row.get("skip_reason"):
            fault_code = row["fault_code"] or "UNSPEC"
            part_id = fleet.recommended_part(row["fault_code"])
            level = "High" if row["priority_score"] >= 12 else "Medium"
            notes = (f"[{level}] {row['unresolved_faults']} unresolved fault(s) at "
                     f"{row['location']}. ${row['revenue_at_risk']:,}/wk at risk. "
                     f"Raised from Marc's dispatch agent.")
            executed.append(fleet.create_service_order(mid, fault_code, part_id, notes))
    return {"executed": executed, "decision": None,
            **_drop_from_plan(state, mid, serviced=True)}


def _drop_from_plan(state: PlanState, mid: str | None, *, reason: str | None = None,
                    serviced: bool = False) -> dict:
    """Return the plan with `mid` marked done (serviced) or dropped (skip_reason) and out of actions."""
    ranked = []
    for row in state.get("ranked", []):
        row = dict(row)
        if row["machine_id"] == mid:
            row["serviced"] = row.get("serviced") or serviced
            row["skip_reason"] = reason or row.get("skip_reason")
        ranked.append(row)
    actions = [a for a in state.get("actions", []) if a["machine_id"] != mid]
    return {"ranked": ranked, "actions": actions}


def _draft_message(row: dict[str, Any]) -> str:
    mgr = row["manager"]["name"]
    return (f"Hi {mgr}, {row['machine_id']} at {row['location']} has "
            f"{row['unresolved_faults']} unresolved fault(s)"
            + (f" (code {row['fault_code']})" if row["fault_code"] else "")
            + f". Estimated ${row['revenue_at_risk']:,}/wk at risk. "
            + "I'm raising a service order. Please confirm access for the technician.")


# --- Graph -----------------------------------------------------------------
def _after_gate(state: PlanState) -> str:
    # Both approve and reject go through execute, which records the decision.
    return "execute" if state.get("decision") else END


def build_graph(checkpointer=None):
    g = StateGraph(PlanState)
    for name, fn in [("assess", assess), ("score", score),
                     ("approval_gate", approval_gate), ("execute", execute)]:
        g.add_node(name, fn)
    g.add_edge(START, "assess")
    g.add_edge("assess", "score")
    g.add_edge("score", "approval_gate")
    g.add_conditional_edges("approval_gate", _after_gate, {"execute": "execute", END: END})
    g.add_edge("execute", "approval_gate")
    return g.compile(checkpointer=checkpointer)


# --- Chat-facing helpers (used by agent.py) -------------------------------
_MACHINE_RE = re.compile(r"CBM[-\s]?0*(\d{1,3})", re.IGNORECASE)


def canonical_id(text: str | None) -> str | None:
    if not text:
        return None
    m = _MACHINE_RE.search(text)
    return f"CBM-{int(m.group(1)):03d}" if m else None


def format_plan(plan: dict[str, Any], rules_applied: list[str], preferences: list[str],
                day: str) -> str:
    ranked = plan.get("ranked", [])
    if not ranked:
        return "No machines to assess right now."
    lines = [f"**Dispatch plan for {day}** — {plan.get('summary', '')}", ""]
    for i, row in enumerate(ranked, 1):
        if row.get("serviced"):
            flag = " ✅ **service order already raised**"
        elif row.get("skip_reason"):
            flag = f" ⏸️ **skipped**: {row['skip_reason']}"
        elif row.get("needs_approval"):
            flag = " ⚠️ **needs approval**"
        else:
            flag = ""
        lines.append(
            f"**{i}. {row['machine_id']} — {row['location']}** · score "
            f"{row['priority_score']}{flag}\n"
            f"   - {row['unresolved_faults']} unresolved fault(s)"
            + (f", code {row['fault_code']}" if row.get("fault_code") else "")
            + f" · ${row.get('revenue_at_risk', 0):,}/wk at risk")
        if row.get("draft_message") and not row.get("serviced"):
            lines.append(f"   - _Draft to {row['manager']['name']}:_ {row['draft_message']}")
    if rules_applied:
        lines += ["", "**Rules applied from memory:** " + "; ".join(rules_applied)]
    if preferences:
        lines += ["", "**Preferences the memory pipeline learned from your chats:** "
                  + "; ".join(preferences)]
    staged = [r["machine_id"] for r in plan.get("actions", [])]
    if staged:
        lines += ["", f"Reply **\"approve {staged[0]}\"** to raise the service order, or "
                      f"**\"reject {staged[0]}\"** to drop it. Nothing is written until you decide."]
    elif any(r.get("serviced") for r in ranked):
        lines += ["", "Every machine that needed dispatch has a service order raised, "
                      "or is skipped. Nothing left to approve."]
    return "\n".join(lines)


def format_order(order: dict[str, Any]) -> str:
    status = order.get("status")
    if status == "exists":
        return (f"**{order.get('order_id')}** was already raised for "
                f"**{order.get('machine_id')}**. I didn't create a duplicate.")
    if status != "created":
        return f"I couldn't raise that order: {order.get('reason', 'unknown error')}."
    return (f"✅ Service order **{order.get('order_id')}** created for "
            f"**{order.get('machine_id')}** (part {order.get('part_id')}). "
            "It was written only after your approval.")


__all__ = ["PlanState", "build_graph", "canonical_id", "format_plan", "format_order",
           "priority", "Command"]
