# Agents in a Day 🤖

A hands-on 4-hour workshop that adds an **action layer** to your Databricks
workspace.

Two personas at a fictional coffee-machine operator, **Sunny Bay Roastery**:
**Sara** (a location manager who just wants answers) and **Marc** (the operations manager
over all 12 locations, who has to decide and act). Across four labs you turn governed data
+ unstructured PDFs into Genie agents, a **custom agent deployed as a Databricks App** with
human-feedback review, and governed AI-assisted coding — all on Databricks, no
infrastructure to provision.

## What you'll build

| Lab | Persona | What you build |
|-----|---------|----------------|
| **Lab 1** | Sara | A **Maintenance Genie** agent, driven from Genie One alongside the pre-built Sales Genie, enriched with a you.com MCP tool |
| **Lab 2** | Marc | Manager analysis — `ai_parse_document()` + `ai_extract()` turn technicians' fault-report PDFs into insights |
| **Lab 3** | Marc | A **custom agent** built with the **Agent Bricks CLI** and deployed to **Agent Runtime** as a Databricks App. An approval gate survives a restart, a **managed session** can be forked for a what-if, **managed memory** carries a rule into new chats, a **memory pipeline** learns a preference from a past chat, and **memory history** shows who wrote each memory |
| **Lab 4** | Tim (Platform) | Govern **reusable AI blocks** with the **Unity AI Gateway** — a guardrailed, traffic-routed, logged model service + an approval-gated you.com MCP tool; tested in the Playground |

## Prerequisites

- A Databricks workspace with **Unity Catalog** and **serverless compute** enabled, and a
  running serverless **SQL warehouse**. The bundle looks this warehouse up by name —
  it defaults to **"Serverless Starter Warehouse"** (present on Free Edition). On a shared
  workspace with a different name, update the `warehouse_id` lookup in `bundle/databricks.yml`.
- A region that supports **AI Functions** (`ai_parse_document`, `ai_extract`), **Agent
  Bricks** (Lab 2), and — for Lab 4 — the **Unity AI Gateway (Beta)**.
- Permission to **create a Unity Catalog catalog** (or an existing catalog you can write
  to). The bootstrap notebook creates the catalog for you — default `sunny_bay_roastery` —
  and seeds all the data, so there's no other workshop to install. If catalog creation is
  restricted on your workspace, set the notebook's `catalog` widget to one an admin already
  made (it falls back to using the existing catalog).
- **Lab 3 needs a standard workspace, not Free Edition.** It also needs the **Agent Memory
  Sessions** preview enabled (managed sessions and managed memory depend on it). If a Lab 3 step
  fails with a "preview" or "not enabled" error, tell your facilitator.
- **Lab 3 runs on your laptop, not in the workspace.** Install these there:
  - the **Databricks CLI**, signed in to your workspace profile;
  - **uv** and **Python 3.11+**;
  - the **`agentbricks` CLI v0.11.0**: `uv tool install databricks-agentbricks==0.11.0`.

  The deployed agent runs as a **Databricks App**.
- **Lab 1 uses Genie One's newer features** (user skills, scheduled tasks, and the Gmail and
  you.com connectors). Some may not be available on Free Edition; the lab's facilitator note covers
  the fallback.
- **Lab 4 needs admin rights** to create a **model service** and configure its **AI Gateway**
  policies, plus the **you.com MCP** connection (registered in Lab 1). Most of it is UI-driven and
  works on Free Edition. The **inference table** in Task 1 needs a standard workspace. The `ucode`
  coding-agent step is an optional **bonus**.

> Not using Free Edition or have not admin rights on your environment? See each lab's admin/prerequisite callouts — one admin
> registers the you.com MCP service, governs a model for Lab 4, and grants participants
> access. Give each participant their own catalog so their tables don't collide.

---

## Getting started

### Step 1 — Clone this repo as a Git Folder

1. In your Databricks workspace go to **Workspace** (left sidebar)
2. Click **+ Add** → **Git Folder**
3. Paste: `https://github.com/karshreya98/agents-in-a-day`
4. Click **Create Git Folder**

---

### Step 2 — Run the bootstrap notebook

1. Open `bundle/src/notebooks/bootstrap` in the workspace.

   > To use a different catalog — e.g. on a shared workshop where everyone needs their
   > own — set the **`catalog`** widget at the top before running (default
   > `sunny_bay_roastery`). Nothing to pre-create: the notebook makes the catalog for you.

2. Click **Run all** (serverless — no cluster to pick). It creates the catalog, deploys
   the bundle, then runs the **"Agents in a Day - Setup"** job end-to-end. Wait for the
   final cell to finish (~15–20 min); the last line prints **"🎉 All set."**


The bootstrap creates:
- `coffee_maintenance` schema with `machines`, `fault_events`, `service_orders`, and
  `location_managers` tables (the roster maps each location to its manager)
- `gold` sales star schema — `fact_coffee_sales` + `dim_store`/`dim_product`/`dim_customer`/`dim_date`
  (generated + transformed by the sales pipeline, history from 2010)
- `gold.sm_fact_coffee_sales_genie` — a governed **metric view** over the star schema
- **Sunny Bay Sales Genie** — pre-built over the metric view (Lab 1)
- **[Final] Sunny Bay Roastery - Sales Report** — an AI/BI dashboard over the metric view
- 10 fault report PDFs in a UC Volume
- `fault_reports_structured` table — the Lakeflow pipeline runs `ai_parse_document()`
  + `ai_extract()` across all 10 PDFs (used in Lab 2)
- `create_service_order` UC function
- **No Lakebase in Lab 0.** Lab 3 creates its own stores (memory, sessions, and traces) when you run
  `agentbricks deploy`, so there is nothing to set up here for it

---

## Workshop Labs

All labs are **Databricks notebooks** in **`labs/notebooks/`** — import that folder into
your workspace (or open it from the cloned Git folder) and start with **Lab 1**, then work
through Lab 2 → 3 → 4. (See the *What you'll build* table above for the arc.)

---

## Repo structure

```
agents-in-a-day/
├── bundle/
│   ├── databricks.yml          ← Default catalog name (bootstrap can override it)
│   ├── resources/
│   │   ├── job.yml             ← Setup job (maintenance + sales tasks)
│   │   ├── pipeline.yml        ← Lakeflow pipeline (parses + extracts all PDFs)
│   │   └── sales_pipeline.pipeline.yml ← Sales medallion pipeline (silver + gold)
│   └── src/
│       ├── data/               ← fault_reports/ PDFs + sales data-gen modules
│       ├── dashboards/         ← [Final] Sunny Bay sales dashboard (.lvdash.json)
│       ├── notebooks/
│       │   ├── bootstrap.py             ← ⭐ Run this: creates catalog, deploys, runs setup
│       │   ├── Lab 0 - Setup.py         ← Maintenance setup (run by the setup job)
│       │   ├── generate_data.ipynb      ← Generates the sales star schema
│       │   ├── deploy_metric_view.ipynb ← Builds the sales metric view
│       │   ├── deploy_genie_space.ipynb ← Pre-builds the Sales Genie
│       │   └── deploy_dashboard.py      ← Publishes the sales dashboard
│       └── transformations/
│           ├── fault_report_pipeline.py ← ai_parse_document + ai_extract
│           ├── silver/         ← sales silver transforms (dims + fact)
│           └── gold/           ← sales gold transforms (dims + fact)
├── lab3-agent/                   ← Lab 3: Marc's dispatch agent (LangGraph), built with the agentbricks CLI
│   ├── agent/                    ← dispatch.py (graph, approval gate), sample fleet data, memory rules, sessions
│   ├── runtime/                  ← Agent Runtime adapter and the chat UI
│   ├── scripts/                  ← seed_marc_history.py (seeds a past chat for the memory pipeline)
│   ├── tests/                    ← offline tests (sample data, AGENT_DRY_RUN=1)
│   ├── app.yaml                  ← Databricks App runtime settings (no workspace values)
│   └── pyproject.toml            ← Python dependencies (uv)
├── app/                          ← the previous dispatch agent (agent-langgraph template), kept for reference.
│                                   Lab 3 does not use it. The bootstrap still copies skill files from its
│                                   .claude/skills/ folder into Genie Code (dispatch-plan, used in Lab 2)
├── labs/
│   ├── notebooks/                ← the four labs as Databricks notebooks (import these)
│   │   ├── Lab 1 - Genie One.py
│   │   ├── Lab 2 - Document Intelligence.py
│   │   ├── Lab 3 - Build the Custom Agent.py
│   │   └── Lab 4 - Unity Gateway.py
│   ├── artifacts/                ← per-lab screenshots (referenced by the notebooks)
│   └── Deep Dives/               ← optional deep dives (Observability & Feedback)
└── README.md
```
