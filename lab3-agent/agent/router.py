"""Deterministic intent routing for one chat message (no model call, so it is testable offline).

It answers three questions: what does Marc want (intent), which machine or store, and which day.
Each intent maps to one path in `agent.py`. Nothing here decides *who* the memory belongs to;
that comes from the signed-in user in the runtime adapter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import dispatch, fleet

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_WEEKDAY_RE = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b",
                         re.IGNORECASE)
_EXCLUDE_WORDS = ("without", "excluding", "except", "skip", "leave out", "minus")


@dataclass
class Intent:
    name: str                       # help | dispatch_plan | explain | approve | reject | remember | qa
    machine_id: str | None = None
    day: str | None = None          # the plan's day, or the day of a remembered rule
    excluded: list[str] = field(default_factory=list)   # what-if: locations to leave out
    rule_location: str | None = None
    qa_genie: str | None = None     # "sales" or "maintenance"


def today() -> str:
    """The weekday the plan is for when Marc doesn't name one (UTC, so it is the same everywhere)."""
    return datetime.now(timezone.utc).strftime("%A")


def weekday(text: str) -> str | None:
    m = _WEEKDAY_RE.search(text)
    return m.group(1).capitalize() if m else None


def locations(text: str) -> list[str]:
    t = text.lower()
    return [loc for loc in fleet.LOCATIONS if loc.lower() in t]


def route(text: str) -> Intent:
    t = text.lower().strip()
    mid = dispatch.canonical_id(text)

    if "approve" in t or ("create" in t and "order" in t):
        return Intent("approve", machine_id=mid)
    if "reject" in t or "decline" in t:
        return Intent("reject", machine_id=mid)
    if t.startswith("remember") or " is closed" in t or "never dispatch" in t:
        locs = locations(text)
        return Intent("remember", day=weekday(text),
                      rule_location=locs[0] if locs else None)
    if "what if" in t or "what-if" in t:
        # Checked before the plan rules: a what-if must never change this chat's own plan.
        return Intent("what_if", day=weekday(text) or today(), excluded=locations(text))
    if t.startswith("why") or "explain" in t:
        return Intent("explain", machine_id=mid)
    if ("plan" in t or "dispatch" in t) and any(w in t for w in _EXCLUDE_WORDS):
        return Intent("dispatch_plan", day=weekday(text) or today(), excluded=locations(text))
    if "dispatch" in t or "plan" in t or "prioriti" in t or "build" in t:
        return Intent("dispatch_plan", day=weekday(text) or today())
    if any(k in t for k in ("revenue", "sales", "profit", "store")):
        return Intent("qa", qa_genie="sales")
    if any(k in t for k in ("fault", "unresolved", "machine", "broken")):
        return Intent("qa", qa_genie="maintenance")
    return Intent("help")
