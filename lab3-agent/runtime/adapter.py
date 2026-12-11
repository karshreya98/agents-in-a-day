"""Translate an Agent Bricks invocation into one Marc turn, and the reply back into a message.

- Session: `session_id` is the chat. It keys the LangGraph thread, so one chat = one plan.
- Actor: whose memory rules apply. It is the signed-in user as Databricks verifies them, never a
  value the client sends. The deployed app turns on user sign-in with `[auth.user]` in agent.toml.
  The runtime then passes the caller's own credentials in `context.request_auth`, and
  `verified_actor` asks Databricks who that token belongs to. A payload `actor` field is ignored.
  Only local `agentbricks dev` without `[auth.user]` uses the payload's actor (or the session ID).
  A deployed app with no verified user refuses the request. See AGENTKIT_CONTRACT.md.
"""

import asyncio
import os
from typing import Any

from agent import agent as marc
from databricks_agentkit import InvocationContext
from databricks_agentkit.client import AgentKitClient
from databricks_agentkit.langgraph import start_trace
from databricks_agentkit.runtime.tool_manifest import resolve_session_store
from databricks_agentkit.runtime.workspace import workspace_client

# The chat app's Sessions card lists plain session records made with this client tag, and "Open"
# sends their ID. Copies made here carry `public_session_id`, which hides them from that list.
_UI_CLIENT = "agentbricks-demo-ui"
_WHAT_IF_CLIENT = "agentbricks-what-if"


def _fork_chat(auth: Any, source_session_id: str, actor: str, public_id: str) -> str:
    """Copy the verified user's chat into a session the chat app can open. Returns the copy's stored ID.

    The copy lives at `auth.namespace("session", public_id)`, the same ID the runtime derives when the
    app receives `public_id` as `session_id`. So the app's Open button continues the copy.
    """
    store_name = resolve_session_store()
    if not store_name:
        raise RuntimeError("No session store is bound, so a what-if chat cannot be made.")
    store = AgentKitClient(workspace_client()).session_stores.get(store_name)
    # A plain record the Sessions card lists (its "Open" sends `public_id`).
    store.add(actor_id=actor, session_id=public_id, metadata={"client": _UI_CLIENT})
    target = auth.namespace("session", public_id)
    store.get(source_session_id).fork(
        actor_id=actor,
        session_id=target,
        metadata={"public_session_id": public_id, "client": _WHAT_IF_CLIENT},
    )
    return target


def _forker(auth: Any, source_session_id: str, actor: str):
    async def fork(public_id: str) -> str:
        return await asyncio.to_thread(_fork_chat, auth, source_session_id, actor, public_id)

    return fork


class ActorError(RuntimeError):
    """The request has no trusted identity, so its memory and sessions cannot be scoped to a user."""


def is_deployed() -> bool:
    # Databricks Apps sets DATABRICKS_APP_NAME; `agentbricks dev` does not.
    return bool(os.getenv("DATABRICKS_APP_NAME"))


async def verified_actor(auth: Any) -> str:
    """The signed-in user's email, as Databricks reports it for the caller's own token.

    `auth` is the runtime's `RequestAuthContext`. Its user token comes from the Apps sign-in, so the
    answer is the platform's, not the request body's. Shared with runtime/ui.py so both agree.
    """

    def _me() -> str:
        return auth.client_for("user").current_user.me().user_name or ""

    try:
        user = await asyncio.to_thread(_me)
    except Exception as exc:
        raise ActorError("Could not verify the signed-in user for this request.") from exc
    if not user:
        raise ActorError("Databricks returned no user for this request's sign-in.")
    return user


def _payload(value: Any) -> dict[str, Any]:
    if isinstance(value, list):
        return {"messages": value}
    if not isinstance(value, dict):
        raise ValueError("input must be a message list or an object")
    return value


def _session_id(context: InvocationContext) -> str:
    value = context.session_id
    if not isinstance(value, str) or not value:
        raise ValueError("session_id must be provided as a top-level invocation field")
    return value


async def _actor(payload: dict[str, Any], session_id: str, context: InvocationContext) -> str:
    auth = getattr(context, "request_auth", None)
    if auth is not None:
        # Trusted identity. Any `actor` in the payload is deliberately not read.
        return await verified_actor(auth)
    if is_deployed():
        raise ActorError(
            "This deployed agent has no verified user, so it cannot scope memory or sessions. "
            "Turn on user sign-in: add `[auth.user]` with `required = true` to agent.toml, then redeploy."
        )
    # Local `agentbricks dev` without [auth.user] only: nothing is verified, so the payload decides.
    actor = payload.get("actor") or session_id
    if not isinstance(actor, str) or not actor:
        raise ValueError("actor must be a non-empty string")
    return actor


def _latest_user_text(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("text"), str):
        return payload["text"].strip()
    for message in reversed(payload.get("messages") or []):
        if isinstance(message, dict) and message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                return " ".join(p.get("text", "") for p in content if isinstance(p, dict)).strip()
    return ""


async def _turn(value: Any, context: InvocationContext) -> dict:
    payload = _payload(value)
    session_id = _session_id(context)
    actor = await _actor(payload, session_id, context)
    text = _latest_user_text(payload)

    # Only a verified user gets a fork (a managed-session copy). Local dev has no managed sessions.
    auth = getattr(context, "request_auth", None)
    fork = _forker(auth, session_id, actor) if auth is not None else None

    with start_trace(name="invoke", inputs={"message": text}, session_id=session_id) as span:
        reply = await marc.handle_turn(text, session_id=session_id, actor=actor, fork=fork)
        if span is not None:
            span.set_outputs({"reply": reply})

    message = {"role": "assistant", "content": reply}
    await context.emit({"type": "message", "message": message})
    return {"output": [message], "status": "completed"}


async def invoke(value: Any, context: InvocationContext) -> dict:
    return await _turn(value, context)


async def recover(value: Any, context: InvocationContext) -> dict:
    # Re-running a turn is safe: plans have no side effects, and approving the same machine twice
    # is a no-op in `dispatch.execute` (at-least-once delivery).
    return await _turn(value, context)
