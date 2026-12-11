# Databricks notebook source
# MAGIC %md
# MAGIC # 🤖 Lab 3 — Marc's Agent Learns How Marc Works
# MAGIC
# MAGIC **Persona: Marc** &nbsp;·&nbsp; **Agent Bricks CLI · Agent Runtime · Managed sessions · Managed memory**
# MAGIC
# MAGIC Marc's dispatch agent already plans the week and waits for his approval before it raises a service order.
# MAGIC In this lab you build it yourself with the **Agent Bricks CLI**, deploy it, and then add one capability at a time:
# MAGIC it keeps a paused plan safe through a restart, lets Marc test a what-if in its own chat, remembers a rule Marc
# MAGIC asks it to remember, and picks up a preference Marc mentioned in passing in an earlier chat.
# MAGIC
# MAGIC 📘 Reference: [**Agent Bricks CLI**](https://docs.databricks.com/aws/en/agents/custom-agents/agent-bricks-cli) · [**Agent Runtime**](https://docs.databricks.com/aws/en/agents/deploy/agent-runtime) · [**Managed sessions**](https://docs.databricks.com/aws/en/agents/agent-memory/managed-sessions) · [**Managed memory**](https://docs.databricks.com/aws/en/agents/agent-memory/managed-memory)

# COMMAND ----------

# MAGIC %md
# MAGIC ### 🎯 Learning Objectives
# MAGIC
# MAGIC By the end of this lab you will be able to:
# MAGIC
# MAGIC - **Scaffold** a LangGraph agent project with the `agentbricks` CLI and run it locally.
# MAGIC - **Deploy** it as a Databricks app and prove that a paused approval survives a restart.
# MAGIC - Use **managed sessions** to keep each conversation's state, and **fork** a session for a what-if.
# MAGIC - Use **managed memory** so a rule Marc asks the agent to remember applies in a brand-new chat.
# MAGIC - Run the **memory pipeline** over a past chat, so it writes a preference Marc stated in passing, and read the **memory history** that shows who wrote each memory.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Key concepts
# MAGIC
# MAGIC | Term | What it means here |
# MAGIC |---|---|
# MAGIC | **Agent Bricks CLI** (`agentbricks`) | The command-line tool that scaffolds, runs, deploys and inspects an agent. It is separate from the `databricks` CLI. |
# MAGIC | **Agent Runtime** | Hosts your agent as a Databricks app and handles each request, including streaming and recovery. |
# MAGIC | **Session** | One conversation (one chat). The session store keeps its transcript and the agent's paused state. |
# MAGIC | **Session store** | The managed store that holds sessions. It is what lets a paused approval survive a restart. |
# MAGIC | **Fork (what-if)** | A copy of a chat, made by the agent, that you can change without touching the original. |
# MAGIC | **Memory** | Facts about a person that carry across chats. Each memory belongs to one actor (here, Marc). |
# MAGIC | **Memory pipeline** | A job that reads past chats and writes memories from what was said in them. Its writes are marked as written by the pipeline. |
# MAGIC | **Memory history** | The log of who wrote each memory (the agent or the pipeline), when, and the request or pipeline run behind it. |

# COMMAND ----------

# MAGIC %md
# MAGIC ### Introduction
# MAGIC
# MAGIC Labs 1 and 2 gave Marc the signal: the Maintenance Genie you built in Lab 1 answers *which machines have
# MAGIC unresolved faults*, and Lab 2 turned the technicians' PDF reports into rows. What Marc still lacks is a
# MAGIC **decision**: rank the machines by what they cost him, draft a message to each store manager, and raise a
# MAGIC service order only after he approves it.
# MAGIC
# MAGIC The dispatch planner is an explicit **LangGraph** pipeline you can read node by node:
# MAGIC
# MAGIC `assess → score → approval_gate ⇄ execute`
# MAGIC
# MAGIC The `approval_gate` **pauses** the graph until Marc replies "approve CBM-003". Nothing is written before that.
# MAGIC
# MAGIC > 📝 &nbsp;**Sample data.** The agent runs on Sunny Bay sample data that mirrors what the Lab 1 Genie agents
# MAGIC > return, so this lab needs no Genie spaces, catalog or SQL warehouse. The service order it raises is a
# MAGIC > dry-run that writes nothing to your tables. Lab 4 governs the model and tool services an agent like this uses.

# COMMAND ----------

# MAGIC %md
# MAGIC > ⚠️ &nbsp;**Before you start**
# MAGIC > - **Agent Bricks CLI is in Beta.** This lab was verified with **`databricks-agentbricks` 0.11.0**. Install that exact version.
# MAGIC > - **Preview features.** Managed sessions and managed memory need the *Agent Memory Sessions* preview on your workspace. If the commands in Steps 2 to 5 fail with a "preview" or "not enabled" error, stop and tell your facilitator.
# MAGIC > - **Your own copy.** Each participant deploys a separate app, named `marc-<firstname>` (lowercase, no spaces, 12 characters or fewer after `marc-`). The app is `agent-bricks-marc-<firstname>` and must not collide with anyone else's.
# MAGIC > - **Standard workspace.** Free Edition is not needed for this lab.
# MAGIC > - **Terminal.** The commands below run in a terminal on your laptop with the Databricks CLI signed in. A laptop is the path verified for this lab.
# MAGIC > - **Put `--profile` before the command.** Every `agentbricks` command in this lab takes your profile before the subcommand, for example `agentbricks --profile <your-profile> deploy --source .`. The CLI's own "Next steps" hints leave `--profile` out, so add it yourself.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 1: Scaffold the agent and run it locally
# MAGIC
# MAGIC The Agent Bricks CLI creates a ready-to-run project. You then copy Marc's dispatch code into it.
# MAGIC
# MAGIC **1.** Install the CLI (pinned version):
# MAGIC ```bash
# MAGIC uv tool install databricks-agentbricks==0.11.0
# MAGIC agentbricks --version
# MAGIC ```
# MAGIC
# MAGIC **2.** Sign in with your workspace profile if you have not already: `databricks auth login --profile <your-profile>`.
# MAGIC
# MAGIC **3.** Create your project. Replace `<firstname>` and `<your-profile>`:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> init --name marc-<firstname> marc-<firstname>-agent
# MAGIC cd marc-<firstname>-agent
# MAGIC ```
# MAGIC `init` also writes your profile into a local `.env`, so the project knows which workspace to call.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step1_init_output.png" width="680" style="border-radius:8px" alt="agentbricks init output: the scaffolded project summary and the project folder listing">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **4.** Copy Marc's dispatch code into the project. This replaces the template's generic agent with the graph,
# MAGIC the memory and session wiring, and the offline tests. It does **not** copy `agent.toml` or `.env`, and
# MAGIC `app.yaml` holds no workspace values, so your stores, trace experiment and deployment name stay the ones `init` created:
# MAGIC ```bash
# MAGIC cp -R ../lab3-agent/agent ../lab3-agent/runtime ../lab3-agent/scripts ../lab3-agent/tests ../lab3-agent/app.yaml ../lab3-agent/pyproject.toml .
# MAGIC ```
# MAGIC
# MAGIC > 📝 &nbsp;Run this from the `marc-<firstname>-agent` folder, with the `lab3-agent` folder from this repo beside it.
# MAGIC > If your Git folder lives somewhere else, change the `../lab3-agent` path.
# MAGIC
# MAGIC **5.** Open `agent/dispatch.py` and find the four nodes and the edges between them. This is the control flow you
# MAGIC will test and deploy. The `approval_gate` node calls `interrupt()`, which pauses the graph.
# MAGIC
# MAGIC **6.** Install the project's packages. The first time takes about 2 minutes:
# MAGIC ```bash
# MAGIC uv sync
# MAGIC ```
# MAGIC
# MAGIC **7.** Start the agent locally, and wait for the ready line `✔ Agent is running`:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> dev --no-prepare-environment
# MAGIC ```
# MAGIC Open **http://localhost:8000** and try:
# MAGIC ```
# MAGIC Build my dispatch plan
# MAGIC ```
# MAGIC ```
# MAGIC approve CBM-003
# MAGIC ```
# MAGIC Stop the server with `Ctrl+C` when you are done.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step1_dev_ready.png" width="680" style="border-radius:8px" alt="agentbricks dev output with the ready line Agent is running at http://localhost:8000">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC > 💡 &nbsp;**TIP (this network): `--no-prepare-environment`.** On the network this lab was verified on, the package mirror
# MAGIC > does not have `gradio==4.44.0`, so `agentbricks dev` cannot build its own environment. That is why step 6 runs `uv sync`
# MAGIC > first and step 7 reuses it. Always run `uv sync` before `dev --no-prepare-environment` on a new project: until
# MAGIC > the packages are installed, the chat page returns an HTTP 500 error for a couple of minutes. If `dev` builds fine
# MAGIC > on your network without the flag, you can drop it, but keep `uv sync`.
# MAGIC
# MAGIC > 📝 &nbsp;**What local means.** `agentbricks dev` runs on your laptop. The conversation and the paused plan are
# MAGIC > kept in memory only, and managed memory is off. You will see that difference in Step 2.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 2: Turn on sign-in, deploy it, and prove an approval survives a restart
# MAGIC
# MAGIC **1.** Turn on sign-in for the app. Open `agent.toml` and add these two lines at the end of the file:
# MAGIC ```toml
# MAGIC [auth.user]
# MAGIC required = true
# MAGIC ```
# MAGIC This tells Databricks to check who is calling the app on every request. The agent then uses your verified email as
# MAGIC your actor, so your memory and chats belong to you. A chat message cannot change that. Without these lines, a deployed
# MAGIC agent refuses to answer rather than guess whose memory to use.
# MAGIC
# MAGIC > 📝 &nbsp;**One-time consent screen.** The first time you open the app in your browser, Databricks shows a consent
# MAGIC > screen that asks you to allow the app to use your sign-in. Read it, then click **Allow**. You see it once for this app.
# MAGIC >
# MAGIC > 📝 &nbsp;If you have already allowed Databricks Apps in this workspace, Databricks may skip this screen, and the app opens straight away.
# MAGIC
# MAGIC **2.** Send the agent's traces to Unity Catalog. A trace is the record of one chat: each step the agent ran, with its
# MAGIC inputs and outputs. Storing traces in a schema you own lets you read the span tree (see the **Observability & Feedback**
# MAGIC deep dive). Use the catalog from Lab 0 (default `sunny_bay_roastery`) as `<catalog>`, and create your own schema in it:
# MAGIC ```sql
# MAGIC CREATE SCHEMA IF NOT EXISTS <catalog>.marc_<firstname>_traces;
# MAGIC ```
# MAGIC
# MAGIC > ⚠️ &nbsp;**Your catalog needs writable storage.** Test it first, then drop the test table:
# MAGIC > `CREATE TABLE <catalog>.marc_<firstname>_traces.write_test AS SELECT 1 AS ok;` and then
# MAGIC > `DROP TABLE <catalog>.marc_<firstname>_traces.write_test;`. If the create fails with
# MAGIC > `403 Forbidden error from cloud storage provider`, tell your facilitator before you go on.
# MAGIC
# MAGIC Then create the trace experiment and bind it to your agent. Run both in your project folder:
# MAGIC ```bash
# MAGIC uv run python scripts/create_trace_experiment.py --catalog <catalog> --schema marc_<firstname>_traces --name /Shared/agentbricks_traces/marc-<firstname>-uc --profile <your-profile>
# MAGIC agentbricks --profile <your-profile> tracing bind --experiment-name /Shared/agentbricks_traces/marc-<firstname>-uc
# MAGIC ```
# MAGIC
# MAGIC > 📝 &nbsp;**Use a new experiment name.** Unity Catalog links only to an experiment that has no traces yet, so do not
# MAGIC > reuse the experiment that `init` named in `agent.toml`. `tracing bind` writes your new name into `agent.toml`.
# MAGIC
# MAGIC **3.** Deploy the agent to Databricks Apps. The first deploy takes about 3 to 5 minutes:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> deploy --source .
# MAGIC ```

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step2_deploy_output.png" width="680" style="border-radius:8px" alt="agentbricks deploy output: the app URL, the memory and session stores, and the access grants">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **4.** Give the app access to your trace schema. Find the app's service principal ID, then run two grants in a SQL editor.
# MAGIC The deploy already gave the app write access to the four trace tables. These two grants let it reach the catalog and schema:
# MAGIC ```bash
# MAGIC databricks apps get agent-bricks-marc-<firstname> --profile <your-profile>
# MAGIC ```
# MAGIC Copy the value of `service_principal_client_id` from the output, then run:
# MAGIC ```sql
# MAGIC GRANT USE CATALOG ON CATALOG <catalog> TO `<service-principal-client-id>`;
# MAGIC GRANT USE SCHEMA ON SCHEMA <catalog>.marc_<firstname>_traces TO `<service-principal-client-id>`;
# MAGIC ```
# MAGIC The output lists your app URL, your memory store, your session store, and the trace experiment. The CLI creates
# MAGIC those stores for you. Their names are in `agent.toml`: run `grep -A1 "session_store" agent.toml` to see yours.
# MAGIC You do not create a Lakebase project.
# MAGIC
# MAGIC **5.** Open the app URL. If the consent screen appears, click **Allow**. Start a new chat and send **`Build my dispatch plan`**.
# MAGIC Marc's plan appears, with CBM-003 at the top and the message *needs approval*. The app takes your identity from your
# MAGIC sign-in, not from anything in the chat, so your memory and chats are kept under your email.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step2_plan_needs_approval.png" width="680" style="border-radius:8px" alt="Marc's dispatch plan in the deployed app, with CBM-003 at the top marked needs approval">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **6.** Restart the app from the CLI, and wait for it to come back:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> deployments stop agent-bricks-marc-<firstname> -y
# MAGIC agentbricks --profile <your-profile> deployments start agent-bricks-marc-<firstname>
# MAGIC agentbricks --profile <your-profile> deployments wait agent-bricks-marc-<firstname>
# MAGIC ```
# MAGIC
# MAGIC > 💡 &nbsp;**TIP.** `wait` can return a little before the app is ready. If the chat or the next command returns
# MAGIC > `HTTP 503 Databricks App Not Available`, wait a minute and check that `agentbricks --profile <your-profile> deployments get agent-bricks-marc-<firstname>`
# MAGIC > shows **Running**. Then try again.
# MAGIC
# MAGIC **7.** Go back to **the same chat** and send **`approve CBM-003`**. The service order is raised
# MAGIC (`SO-DRYRUN-CBM-003` in sample mode). The plan survived the restart.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step2_approve_after_restart.png" width="680" style="border-radius:8px" alt="The same chat after the restart: approve CBM-003 raises the service order SO-DRYRUN-CBM-003">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC > ⚠️ &nbsp;**Use the same chat.** The plan belongs to one conversation. A new chat starts with no plan, and the agent
# MAGIC > says so. Step 3 uses a new chat on purpose.
# MAGIC
# MAGIC **What we verified about why it survived.** We ran the same test twice on the same code:
# MAGIC
# MAGIC | Build | Session store bound? | Result after restart |
# MAGIC |---|---|---|
# MAGIC | Your deploy from this step (with the `[auth.user]` lines from task 1) | **Yes** | `approve CBM-003` creates the order |
# MAGIC | The same code with the session store unbound | **No** | "I don't have a dispatch plan in progress for this chat" |
# MAGIC
# MAGIC So the paused plan is kept by the **session store**. The Agent Runtime records each request, but it does not keep
# MAGIC the paused graph on its own. This is the key takeaway of Step 2.
# MAGIC
# MAGIC > 🛠️ &nbsp;**Facilitator note (open question).** We confirmed this with one restart per build. We did not test a
# MAGIC > restart with a crash in the middle of a write. Do not claim more than this table shows.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 3: Managed sessions — plan in one chat, what-if in a copy
# MAGIC
# MAGIC Every chat is a managed **session** in your session store. A **what-if** is a copy of your chat that the agent
# MAGIC makes for you. You can change the copy without touching the plan you are working on.
# MAGIC
# MAGIC **1.** Start a **new** chat. Do not use the chat from Step 2, because you already approved CBM-003 there. Send
# MAGIC **`Build my dispatch plan`**. Read the plan, but **do not approve or reject anything** in this chat yet.
# MAGIC
# MAGIC **2.** In the **same** chat, send:
# MAGIC ```
# MAGIC What if we leave out Mission? Keep my original plan.
# MAGIC ```
# MAGIC The agent copies this chat into a new session, plans the what-if in the copy, and replies with the copy's name,
# MAGIC such as `what-if-1a2b3c4d`. Your original chat does not change.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step3_whatif_reply.png" width="680" style="border-radius:8px" alt="The agent's reply to the what-if request, naming the copy what-if-462f03a5">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **3.** In the app, open the **Sessions** card and click the what-if's name (`what-if-…`). In that chat, send
# MAGIC **`approve CBM-003`**. The agent refuses: CBM-003 is *left out by your what-if*. The copy's plan does not include Mission.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step3_sessions_whatif.png" width="680" style="border-radius:8px" alt="The Sessions card in the app, with the what-if session listed by its what-if name">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **4.** Back in the **original** chat, send **`Build my dispatch plan`** again. CBM-003 is still *needs approval*.
# MAGIC The original is untouched.
# MAGIC
# MAGIC > 📝 &nbsp;**Ask for a what-if in words, not a plan.** "What if … Keep my original plan" makes a copy. A plain
# MAGIC > "Plan without Mission" changes the plan in the chat you send it in, because every plan request sets that chat's
# MAGIC > exclusions. Use "What if" when you want to keep the original.
# MAGIC
# MAGIC > 🛠️ &nbsp;**Facilitator note.** We checked the copy through the app's own session calls (list, open, and history),
# MAGIC > signed in as the participant. We also checked the Sessions card in a browser on the demo deployment. The Sessions card also lists the
# MAGIC > runtime's internal IDs for the original chats. Opening one of those does not continue that chat, so participants
# MAGIC > should open only the `what-if-…` entry.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 4: Managed memory — a rule Marc asks for applies in a new chat
# MAGIC
# MAGIC Sessions hold one conversation. **Memory** holds facts that should outlive it.
# MAGIC
# MAGIC **1.** In a new chat, ask the agent to remember the rule:
# MAGIC ```
# MAGIC Remember: Mission is closed Fridays, never dispatch there on Fridays
# MAGIC ```
# MAGIC The agent confirms and saves the rule to your memory store as its own entry, at
# MAGIC `/rules/closed-days/mission-friday.md`. The agent is the writer, because you asked it to remember.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step4_rule_saved.png" width="680" style="border-radius:8px" alt="The agent confirms the rule and saves it to managed memory at /rules/closed-days/mission-friday.md">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **2.** Open a **brand-new** chat and send:
# MAGIC ```
# MAGIC Build my dispatch plan for Friday
# MAGIC ```
# MAGIC Mission is *skipped: closed on Friday (your rule)*, and the plan's **Rules applied from memory** line says why.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step4_friday_mission_skipped.png" width="680" style="border-radius:8px" alt="The Friday dispatch plan in a new chat, with Mission skipped and the rule listed under Rules applied from memory">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **3.** Ask for a different day, `Build my dispatch plan for Thursday`. Mission is back in the plan, because the
# MAGIC rule only applies on Fridays.
# MAGIC
# MAGIC > 📝 &nbsp;**Where the scope comes from.** The memory belongs to the signed-in actor (your email). The agent
# MAGIC > reads that value in its own code. The model never chooses whose memory it reads or writes.
# MAGIC
# MAGIC > ⚠️ &nbsp;This rule is stored against your actor (your verified email) in your memory store.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 5: Seed a past chat, then run the memory pipeline
# MAGIC
# MAGIC Step 4 saved a rule because Marc **asked** the agent to remember it, in that moment. This step is different. The
# MAGIC memory pipeline runs **later and offline**, reads past chats, and writes what Marc **said**, with no "remember"
# MAGIC instruction anywhere in the chat. The seeded chat plants exactly that: Marc mentions a dispatch preference in
# MAGIC passing, and the agent does not save anything.
# MAGIC
# MAGIC **1.** Seed the past chat. Run this from **your own** `marc-<firstname>-agent` folder, with your email and profile:
# MAGIC ```bash
# MAGIC uv run python scripts/seed_marc_history.py --actor <your-email> --profile <your-profile>
# MAGIC ```
# MAGIC You should see `session 1/1: seed-stated-…`. The script refuses to run from any other folder, so it cannot
# MAGIC write into another project's store. It writes into the session store named in your `agent.toml`.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step5_seed_output.png" width="680" style="border-radius:8px" alt="The seed script output: one session written to the session store">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **2.** Create a memory pipeline over your session store and memory store. It is manual, so it runs only when you start it.
# MAGIC Replace the placeholders with your stores (both names are in `agent.toml`):
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory pipeline create --memory-store <your-memory-store> --session-store <your-session-store> --model system.ai.claude-sonnet-5-5 --display-name marc-<firstname>-learning
# MAGIC ```
# MAGIC The command prints the pipeline's resource name, `memory-pipelines/<id>`. Use that name in the next commands.
# MAGIC
# MAGIC **3.** Start **one** run:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory pipeline run memory-pipelines/<id>
# MAGIC ```
# MAGIC It prints `State RUNNING` and the run's resource name, `memory-pipelines/<id>/runs/<run-id>`. Do not start a second
# MAGIC run while one is going. The CLI refuses it.
# MAGIC
# MAGIC **4.** Check the run until it reports `State SUCCEEDED`. Run this command every few minutes:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory pipeline runs get memory-pipelines/<id>/runs/<run-id>
# MAGIC ```

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step5_pipeline_succeeded.png" width="680" style="border-radius:8px" alt="The memory pipeline run report with State SUCCEEDED and one entry written">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC **5.** See what Marc's memory now holds:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory entries list --store <your-memory-store> --actor-id <your-email>
# MAGIC ```
# MAGIC You should see a new entry, written by the pipeline, that records the E-07 pump-fault preference Marc mentioned in
# MAGIC the seeded chat. The pipeline chooses the entry's path, so yours may differ from the example. In our run it was
# MAGIC `/memories/preferences/dispatch-priorities.md`. The next dispatch plan shows it under **Preferences the memory pipeline learned from your chats**.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step5_learned_preferences.png" width="680" style="border-radius:8px" alt="The dispatch plan with the section Preferences the memory pipeline learned from your chats">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC > 📝 &nbsp;**What the pipeline learns.** It learns what a person **says** in a chat. The seeded remark was not an
# MAGIC > instruction to save anything, and the pipeline still picked it up. It does not infer a habit from approve and reject
# MAGIC > clicks alone. Do not expect it to learn your clicks.
# MAGIC
# MAGIC > ⏱️ &nbsp;**Runs take time.** A run takes a few minutes, sometimes up to about 25. The CLI shows `RUNNING` the whole
# MAGIC > time. Start the run, then do Step 6 once it reports `SUCCEEDED`.
# MAGIC
# MAGIC > 🛠️ &nbsp;**Facilitator note.** In our tests, chats with approve and reject decisions only produced no memories, and
# MAGIC > steering instructions did not make the pipeline infer a habit. Only plain user and assistant transcripts are readable:
# MAGIC > an agent checkpoint session is not. A run also reads every chat in the session store, including the Lab 3 chats
# MAGIC > (Steps 2 to 4), so it may also tidy the rules you saved (see Step 6).

# COMMAND ----------

# MAGIC %md
# MAGIC ### Step 6: Memory history — who wrote what
# MAGIC
# MAGIC **1.** List every write to your memory store:
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory changes list --store <your-memory-store>
# MAGIC ```
# MAGIC The **SOURCE** column says who wrote each change. You should see:
# MAGIC - `AGENT` rows for the rules you asked the agent to remember in Step 4.
# MAGIC - `DREAMER` rows for the pipeline's writes in Step 5. (`DREAMER` is the memory pipeline.)

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%203/lab_3_step6_memory_changes.png" width="680" style="border-radius:8px" alt="memory changes list output with AGENT rows for the rules and DREAMER rows for the pipeline writes">

# COMMAND ----------

# MAGIC %md
# MAGIC
# MAGIC The pipeline may also rewrite or merge the rules you saved. In our run it merged two rule entries into one file, which
# MAGIC shows up as `DREAMER` rows that delete an entry. The rules still apply, because the agent reads rules wherever they sit under `/rules/`.
# MAGIC
# MAGIC **2.** Read one change in full. Use the change ID from a `DREAMER` row that has `+1` in the ENTRIES column (the new preference):
# MAGIC ```bash
# MAGIC agentbricks --profile <your-profile> memory changes get <change-id> --store <your-memory-store>
# MAGIC ```
# MAGIC The output shows the **Pipeline run** that wrote it, the entry path, and the pipeline's **Summary**, which quotes the chat.
# MAGIC Then run the same command on an `AGENT` row. It shows **Source** `MANAGED_MEMORY_ENTRY_SOURCE_TYPE_AGENT`, the **Request** that wrote it, and the rule's **Description**.
# MAGIC
# MAGIC > 📝 &nbsp;**Why this matters.** Memory History is the handover to Tim's governance work in Lab 4. Every memory
# MAGIC > Marc's agent relies on can be traced to the agent or the pipeline that wrote it, and to the request or run that did it.
# MAGIC
# MAGIC > ⚠️ &nbsp;**What the history does not show.** For an agent write, the **Session** field is empty. The managed memory API does
# MAGIC > not record which chat a memory came from, so use the **Request** ID to trace an agent write.

# COMMAND ----------

# MAGIC %md
# MAGIC ### 🧪 Bonus (facilitator demo): Databricks Sandbox
# MAGIC
# MAGIC Not verified in this workspace. Facilitator demo only: the agent can run a what-if in a sandbox (for example,
# MAGIC "only 3 technicians this week, re-plan"). It needs the *Databricks Sandbox* preview, which is not available on Free Edition.

# COMMAND ----------

# MAGIC %md
# MAGIC ### 💡 Key takeaways
# MAGIC
# MAGIC - **The CLI turns a project into a running app.** `init`, `dev` and `deploy` take you from an empty folder to a URL.
# MAGIC - **The paused plan lives in the session store.** An approval survived a restart with the store bound, and was lost without it.
# MAGIC - **Each chat is a session, and a fork is a safe place to try a what-if.**
# MAGIC - **Memory carries rules across chats,** scoped to the actor. When Marc asks the agent to remember a rule, the agent saves it.
# MAGIC - **The pipeline learns from what people say in past chats,** and the memory history records who wrote each memory.

# COMMAND ----------

# MAGIC %md
# MAGIC ### What happens next?
# MAGIC
# MAGIC Marc's agent now plans, pauses for approval, keeps a paused plan safe through restarts, and remembers how he
# MAGIC works. Every memory it relies on has a visible writer. That memory history is the bridge to Lab 4. In Lab 4, Tim (Platform)
# MAGIC governs the reusable AI blocks underneath: a governed model service, and a you.com MCP service whose sensitive actions
# MAGIC need approval, with usage monitoring. Every next agent inherits that governance.
# MAGIC
# MAGIC ➡️ Continue to Lab 4 — Unity Gateway
