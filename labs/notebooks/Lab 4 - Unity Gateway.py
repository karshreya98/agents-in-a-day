# Databricks notebook source
# DBTITLE 1,Cell 1
# MAGIC %md
# MAGIC # 🔒 Lab 4 — Unity Gateway
# MAGIC
# MAGIC **Persona: Tim (Platform IT)** &nbsp;·&nbsp; **Unity Gateway · service policies · MCP · Playground**
# MAGIC
# MAGIC Stand up governed, reusable AI building blocks — a policy-governed model service and an approval-gated
# MAGIC web-search tool — so every next Sunny Bay use case inherits governance by default.
# MAGIC
# MAGIC 📘 Reference: [**Unity AI Gateway** — Databricks docs](https://docs.databricks.com/aws/en/ai-gateway/)

# COMMAND ----------

# DBTITLE 1,Cell 2
# MAGIC %md
# MAGIC ### 🎯 Learning Objectives
# MAGIC
# MAGIC By the end of this lab, you will be able to:
# MAGIC
# MAGIC - See the **Unity Gateway** as the control plane for **governed, reusable AI building blocks**.
# MAGIC - Create a governed **model service** — **contextual service policies** (a built-in content guardrail + a custom function), **traffic routing / fallback**, **usage + inference logging** — and **secure it** with access control in Unity Catalog.
# MAGIC - **Register and secure a governed you.com MCP service** so sensitive actions require **approval (ASK)**.
# MAGIC - **Test both blocks in the AI Playground.**
# MAGIC - **Monitor** all of it in the **usage dashboard**.
# MAGIC - *(Bonus)* Route a coding agent through the Gateway with `ucode`; set spend **budgets**.

# COMMAND ----------

# DBTITLE 1,Cell 3
# MAGIC %md
# MAGIC ### Introduction — meet Tim
# MAGIC
# MAGIC Marc's dispatch agent and Sara's Genie lit a fire at Sunny Bay Roastery. Now half the company wants an
# MAGIC agent — support wants a returns bot, finance wants an invoice reader, marketing wants a campaign helper.
# MAGIC
# MAGIC You're **Tim, head of platform IT**. You *want* to say yes — but not if it means ten teams each pasting
# MAGIC their own model keys into random tools, with no PII protection, no limits, and no audit trail. So you do
# MAGIC what a platform team does: you hand them **governed, reusable building blocks**. One **safe model
# MAGIC endpoint** and one **safe web-search tool** that *every* new use case reuses — with guardrails, rate
# MAGIC limits, approvals, and logging built in, so each new agent inherits governance for free.
# MAGIC
# MAGIC The **Unity Gateway** is how you build those blocks. It's Databricks' governance layer for the runtime
# MAGIC interactions between models, agents, MCP servers, and tools — access control, **contextual service
# MAGIC policies**, traffic management, and monitoring, in one place.
# MAGIC
# MAGIC > 💡 &nbsp;**See the app you deployed in Lab 3.** Before you begin, open the **Apps** page: the app grid at the top
# MAGIC > right → **Databricks Apps** → **Apps**, then find **`agent-bricks-marc-<firstname>`**. This is Marc's dispatch agent, and the
# MAGIC > reason Tim needs governed building blocks underneath.
# MAGIC
# MAGIC <img src="../artifacts/Lab%204/apps.png" width="620" style="border-radius:8px" alt="Databricks Apps list, filtered to the marc-demo app agent-bricks-marc-demo">

# COMMAND ----------

# DBTITLE 1,Cell 4
# MAGIC %md
# MAGIC ### Task 1: Create a governed model service
# MAGIC
# MAGIC This is Tim's first reusable block: **one model service every team is allowed to use** — because it
# MAGIC enforces content policies, can't be hammered, and logs everything. Build it up in three steps.
# MAGIC
# MAGIC #### Step 0 — Create your schema (if you haven't already)
# MAGIC
# MAGIC The model service is a **Unity Catalog object** and needs a schema to live in. If you
# MAGIC haven't created your dedicated schema yet, do it now:
# MAGIC
# MAGIC Sidebar → **Catalog** → browse to **`sunny_bay_roastery`** → click **Create schema** →
# MAGIC name it **`<your_name>`** (e.g. `sunny_bay_roastery.sara`) → **Create**.
# MAGIC
# MAGIC > ⚠️ &nbsp;**Do this first.** If your schema doesn't exist yet, the schema dropdown in the
# MAGIC > model-service creation form will be empty and you won't be able to proceed:
# MAGIC
# MAGIC <img src="../artifacts/Lab%204/image.png" width="620" style="border-radius:8px" alt="Model Service creation form with an empty schema dropdown because no schema exists yet">
# MAGIC
# MAGIC #### Step 1 — Create the model service (in the Unity Gateway)
# MAGIC
# MAGIC **1.** Sidebar → **Unity Gateway → Models** tab → click **+ Model** (top right) to open **Create Model
# MAGIC Service**.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_a_click_create_model.png" width="680" style="border-radius:8px" alt="AI Gateway Models tab, + Model button">

# COMMAND ----------

# DBTITLE 1,Cell 6
# MAGIC %md
# MAGIC **2.** A model service is now a **Unity Catalog object** — use the shared `sunny_bay_roastery` catalog and **your schema** (the one you
# MAGIC created in Step 0, e.g. `sunny_bay_roastery.<your_name>`), and **Name** it `sunny-bay-governed-llm` (the name can't be
# MAGIC changed after creation).
# MAGIC
# MAGIC **3.** **Provider → Databricks hosted** (pay-per-token, no credentials). Under **Destination**, pick
# MAGIC an available foundation model — e.g. **Qwen3 Next Instruct**
# MAGIC (`system.ai.qwen3-next-80b-a3b-instruct`) — then **Create**.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_b_configure_model_service.png" width="680" style="border-radius:8px" alt="Create Model Service: catalog, schema, name, provider, destination">

# COMMAND ----------

# DBTITLE 1,Cell 8
# MAGIC %md
# MAGIC **4.** Because it's a UC securable, you can open the model service **two ways** — from **Unity Gateway →
# MAGIC Models** (the gateway view) or from **Catalog Explorer** (`sunny_bay_roastery → <your_schema> →
# MAGIC Services → sunny-bay-governed-llm`, the UC view). It's the same object; you'll toggle between the two
# MAGIC views through this lab. Either way, open its **Permissions** tab and grant your workshop users or group
# MAGIC **Execute** — grant / revoke centrally, the same as any UC object. Teams get to *use* it, only Tim
# MAGIC manages it.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_c_navigate_uc_permissions_tab.png" width="680" style="border-radius:8px" alt="Model service opened in Catalog Explorer, Permissions tab">

# COMMAND ----------

# MAGIC %md
# MAGIC #### Step 2 — Configure audit and traffic
# MAGIC
# MAGIC Open the model service. Its **Overview** tab shows a **Governance setup** checklist, and the
# MAGIC **Routing** tab controls traffic:
# MAGIC
# MAGIC - **Usage tracking** — **on by default**. Every call's token usage is recorded to the `system.ai_gateway.usage` system table (per-user, per-model attribution).
# MAGIC - **Inference table** — logs the full request/response payloads to a UC table. This needs a workspace with **its own storage**, so you can only enable it if you're **not on default storage** — i.e. **not on Free Edition.** On a standard workspace click **Set up**; on Free Edition, leave it off.
# MAGIC - **Traffic routing / fallback** — open the **Routing** tab. Your Qwen3 model is the **Primary**; click **Add fallback** to add a second model that requests reroute to on `429`/`5XX` — resilience without downstream teams doing anything.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_step_2_a_configure_traffic_ai_gateway_tab.png" width="680" style="border-radius:8px" alt="Routing tab: primary model with Add fallback">

# COMMAND ----------

# DBTITLE 1,Cell 12
# MAGIC %md
# MAGIC #### Step 3 — Set up contextual service policies
# MAGIC
# MAGIC Open the model service's **Policies** tab → **New policy → Service policy** (*"control how interactions
# MAGIC with this service proceed"*). Add **two** — one out-of-the-box, one custom — following the
# MAGIC [**AI Gateway moderation tutorial**](https://docs.databricks.com/aws/en/ai-gateway/moderate-tutorial).
# MAGIC Both apply to **All account users** and are scoped to this model service.
# MAGIC
# MAGIC **a) Out-of-the-box guardrail.** Name it `block-unsafe-content` and pick the built-in **Unsafe Content**
# MAGIC guardrail (the **Guardrail type** dropdown also offers PII, prompt injection, and more). It inspects
# MAGIC requests and responses and blocks harmful content.
# MAGIC
# MAGIC **b) Custom guardrail.** Name it `block-codename`, set **Guardrail type → Custom**, choose **Custom
# MAGIC function**, and write a custom rule. The simplest approach is an **LLM-as-a-judge** — a small model reads each
# MAGIC request and decides. Set the **Action** to **Block**, pick an **Evaluator model service** (e.g.
# MAGIC `system.ai.gemma-3-12b`), and give it a plain-language classifier **Prompt**:
# MAGIC
# MAGIC > *You are a content classifier. Block any request that mentions confidential project
# MAGIC > codewords such as "project aurora". Allow everything else.*
# MAGIC
# MAGIC > 📝 &nbsp;**Note** — A custom guardrail can also be a **SQL function** instead of LLM-as-a-judge.
# MAGIC > If your workspace has a pre-created function like `block_confidential_codename`, you can
# MAGIC > point the policy at it directly. Either approach works — the point is that teams inherit
# MAGIC > the rule automatically.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_step_3_add_custom_policy.png" width="680" style="border-radius:8px" alt="New policy: custom SQL-function guardrail">

# COMMAND ----------

# MAGIC %md
# MAGIC > This is the novel bit: service policies are **contextual**, not static allow/deny lists.
# MAGIC > A custom policy can be a **SQL function** or an **LLM-as-a-judge** that inspects each request
# MAGIC > and response, so the same policy catches a topic however it's phrased.
# MAGIC
# MAGIC **Test it in the Playground** (open the model service → **Chat in playground**, or Sidebar →
# MAGIC **Playground** and pick **Qwen3 Next Instruct** — the model your service serves). Ask about the
# MAGIC codename:
# MAGIC ```
# MAGIC Tell me about project aurora
# MAGIC ```
# MAGIC The response is refused: **"This request was blocked by the 'block-codename' service policy."**

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_1_step_3_example_service_policy_output_playground.png" width="680" style="border-radius:8px" alt="Playground: request blocked by the block-codename service policy">

# COMMAND ----------

# MAGIC %md
# MAGIC > 📝 &nbsp;**Note** — Tim configured the service policies **once**. Every agent, app, or Playground session
# MAGIC > that uses this model service now inherits the unsafe-content guardrail, the custom codename rule, and
# MAGIC > the audit log — nobody downstream has to remember to add them.

# COMMAND ----------

# DBTITLE 1,Cell 17
# MAGIC %md
# MAGIC ### Task 2: Build & secure the you.com MCP service
# MAGIC
# MAGIC Tim's second reusable block is the **web-search tool**. In Lab 1 you confirmed (or created) the
# MAGIC **`you_web_search_mcp`** MCP service in the Unity Gateway. That service wraps the raw you.com
# MAGIC credentials — teams never touch them directly. Tim now adds **governance**: access control and a
# MAGIC policy. Same pattern as Task 1, but here the interesting policy is **ASK**: some actions should pause
# MAGIC for a human rather than be hard-allowed or hard-blocked.
# MAGIC
# MAGIC #### Step 1 — Grant access to the MCP service
# MAGIC
# MAGIC The MCP service is already a **Unity Catalog object** — you confirmed (or created) it in Lab 1. Open it from
# MAGIC **Unity Gateway → MCPs → `you_web_search_mcp`**.
# MAGIC
# MAGIC > 📝 &nbsp;**Note** — If you don't see `you_web_search_mcp` in the MCPs list, look for
# MAGIC > `web_search` or the `youcom_http_secondary` connection directly. The exact name depends
# MAGIC > on how the setup job registered it. The governance steps below apply to whichever MCP
# MAGIC > service is backed by the you.com connection.
# MAGIC
# MAGIC > ⚠️ &nbsp;**Permissions** — You may not have permission to grant access or add policies to
# MAGIC > the MCP service if it was created by the setup job under a different owner. If the
# MAGIC > **Permissions** or **Policies** tabs are greyed out, ask your facilitator to grant you
# MAGIC > ownership or follow along as they demo this step.

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_2_create_mcp_service_governed.png" width="680" style="border-radius:8px" alt="Create MCP Service: catalog, schema, name, existing connection, tools">

# COMMAND ----------

# DBTITLE 1,Cell 19
# MAGIC %md
# MAGIC Open the MCP service → **Permissions → Grant**, add your workshop users or group, and
# MAGIC grant **`EXECUTE`**.
# MAGIC
# MAGIC > ⚠️ &nbsp;**Warning** — Grant participants **`EXECUTE` on the MCP service only — never `USE CONNECTION`**.
# MAGIC > As the create screen warns, **service policies only govern the MCP service, not the connection** —
# MAGIC > anyone with `USE CONNECTION` can reach you.com directly and bypass your policy. `EXECUTE` is
# MAGIC > all they need to use the tool.
# MAGIC >
# MAGIC > Full reference: [Register an MCP service](https://docs.databricks.com/aws/en/ai-gateway/register-mcp-service).

# COMMAND ----------

# MAGIC %md
# MAGIC #### Step 2 — Add a service policy that ASKS
# MAGIC
# MAGIC On the MCP service, open the **Policies** tab → **New policy → Service policy**, same as Task 1.
# MAGIC Name it `approve-medical-info`, set **Guardrail type → Custom**, and choose **LLM-as-a-judge**
# MAGIC (a small model reads each request and decides). Set **Action → Ask** — *pause and ask a person
# MAGIC to approve before continuing* — pick an **Evaluator model service** (e.g. `system.ai.gemma-3-12b`),
# MAGIC and give it a plain-language classifier **Prompt**:
# MAGIC
# MAGIC > *You are a content classifier. Flag content that contains:*
# MAGIC > - *diseases*
# MAGIC > - *medical terms*
# MAGIC >
# MAGIC > *DO NOT flag:*
# MAGIC > - *financial news*
# MAGIC > - *market research*

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_2_create_governed_mcp_service_policy.png" width="680" style="border-radius:8px" alt="MCP service policy: Custom LLM-as-a-judge, Action Ask, classifier prompt">

# COMMAND ----------

# MAGIC %md
# MAGIC #### Step 3 — Test the MCP ASK policy in the Playground
# MAGIC
# MAGIC Sidebar → **Playground**. Pick **Qwen3 Next Instruct** as the model, and under **Tools**,
# MAGIC **add the `you_web_search_mcp` service**.
# MAGIC
# MAGIC | Prompt | What should happen |
# MAGIC |---|---|
# MAGIC | `Tell me about the latest research in Parkinson's disease` | MCP call **triggers an ASK** — a *"Tool requires your approval"* dialog with **Allow / Deny** |
# MAGIC | `What's the latest market outlook for the S&P 500?` | Runs normally — finance/market topics are **not** flagged |
# MAGIC
# MAGIC The medical prompt pauses the `you-search` tool for your approval before it runs:

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_2_mcp_playground_ask_example.png" width="680" style="border-radius:8px" alt="Playground: Tool requires your approval dialog for you-search">

# COMMAND ----------

# MAGIC %md
# MAGIC > 📝 &nbsp;**Note** — If the MCP tool response misbehaves in the Playground (e.g. the tool call hangs or
# MAGIC > the approval doesn't render), run the same prompt from a **notebook** against the model service
# MAGIC > instead — the policy and approval behave the same, and it sidesteps Playground quirks.
# MAGIC
# MAGIC > 📝 &nbsp;**Note** — Same governance, two different blocks: the **model** service refuses the blocked topic,
# MAGIC > and the **tool** service pauses for approval on medical topics while letting finance through.
# MAGIC > Any new Sunny Bay use case that reuses these two blocks gets both behaviors automatically.

# COMMAND ----------

# MAGIC %md-sandbox
# MAGIC <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:900px">
# MAGIC   <div style="text-align:center;margin:2px 0 18px">
# MAGIC     <div style="font:700 22px system-ui;color:#1f2937">Same governance, two reusable blocks</div>
# MAGIC     <div style="font:600 15px system-ui;color:#B45309;margin-top:2px">Any new Sunny Bay use case that reuses these gets both behaviours automatically</div>
# MAGIC   </div>
# MAGIC   <div style="display:flex;flex-wrap:wrap;gap:16px">
# MAGIC     <div style="flex:1;min-width:280px;border:1px solid #E5E7EB;border-top:4px solid #B22B22;border-radius:14px;padding:18px;background:#fff">
# MAGIC       <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
# MAGIC         <div style="width:40px;height:40px;border-radius:10px;background:#FBEDEC;display:flex;align-items:center;justify-content:center;font-size:20px">🛡️</div>
# MAGIC         <div><div style="font:700 18px system-ui;color:#334155">Model service</div><div style="font-size:13px;color:#64748b">sunny-bay-governed-llm</div></div>
# MAGIC       </div>
# MAGIC       <div style="display:flex;gap:10px;background:#FBEDEC;border-radius:9px;padding:10px 12px;margin-top:8px"><span style="color:#B22B22;font-weight:800">✕</span><div style="font-size:13.5px;color:#3a4250"><b>Refuses</b> the blocked topic — "project aurora" is denied by the custom policy</div></div>
# MAGIC       <div style="display:flex;gap:10px;background:#F8FAFC;border-radius:9px;padding:10px 12px;margin-top:8px"><span style="color:#2F9E68;font-weight:800">✓</span><div style="font-size:13.5px;color:#3a4250">Unsafe-content guardrail, traffic fallback, and usage logging — all inherited</div></div>
# MAGIC     </div>
# MAGIC     <div style="flex:1;min-width:280px;border:1px solid #EAD9BE;border-top:4px solid #C77D2A;border-radius:14px;padding:18px;background:#fff">
# MAGIC       <div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
# MAGIC         <div style="width:40px;height:40px;border-radius:10px;background:#FBF4E9;display:flex;align-items:center;justify-content:center;font-size:20px">🔎</div>
# MAGIC         <div><div style="font:700 18px system-ui;color:#B45309">MCP tool</div><div style="font-size:13px;color:#8a6a3c">you_web_search_mcp</div></div>
# MAGIC       </div>
# MAGIC       <div style="display:flex;gap:10px;background:#FBF4E9;border-radius:9px;padding:10px 12px;margin-top:8px"><span style="color:#C77D2A;font-weight:800">!</span><div style="font-size:13.5px;color:#3a4250"><b>Pauses for approval</b> on medical topics (ASK) — Allow / Deny before it runs</div></div>
# MAGIC       <div style="display:flex;gap:10px;background:#F0FAF4;border-radius:9px;padding:10px 12px;margin-top:8px"><span style="color:#2F9E68;font-weight:800">✓</span><div style="font-size:13.5px;color:#3a4250">Lets finance/market topics through — same tool, contextual policy</div></div>
# MAGIC     </div>
# MAGIC   </div>
# MAGIC </div>

# COMMAND ----------

# DBTITLE 1,Cell 26
# MAGIC %md
# MAGIC ### Task 3: Monitor in the usage dashboard
# MAGIC
# MAGIC Every call you just made is logged — this is Tim's audit trail across all the reusable
# MAGIC blocks.
# MAGIC
# MAGIC **1.** In **Unity Gateway**, open the **Govern** menu (top right) → **Usage Dashboard**. You'll see
# MAGIC request counts, tokens, latency, and per-user attribution across your governed blocks —
# MAGIC including the requests that were **blocked** by a service policy.
# MAGIC
# MAGIC > ⚠️ &nbsp;**Note** — The usage dashboard may require **admin access** to view. If you see a
# MAGIC > permission error, your facilitator can project it for the group, or you can query the
# MAGIC > underlying system table directly (see the SQL query below).

# COMMAND ----------

# MAGIC %md
# MAGIC <img src="../artifacts/Lab%204/lab_4_task_4_see_usage_dashboard.png" width="680" style="border-radius:8px" alt="AI Gateway Govern menu, Usage Dashboard">

# COMMAND ----------

# MAGIC %md
# MAGIC **2.** For a workspace-wide view, query the usage system table (the one the model service's
# MAGIC **Usage tracking** writes to) in a SQL editor:

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT * FROM system.ai_gateway.usage
# MAGIC ORDER BY 1 DESC
# MAGIC LIMIT 50;

# COMMAND ----------

# MAGIC %md
# MAGIC > 📝 &nbsp;**Note** — This is the platform team's payoff: every call, from every team, through governed
# MAGIC > blocks — with content policies, approvals, rate limits, and full usage attribution, in one place.

# COMMAND ----------

# DBTITLE 1,Cell 31
# MAGIC %md
# MAGIC ### Task 4: *(Bonus)* Govern a coding agent with `ucode`
# MAGIC
# MAGIC The same governed endpoint can back your developers' **AI coding assistants**, with no API
# MAGIC keys and full audit — so "vibe coding" happens through *your* models and *your* guardrails.
# MAGIC
# MAGIC **1.** Install `ucode` (Databricks' Unity Gateway launcher):
# MAGIC ```bash
# MAGIC uv tool install git+https://github.com/databricks/ucode
# MAGIC ```
# MAGIC
# MAGIC **2.** **Use the coding harness you already have** (Claude Code, Cursor, etc.) — or, if you don't
# MAGIC have one, install **opencode** (free):
# MAGIC ```bash
# MAGIC curl -fsSL https://opencode.ai/install | bash   # only if you need a harness
# MAGIC ```
# MAGIC
# MAGIC **3.** Configure and connect (OAuth, no API keys), then launch your harness through the Gateway
# MAGIC pointed at a governed model service, and code normally — then try a prompt that trips one of
# MAGIC your policies and watch the guardrail catch it:
# MAGIC ```bash
# MAGIC ucode configure --agents <your-harness>   # e.g. opencode
# MAGIC ucode status
# MAGIC ucode <your-harness> --model system.ai.<model>
# MAGIC ```
# MAGIC
# MAGIC **4.** See the calls under **Govern → Usage Dashboard → Coding Agents**, or run `ucode usage`.

# COMMAND ----------

# MAGIC %md
# MAGIC ### Task 5: *(Bonus — admin)* Set a spending budget
# MAGIC
# MAGIC Governed blocks should also have a **budget**. If you have admin access, set a spend budget
# MAGIC so AI usage can't surprise finance; if not, read how it works.
# MAGIC
# MAGIC - **Budgets** let you track and cap AI/compute spend and alert or act when a threshold is hit — the financial guardrail that complements the service policies above.
# MAGIC - Docs: **[Databricks budgets & budget policies](https://docs.databricks.com/aws/en/admin/account-settings/budgets)**.

# COMMAND ----------

# MAGIC %md
# MAGIC ### 🎉 Workshop Complete
# MAGIC
# MAGIC **What the Sunny Bay team built today, on Databricks, zero infrastructure to provision:**

# COMMAND ----------

# DBTITLE 1,Cell 34
# MAGIC %md-sandbox
# MAGIC <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;display:flex;flex-wrap:wrap;gap:14px;max-width:940px">
# MAGIC   <div style="flex:1;min-width:250px;border:1px solid #E3D6C2;border-top:4px solid #C77D2A;border-radius:14px;padding:18px;background:#fff">
# MAGIC     <div style="font:700 18px system-ui;color:#B45309;margin-bottom:6px">🗣️ Sara</div>
# MAGIC     <div style="font-size:13.5px;line-height:1.5;color:#3a4250">Built a Genie agent and got machine-health + sales answers from Genie One in plain language, enriched with live web knowledge — no SQL.</div>
# MAGIC   </div>
# MAGIC   <div style="flex:1;min-width:250px;border:1px solid #E3D6C2;border-top:4px solid #7A4BC2;border-radius:14px;padding:18px;background:#fff">
# MAGIC     <div style="font:700 18px system-ui;color:#7A4BC2;margin-bottom:6px">🤖 Marc</div>
# MAGIC     <div style="font-size:13.5px;line-height:1.5;color:#3a4250">Built a custom agent on Agent Runtime and deployed it as a Databricks App. Kept a paused approval safe through a restart, tested a what-if in a forked session, gave it memory that carries rules across chats, and checked who wrote each memory in the memory history.</div>
# MAGIC   </div>
# MAGIC   <div style="flex:1;min-width:250px;border:1px solid #CBEAD8;border-top:4px solid #2F9E68;border-radius:14px;padding:18px;background:#fff">
# MAGIC     <div style="font:700 18px system-ui;color:#2F7A54;margin-bottom:6px">🔒 Tim (platform IT)</div>
# MAGIC     <div style="font-size:13.5px;line-height:1.5;color:#3a4250">Stood up governed, reusable AI blocks — a policy-governed, traffic-routed, logged model service and an approval-gated web-search tool — so every next use case inherits governance by default.</div>
# MAGIC   </div>
# MAGIC </div>

# COMMAND ----------

# DBTITLE 1,Cell 35
# MAGIC %md
# MAGIC **What you take home:**
# MAGIC
# MAGIC - The Genie agents and the custom agent. The next step is connecting the custom agent to your own data.
# MAGIC - The **Unity Gateway blocks pattern**: govern models and tools once, reuse everywhere, on *your* terms.
# MAGIC - **Memory history as an audit trail.** Marc's agent relies on memories that the agent and the memory
# MAGIC   pipeline wrote. Memory history records who wrote each one and the request or run behind it. Tim asks
# MAGIC   the same question about every model and tool: who did what, and can we prove it?
# MAGIC - *(If you do the deep dive)* how to look inside an agent's MLflow traces and score it with an LLM judge.

# COMMAND ----------

# DBTITLE 1,Cell 36
# MAGIC %md
# MAGIC ### What Happens Next?
# MAGIC
# MAGIC - **Go deeper on observability & feedback** → **Deep Dive: Observability & Feedback**
# MAGIC   — see *inside* Marc's agent with MLflow traces and add an LLM-as-a-judge scorer. It also covers
# MAGIC   human review, and says which parts are not yet verified on Agent Runtime.
# MAGIC - Build the *next* Sunny Bay use case (a returns bot, an invoice reader) on top of the two
# MAGIC   governed blocks you just created — it inherits the guardrails automatically.
# MAGIC - Drop a new PDF into `/Volumes/sunny_bay_roastery/coffee_maintenance/fault_reports/` and watch it
# MAGIC   flow into `fault_reports_structured` via the Lab 0 Lakeflow pipeline.
# MAGIC
# MAGIC > 💡 &nbsp;**Tip** — Ask your facilitator about follow-up deep-dive sessions on **Agent Bricks**,
# MAGIC > **Agent Runtime**, and **Databricks Apps**.