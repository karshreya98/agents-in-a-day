"""Offline tests for the runtime adapter: payload in, assistant message out (no workspace calls)."""
import os
from types import SimpleNamespace

os.environ["AGENT_DRY_RUN"] = "1"
os.environ.pop("AGENT_MEMORY_STORE", None)

import pytest  # noqa: E402
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

from agent import agent as marc  # noqa: E402
from agent import dispatch, memory_rules  # noqa: E402
from databricks_agentkit.langgraph import thread_config  # noqa: E402
from runtime import adapter  # noqa: E402


class FakeContext:
    def __init__(self, session_id):
        self.session_id = session_id
        self.request_auth = None
        self.events = []

    async def emit(self, event):
        self.events.append(event)
        return len(self.events)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(marc, "_graph", dispatch.build_graph(checkpointer=MemorySaver()))
    memory_rules._LOCAL.clear()


async def test_chat_payload_becomes_an_assistant_message():
    ctx = FakeContext("adapter-chat-1")
    result = await adapter.invoke(
        {"messages": [{"role": "user", "content": "Build my dispatch plan"}],
         "actor": "marc@example.com"}, ctx)
    assert result["status"] == "completed"
    assert result["output"][0]["role"] == "assistant"
    assert "CBM-003" in result["output"][0]["content"]
    assert ctx.events and ctx.events[0]["type"] == "message"


async def test_session_id_is_required():
    class NoSession(FakeContext):
        def __init__(self):
            super().__init__(None)

    with pytest.raises(ValueError):
        await adapter.invoke({"messages": [{"role": "user", "content": "hi"}]}, NoSession())


async def test_actor_defaults_to_session_when_not_sent():
    ctx = FakeContext("solo-session")
    result = await adapter.invoke({"messages": [{"role": "user", "content": "approve CBM-003"}]}, ctx)
    assert "build my dispatch plan" in result["output"][0]["content"].lower()


class FakeUserAuth:
    """Stands in for the runtime's RequestAuthContext: Databricks says whom the user token belongs to."""

    def __init__(self, user_name):
        self.user_name = user_name

    def client_for(self, mode):
        assert mode == "user"
        return SimpleNamespace(current_user=SimpleNamespace(me=lambda: SimpleNamespace(user_name=self.user_name)))

    def namespace(self, kind, value):
        return f"ns:{self.user_name}:{kind}:{value}"


@pytest.fixture
def actors_seen(monkeypatch):
    seen = []

    async def fake_turn(text, *, session_id, actor, fork=None):
        seen.append(actor)
        return "ok"

    monkeypatch.setattr(marc, "handle_turn", fake_turn)
    return seen


CHAT = {"messages": [{"role": "user", "content": "Build my dispatch plan"}]}


async def test_signed_in_user_is_the_actor_and_payload_actor_is_ignored(actors_seen):
    ctx = FakeContext("verified-1")
    ctx.request_auth = FakeUserAuth("marc.real@example.com")
    await adapter.invoke({**CHAT, "actor": "someone-else@example.com"}, ctx)
    assert actors_seen == ["marc.real@example.com"]


async def test_deployed_without_a_verified_user_fails_closed(monkeypatch, actors_seen):
    monkeypatch.setenv("DATABRICKS_APP_NAME", "agent-bricks-marc-test")
    ctx = FakeContext("deployed-1")
    with pytest.raises(adapter.ActorError, match=r"\[auth\.user\]"):
        await adapter.invoke({**CHAT, "actor": "someone-else@example.com"}, ctx)
    assert actors_seen == []


async def test_local_dev_without_user_auth_keeps_the_payload_actor(monkeypatch, actors_seen):
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    await adapter.invoke({**CHAT, "actor": "dev@example.com"}, FakeContext("dev-1"))
    assert actors_seen == ["dev@example.com"]


async def test_local_dev_without_user_auth_defaults_actor_to_session(monkeypatch, actors_seen):
    monkeypatch.delenv("DATABRICKS_APP_NAME", raising=False)
    await adapter.invoke(CHAT, FakeContext("dev-session-2"))
    assert actors_seen == ["dev-session-2"]


async def test_failed_identity_check_is_a_clear_error(actors_seen):
    class Broken:
        def client_for(self, mode):
            raise RuntimeError("token expired")

    with pytest.raises(adapter.ActorError, match="Could not verify"):
        await adapter.verified_actor(Broken())


async def test_identity_check_with_no_user_is_rejected():
    with pytest.raises(adapter.ActorError, match="no user"):
        await adapter.verified_actor(FakeUserAuth(""))


# --- what-if: copy the chat, plan in the copy, leave the original alone -------------------------

WHAT_IF = "What if we leave out Mission? Keep my original plan."


async def test_what_if_plans_in_a_copy_and_leaves_the_original_chat_alone():
    calls = []

    async def fork(public_id):
        calls.append(public_id)
        return f"stored-{public_id}"

    original, actor = "orig-chat", "marc.real@example.com"
    await marc.handle_turn("Build my dispatch plan", session_id=original, actor=actor)
    reply = await marc.handle_turn(WHAT_IF, session_id=original, actor=actor, fork=fork)

    assert len(calls) == 1 and calls[0].startswith("what-if-")
    assert calls[0] in reply and "Your original chat is unchanged" in reply
    original_values = await marc._values(thread_config(original, actor))
    copy_values = await marc._values(thread_config(f"stored-{calls[0]}", actor))
    mission = lambda values: next(r for r in values["ranked"] if r["location"] == "Mission")
    assert not mission(original_values).get("skip_reason")
    assert mission(copy_values)["skip_reason"] == "left out by your what-if"


async def test_approving_a_left_out_store_in_the_copy_is_refused():
    async def fork(public_id):
        return f"stored-{public_id}"

    actor = "marc.real@example.com"
    await marc.handle_turn("Build my dispatch plan", session_id="orig-2", actor=actor)
    reply = await marc.handle_turn(WHAT_IF, session_id="orig-2", actor=actor, fork=fork)
    copy_id = reply.split("**")[1]
    refused = await marc.handle_turn("approve CBM-003", session_id=f"stored-{copy_id}", actor=actor)
    assert "won't raise an order" in refused


async def test_what_if_without_a_managed_session_store_explains_itself():
    reply = await marc.handle_turn(WHAT_IF, session_id="dev-what-if", actor="dev@example.com")
    assert "deployed app" in reply


async def test_what_if_names_a_store_to_leave_out():
    async def fork(public_id):
        raise AssertionError("no fork without a store to leave out")

    reply = await marc.handle_turn("What if we leave out?", session_id="no-store", actor="a@example.com", fork=fork)
    assert "Tell me which store" in reply


def test_router_sends_what_if_to_its_own_intent_not_the_same_chat_plan():
    from agent import router

    intent = router.route(WHAT_IF)
    assert intent.name == "what_if"
    assert intent.excluded == ["Mission"]
    assert router.route("Plan without Mission").name == "dispatch_plan"


class FakeSessionStores:
    """Records the calls the adapter makes to the managed session store."""

    def __init__(self, log):
        self.log = log

    def get(self, name):
        self.log.append(("store", name))
        return FakeStore(self.log)


class FakeStore:
    def __init__(self, log):
        self.log = log

    def add(self, *, actor_id, session_id, metadata):
        self.log.append(("add", actor_id, session_id, metadata))

    def get(self, session_id):
        return FakeSource(self.log, session_id)


class FakeSource:
    def __init__(self, log, source_id):
        self.log, self.source_id = log, source_id

    def fork(self, *, actor_id, session_id, metadata):
        self.log.append(("fork", self.source_id, session_id, actor_id, metadata))


async def test_fork_copies_the_chat_for_the_verified_user_under_the_runtime_namespace(monkeypatch):
    log = []

    class FakeClient:
        def __init__(self, _ws):
            self.session_stores = FakeSessionStores(log)

    monkeypatch.setattr(adapter, "AgentKitClient", FakeClient)
    monkeypatch.setattr(adapter, "workspace_client", lambda: object())
    monkeypatch.setattr(adapter, "resolve_session_store", lambda: "marc-store")

    auth = FakeUserAuth("marc.real@example.com")
    stored = await adapter._forker(auth, "ns-source-chat", "marc.real@example.com")("what-if-abc12345")

    target = "ns:marc.real@example.com:session:what-if-abc12345"
    assert stored == target
    assert ("store", "marc-store") in log
    assert ("add", "marc.real@example.com", "what-if-abc12345", {"client": "agentbricks-demo-ui"}) in log
    assert ("fork", "ns-source-chat", target, "marc.real@example.com",
            {"public_session_id": "what-if-abc12345", "client": "agentbricks-what-if"}) in log
