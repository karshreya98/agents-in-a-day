"""Seed one past chat in which Marc mentions a dispatch preference in passing.

Why this exists: the memory pipeline learns from sessions that already exist, and a new workshop
project has none. This script writes one past chat into the session store named in this project's
agent.toml, under the actor you pass (your signed-in email). The chat is a plain transcript of
`user` and `assistant` messages, which is what the pipeline reads. (The agent's own checkpoint
records are binary and are not readable as conversation.)

What it plants: Marc says, in passing and without asking the agent to remember anything, that E-07
pump faults usually go first for him. Nothing tells the agent to save it, so only the memory
pipeline can pick it up. The pipeline extracts preferences a person states in a chat. It does not
infer habits from approve and reject clicks alone.

Run it from your own marc-<firstname>-agent folder (the one `agentbricks init` created):
  uv run python scripts/seed_marc_history.py --actor <your-email> --profile <your-profile>
The script refuses to run from any other folder, so it cannot write into another project's store.
"""
from __future__ import annotations

import argparse
import tomllib
import uuid
from pathlib import Path

from databricks.sdk import WorkspaceClient

# Each chat: (user message, assistant reply) pairs, in order. One chat is enough. The preference is
# a remark inside an ordinary conversation, not an instruction to save anything.
PAST_CHATS = [
    [("Morning. Before the plan: E-07 pump faults stop the line, so they usually go first for me.",
      "Noted. Here is your plan."),
     ("Build my dispatch plan",
      "Plan ready. CBM-003 and CBM-009 (E-07) are at the top.")],
]


def _project_dir() -> Path:
    """The current folder, which must be the project `agentbricks init` created for this participant."""
    here = Path.cwd()
    agent_toml = here / "agent.toml"
    if not agent_toml.is_file():
        raise SystemExit("No agent.toml in this folder. cd into your marc-<firstname>-agent folder and run again.")
    with agent_toml.open("rb") as f:
        deployment = tomllib.load(f)["agent"]["deployment_name"]
    if here.name != f"{deployment}-agent":
        raise SystemExit(
            f"This folder is {here.name!r}, but its agent.toml deploys {deployment!r}. "
            f"Run the seed from your own {deployment}-agent folder."
        )
    return here


def _store_name(project: Path) -> str:
    with (project / "agent.toml").open("rb") as f:
        return tomllib.load(f)["session_store"]["name"]


def seed(actor: str, profile: str) -> None:
    project = _project_dir()
    store = _store_name(project)
    print(f"Seeding session store {store!r} for actor {actor!r}")
    w = WorkspaceClient(profile=profile)
    sessions_path = f"/api/2.0/agents/session-stores/{store}/sessions"
    for number, chat in enumerate(PAST_CHATS, start=1):
        session_id = f"seed-stated-{actor.split('@')[0]}-{uuid.uuid4().hex[:8]}"
        w.api_client.do("POST", sessions_path, query={"session_id": session_id},
                        body={"actor_id": actor})
        items = []
        for user_text, reply in chat:
            items.append({"data": {"role": "user", "content": user_text}})
            items.append({"data": {"role": "assistant", "content": reply}})
        w.api_client.do("POST", f"{sessions_path}/{session_id}/items:append", body={"items": items})
        print(f"session {number}/{len(PAST_CHATS)}: {session_id}  ({len(chat)} exchanges)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--actor", required=True, help="Marc's identity: the signed-in user's email")
    parser.add_argument("--profile", required=True, help="Databricks CLI profile for your workspace")
    args = parser.parse_args()
    seed(args.actor, args.profile)
