# Databricks notebook source
# MAGIC %md
# MAGIC # 🔬 Explore your agent's traces
# MAGIC
# MAGIC Run this after you have chatted with your deployed Lab 3 agent. It:
# MAGIC 1. lists the traces the agent wrote to its MLflow experiment,
# MAGIC 2. prints the span tree of the newest trace,
# MAGIC 3. runs an **LLM judge** on that trace's reply, and
# MAGIC 4. shows how to create a **labeling session** for human review.
# MAGIC
# MAGIC **Before you run:** set `EXPERIMENT_NAME` in the setup cell to the `experiment_name` under `[tracing]`
# MAGIC in your project's `agent.toml` (the Unity Catalog experiment you bound in Lab 3, Step 2). Set `SQL_WAREHOUSE_ID`
# MAGIC to a SQL warehouse you can use, because Unity Catalog traces are read through a warehouse.
# MAGIC
# MAGIC > ⚠️ **Status.** In our check, the span tree (step 2), the judge (step 3) and adding plan traces to a labeling session
# MAGIC > (step 4) ran against Unity Catalog traces. Submitting a rating in the Review App was not done. The full status is in the
# MAGIC > **Observability & Feedback** deep dive.

# COMMAND ----------

# MAGIC %pip install -q "mlflow>=3.10" databricks-agents
# MAGIC dbutils.library.restartPython()

# COMMAND ----------

import os

import mlflow
from mlflow.genai.scorers import Guidelines

EXPERIMENT_NAME = "/Shared/agentbricks_traces/marc-<firstname>-<suffix>"  # from agent.toml [tracing]
JUDGE_MODEL = "databricks:/databricks-gpt-5-4-mini"                       # any READY chat endpoint in your workspace
SQL_WAREHOUSE_ID = "<sql-warehouse-id>"                                   # a SQL warehouse you can use
os.environ["MLFLOW_TRACING_SQL_WAREHOUSE_ID"] = SQL_WAREHOUSE_ID          # Unity Catalog traces are read through it

mlflow.set_experiment(EXPERIMENT_NAME)
exp = mlflow.get_experiment_by_name(EXPERIMENT_NAME)
print("experiment id:", exp.experiment_id)

# COMMAND ----------

# 1. List recent traces. Each chat message is one trace; the chat ID is in the session metadata.
traces = mlflow.search_traces(experiment_ids=[exp.experiment_id], max_results=20, return_type="list")
print(len(traces), "traces with readable span data")
if not traces:
    print("No traces could be read. Check that the experiment is linked to Unity Catalog and that SQL_WAREHOUSE_ID is set."
          " See 'If the span table is missing or empty' in the Observability & Feedback deep dive.")
for t in traces[:10]:
    print(t.info.trace_id, t.info.state, t.info.request_time,
          t.info.trace_metadata.get("mlflow.trace.session"))

# COMMAND ----------

# 2. Print the span tree of the newest trace (its spans nest under the root `invoke` span).
if traces:
    newest = traces[0]
    kids = {}
    for s in newest.data.spans:
        kids.setdefault(s.parent_id, []).append(s)

    def show(parent_id, depth):
        for s in sorted(kids.get(parent_id, []), key=lambda x: x.start_time_ns):
            ms = (s.end_time_ns - s.start_time_ns) / 1e6
            print("  " * depth + f"- [{s.span_type}] {s.name}  {ms:.0f} ms  {s.status.status_code}")
            show(s.span_id, depth + 1)

    print(f"{len(newest.data.spans)} spans in {newest.info.trace_id}")
    show(None, 0)

# COMMAND ----------

# 3. LLM-as-a-judge: a plain-English rule, scored as pass or fail with a rationale.
judge = Guidelines(
    name="dispatch_plan_quality",
    guidelines=(
        "Marc's dispatch rule: each machine's priority score is 4 points per unresolved fault plus its revenue "
        "at risk in thousands of dollars per week (for example, $9,400/wk adds 9.4). Machines are ranked by that "
        "score, highest first. A machine is recommended only if it has at least one unresolved fault and a score "
        "of at least 10. Each recommended machine shows its score, unresolved faults, fault code, revenue at risk, "
        "a drafted message to its store manager, and a request for approval. A machine that is not recommended may "
        "still be listed, but it has no drafted message and no approval request. Nothing is raised until Marc "
        "approves, so a drafted message may say that an order will be raised once Marc approves. Judge only whether "
        "the plan follows this rule."
    ),
    model=JUDGE_MODEL,
)

# The rule is about dispatch plans, so judge only the plan traces. A chat such as "approve CBM-003" is not a plan.
plan_traces = [t for t in traces if "dispatch plan" in (t.info.request_preview or "").lower()]
print(len(plan_traces), "plan traces to judge")
if plan_traces:
    from mlflow.genai import evaluate

    result = evaluate(data=plan_traces, scorers=[judge])  # logs an assessment on each trace
    print("evaluation run:", result.run_id)
    # Save the judge with the experiment, so it lists under Scorers.
    judge.register(experiment_id=exp.experiment_id)

# COMMAND ----------

# 4. Human review: a label schema (letters, digits and underscores only), then a labeling session.
# add_traces needs Trace objects, not trace IDs (a trace ID string is parsed as JSON and fails).
# A label schema name must be unique in its review app: if it exists, reuse it.
from mlflow.genai import label_schemas, labeling

rating = label_schemas.create_label_schema(
    name="dispatch_plan_rating",
    type="feedback",
    title="Plan quality",
    instruction="Is the ranking sensible, and are the drafted messages ready to send?",
    input=label_schemas.InputCategorical(options=["Poor", "Fair", "Good", "Excellent"]),
)
session = labeling.create_labeling_session(
    name="Dispatch Plan Review - <firstname>",
    label_schemas=[rating.name],
)
print("review URL:", session.url)
if plan_traces:
    session.add_traces(plan_traces)
    print(len(plan_traces), "plan traces added to the labeling session")
