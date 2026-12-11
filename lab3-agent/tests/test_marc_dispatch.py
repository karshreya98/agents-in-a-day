"""Offline tests for Marc's dispatch agent (sample-data mode, in-memory checkpointer).

No workspace calls: AGENT_DRY_RUN=1, no AGENT_MEMORY_STORE, and a MemorySaver instead of the
managed Session Store. Run with:  uv run pytest
"""
import os

import pytest
from langgraph.checkpoint.memory import MemorySaver

os.environ["AGENT_DRY_RUN"] = "1"
os.environ.pop("AGENT_MEMORY_STORE", None)

from agent import agent as marc  # noqa: E402
from agent import dispatch, memory_rules, router  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    """Each test gets its own graph with an in-memory checkpointer and empty local memory."""
    monkeypatch.setattr(marc, "_graph", dispatch.build_graph(checkpointer=MemorySaver()))
    memory_rules._LOCAL.clear()
    yield


async def _say(text, session="chat-1", actor="marc@example.com"):
    return await marc.handle_turn(text, session_id=session, actor=actor)


async def _values(session="chat-1"):
    from databricks_agentkit.langgraph import thread_config

    return (await marc.graph().aget_state(thread_config(session, "marc@example.com"))).values


# --- ranking and the approval gate --------------------------------------------

async def test_plan_ranks_by_policy_and_pauses_for_approval():
    reply = await _say("Build my dispatch plan for Thursday")
    values = await _values()
    ranked = [r["machine_id"] for r in values["ranked"]]
    assert ranked[0] == "CBM-003"
    assert values["ranked"][0]["priority_score"] == 20.2  # 4*3 + 8200/1000
    assert [a["machine_id"] for a in values["actions"]] == ["CBM-003", "CBM-009", "CBM-001"]
    assert "Nothing is written until you decide" in reply


async def test_approve_raises_one_order_and_is_idempotent():
    await _say("Build my dispatch plan")
    first = await _say("approve CBM-003")
    again = await _say("approve CBM-003")
    values = await _values()
    assert [e["machine_id"] for e in values["executed"]] == ["CBM-003"]
    assert "SO-DRYRUN-CBM-003" in first
    assert "already raised" in again


async def test_reject_drops_machine_and_writes_nothing():
    await _say("Build my dispatch plan")
    reply = await _say("reject CBM-009")
    values = await _values()
    assert values["rejected"] == ["CBM-009"]
    assert values.get("executed", []) == []
    assert "Rejected" in reply
    assert "CBM-009" not in [a["machine_id"] for a in values["actions"]]


async def test_approve_without_a_plan_asks_for_one():
    reply = await _say("approve CBM-003", session="fresh-chat")
    assert "build my dispatch plan" in reply.lower()


# --- rules from memory ----------------------------------------------------------

async def test_closure_rule_applies_on_that_day_only():
    await _say("Mission is closed Fridays, never dispatch there on Fridays", session="a")
    friday = await _say("Build my dispatch plan for Friday", session="b")
    values = await _values("b")
    mission = next(r for r in values["ranked"] if r["location"] == "Mission")
    assert mission["skip_reason"].startswith("closed on Friday")
    assert "Mission left out" in friday
    assert "CBM-003" not in [a["machine_id"] for a in values["actions"]]

    await _say("Build my dispatch plan for Thursday", session="c")
    thursday = await _values("c")
    assert thursday["ranked"][0]["skip_reason"] is None


async def test_rule_is_per_actor():
    await _say("Mission is closed Fridays", session="a", actor="marc@example.com")
    await _say("Build my dispatch plan for Friday", session="other", actor="sara@example.com")
    values = await _values("other")
    assert not any(r["skip_reason"] and r["skip_reason"].startswith("closed")
                   for r in values["ranked"])


async def test_approving_a_rule_skipped_store_is_refused():
    await _say("Mission is closed Fridays", session="a")
    await _say("Build my dispatch plan for Friday", session="b")
    reply = await _say("approve CBM-003", session="b")
    assert "won't raise" in reply
    assert (await _values("b")).get("executed", []) == []


class _FakeStore:
    """Stands in for a managed memory store and records what the agent writes to it."""

    def __init__(self, existing=False):
        self.calls = []
        self.existing = existing

    def add(self, **kwargs):
        from databricks_agentbricks.errors import AgentCliError

        self.calls.append(kwargs)
        if self.existing:
            raise AgentCliError("already exists", error_code="ALREADY_EXISTS")


def _use_fake_store(monkeypatch, store):
    monkeypatch.setattr(memory_rules, "_store_id", lambda: "store-id")
    monkeypatch.setattr(memory_rules, "_managed_store", lambda: store)


async def test_agent_rule_write_is_tagged_as_agent_with_a_reason(monkeypatch):
    store = _FakeStore()
    _use_fake_store(monkeypatch, store)
    await _say("Mission is closed Fridays", session="chat-7")
    (kwargs,) = store.calls
    assert kwargs["source_type"] == memory_rules.AGENT_SOURCE
    assert kwargs["path"] == "/rules/closed-days/mission-friday.md"
    assert kwargs["content"] == "Mission is closed on Friday"
    assert kwargs["description"] == memory_rules.RULE_DESCRIPTION
    assert "session_id" not in kwargs  # the managed memory API does not keep a session link


async def test_saving_the_same_rule_again_is_a_no_op(monkeypatch):
    store = _FakeStore(existing=True)
    _use_fake_store(monkeypatch, store)
    reply = await _say("Mission is closed Fridays", session="chat-7")
    assert "Mission is closed on Fridays" in reply
    assert len(store.calls) == 1


AGENT = "MANAGED_MEMORY_ENTRY_SOURCE_TYPE_AGENT"
DREAMER = "MANAGED_MEMORY_ENTRY_SOURCE_TYPE_DREAMER"


class _Entry:
    def __init__(self, path, content, source_type):
        self.path, self.content, self.source_type = path, content, source_type


class _ReadStore:
    """Lists entries like the managed store: path_prefix filters, no prefix returns everything."""

    def __init__(self, entries):
        self.entries = entries

    def list(self, *, actor_id, path_prefix=None, page_size=None, **_):
        return [e for e in self.entries if path_prefix is None or e.path.startswith(path_prefix)]


async def test_rules_survive_the_pipeline_consolidating_them(monkeypatch):
    # After a memory pipeline run, the agent's rules can sit in one consolidated file under /rules/,
    # and the pipeline's preference lives beside it. Both must still be read.
    store = _ReadStore([
        _Entry("/rules/closed-days.md",
               "# Closure rules\n- Mission is closed on Friday\n- North Beach is closed on Sunday", AGENT),
        _Entry("/rules/dispatch-priorities.md",
               "# Dispatch priorities\n\n- E-07 pump faults stop the line, so sim usually wants them first.", DREAMER),
    ])
    _use_fake_store(monkeypatch, store)
    assert memory_rules.load_rules("sim") == [
        {"location": "Mission", "closed_day": "Friday"},
        {"location": "North Beach", "closed_day": "Sunday"},
    ]
    assert memory_rules.load_preferences("sim") == [
        "E-07 pump faults stop the line, so sim usually wants them first.",
    ]


# --- what-if branches are independent sessions ----------------------------------

async def test_what_if_in_a_separate_chat_leaves_the_original_plan_intact():
    await _say("Build my dispatch plan", session="original")
    await _say("Plan without Mission", session="what-if")
    original = await _values("original")
    branch = await _values("what-if")
    assert next(r for r in original["ranked"] if r["location"] == "Mission")["skip_reason"] is None
    assert next(r for r in branch["ranked"] if r["location"] == "Mission")["skip_reason"] == \
        "left out by your what-if"


# --- routing ----------------------------------------------------------------------

@pytest.mark.parametrize("text,intent", [
    ("approve CBM-003", "approve"),
    ("Reject CBM-009 please", "reject"),
    ("Why is CBM-003 ranked first?", "explain"),
    ("Build my dispatch plan", "dispatch_plan"),
    ("plan without Mission", "dispatch_plan"),
    ("Mission is closed Fridays, never dispatch there on Fridays", "remember"),
    ("What's the weekly revenue by store?", "qa"),
    ("hello there", "help"),
])
def test_router_intents(text, intent):
    assert router.route(text).name == intent


def test_what_if_extracts_locations_and_day():
    intent = router.route("Plan for Friday without Mission and Richmond")
    assert intent.day == "Friday"
    assert intent.excluded == ["Mission", "Richmond"]


def test_canonical_machine_ids():
    assert dispatch.canonical_id("approve cbm 3") == "CBM-003"
    assert dispatch.canonical_id("CBM-011") == "CBM-011"
    assert dispatch.canonical_id("no machine here") is None
