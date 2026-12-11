# 🔬 Deep Dive — Observability & Feedback

> Pairs with **[Lab 3 — Build the Custom Agent](../notebooks/Lab%203%20-%20Build%20the%20Custom%20Agent.py)**.
> Do Lab 3 first, so you have a deployed agent and a few chats. Then come here to see inside it.

## What you'll do

1. Find the traces your agent wrote, and see where they are stored.
2. Read what one trace contains.
3. Add an **LLM-as-a-judge** scorer that grades dispatch plans.
4. Set up **human review** with a labeling session.

> [!IMPORTANT]
> **Check the status before you rely on a step.** This Deep Dive was checked against a live Lab 3 deployment
> (`marc-simb`) whose traces are stored in Unity Catalog (`marc_simb_lab3.traces`), and again on `marc-demo` (traces in
> `marc_simb_lab3.marc_demo`). The table shows what was verified and what is still open.

| What | Status in our check |
|---|---|
| The experiment is linked to a Unity Catalog schema (Lab 3, Step 2) | Verified: six trace tables were created, and the deploy granted the app write access to the four span, log, annotation and metric tables |
| The app writes spans to those tables | Verified: each chat produced a trace with its spans in the span table |
| One trace per chat message | Verified |
| Span tree for **Build my dispatch plan**: `invoke`, then `assess`, `score`, `approval_gate`, each once | Verified after the fix in Task 2. Earlier traces show each node twice |
| Span tree for **approve CBM-003**: `approval_gate`, `execute`, `approval_gate` | Verified |
| LLM judge runs over the traces and logs an assessment on each | Verified: `dispatch_plan_quality` assessments on the traces. On `marc-demo` the judge returned `no` on every plan trace, even after the rule was corrected (Task 3) |
| The judge scores a non-plan chat (`approve CBM-003`) | Wrong: it returns `no`. Run the judge on plan traces only (Task 3) |
| Labeling session created, and plan traces added to it | Verified (API). Adding traces needs `Trace` objects, not trace IDs (Task 4) |
| Review App page shows the trace and the rating form | Verified in a browser on `marc-demo`. The form offers Poor, Fair, Good and Excellent |
| Submitting a rating and seeing it logged | Verified on `marc-demo`: one rating (Good) saved. The trace carries a `HUMAN` assessment named `dispatch_plan_rating` (Task 4) |
| The review counter shows 1 question for 2 added traces | Open. On `marc-demo` it read `1 questions to review` before the rating, and 33% after it. We did not find the cause |

## Task 1 — Find your traces

1. Open `agent.toml` in your project folder and find the `[tracing]` section. Copy the `experiment_name`. It is the new
   experiment you bound in Lab 3, Step 2: `/Shared/agentbricks_traces/marc-<firstname>-uc`.

2. The spans are stored in Unity Catalog tables named after the experiment ID. Find the ID in the experiment page, then
   read the span table in a SQL editor (replace `<catalog>`, `<schema>` and `<experiment-id>`):
   ```sql
   SELECT name, parent_span_id, start_time_unix_nano, end_time_unix_nano
   FROM <catalog>.<schema>.<experiment-id>_otel_spans
   ORDER BY start_time_unix_nano;
   ```
   The Catalog Explorer shows the same tables under your schema.

<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_uc_spans_table.png" width="90%" alt="Catalog Explorer overview of the experiment's span table, under the marc_demo schema">
</div>

3. `agentbricks --profile <your-profile> tracing list` lists traces. For a Unity Catalog experiment, the CLI help says to
   add `--warehouse <sql-warehouse-id>`. We did not confirm this command for the Unity Catalog experiment, so check its output
   against the span table.

<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_traces_tab.png" width="90%" alt="Traces tab of the marc-demo-uc experiment, with one row per chat message and its input and output">
</div>

> [!WARNING]
> **If the span table is missing or empty.** Check that the experiment is linked to Unity Catalog. Its tags should show
> `databricksTraceDestinationPath` with your catalog and schema. If it does not, the experiment was created without the
> trace script. Create a new experiment with `scripts/create_trace_experiment.py` (Lab 3, Step 2) and bind it again.

## Task 2 — Read what one trace contains

**Build my dispatch plan** (after the fix, one trace, 4 spans, each once):

```text
invoke                      root span: one per chat message (runtime/adapter.py)
├── assess                  loads the fleet (agent/dispatch.py)
├── score                   ranks machines and drafts messages
└── approval_gate           pauses for approval; status OK, output "paused for human approval"
```

<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_trace_span_tree.png" width="90%" alt="Trace detail for Build my dispatch plan: the invoke root span with assess, score and approval_gate beneath it, and their durations">
</div>

**approve CBM-003** (same chat, after the plan):

```text
invoke
├── approval_gate           resumes with the decision: approve CBM-003
├── execute                 raises the service order (a dry run in sample mode)
└── approval_gate           pauses again for the next machine (CBM-009)
```

Earlier traces (before the fix) also show a `LangGraph` span with a second copy of each node underneath it. The
`approval_gate` copy in that span was marked as an error. The fix turns off LangChain autolog (`agent/agent.py`,
`configure`) and keeps the explicit node spans in `agent/dispatch.py`, which record the pause as paused, not as an error.
You will see both shapes in the experiment, because old traces are not rewritten.

| Span | Created by | What it holds |
|---|---|---|
| `invoke` | `start_trace` in `runtime/adapter.py` | Input `{"message": …}`, output `{"reply": …}`. Tagged with the chat ID (`mlflow.trace.session`) |
| `assess`, `score` | `agent/dispatch.py` | Loads the fleet (sample data), then ranks machines and drafts messages |
| `approval_gate` | `agent/dispatch.py` | Pauses the graph until Marc replies "approve" or "reject". Output: `paused for human approval` |
| `execute` | `agent/dispatch.py` | Runs only after an approve or reject. Approve raises the service order. Output: the actions and the order ID |

What you will not see: Genie or model calls. The Lab 3 agent runs on sample data and never calls a model
(see the comment in `agent/agent.py`). Its spans show its own control flow, not an LLM's reasoning.

## Task 3 — Add an LLM-as-a-judge scorer

A judge is a model that reads a trace's input and output, then returns **pass or fail** with a short rationale.
You write the criterion in plain English.

1. Open the notebook **`explore_agent_traces.py`** (in this folder) and run its judge cells. They build this judge:
   ```python
   from mlflow.genai.scorers import Guidelines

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
       model="databricks:/databricks-gpt-5-4-mini",  # any READY chat endpoint in your workspace
   )
   ```

2. Register it on your experiment, so it is saved with the experiment:
   ```python
   judge.register(experiment_id="<your experiment id>")
   ```

3. Run it over the **plan** traces only. Its rule is about dispatch plans, so a chat such as `approve CBM-003` gets `no`
   for the wrong reason. The notebook filters on the request text.
   On `marc-demo` we ran the first version of the rule, then the rule above. The judge logged `no` on every plan trace both
   times, so it did not agree with Marc's rule, even though the arithmetic in the plan follows it (for example, CBM-003's
   3 faults × 4 + $8,200/wk = 20.2). Its rationales cite three things: the drafted messages say "I'm raising a service order",
   which it reads as raising an order before Marc approves; the Friday plan's "skipped: closed on Friday" line, which the rule
   does not list; and, on one trace, a claim that the scores do not match the formula. Read each rationale against the plan
   and decide for yourself. Human review (Task 4) is the check you can rely on.

4. The results appear as assessments on each trace. In the workspace, open the experiment's **Traces** tab and look at the
   `dispatch_plan_quality` column, or open **Evaluation runs** for the run itself. On `marc-demo` the mean for this judge sat at 0%.

<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_judge_evaluation_runs.png" width="90%" alt="Evaluation runs for the experiment: the dispatch_plan_quality mean is at 0% for the judge runs">
</div>

## Task 4 — Collect human feedback

Judges scale. People set the bar. The MLflow 3 labeling API stores the schema, the session, and the ratings.

1. Create a **label schema**. Its name may contain only letters, digits, and underscores:
   ```python
   from mlflow.genai import label_schemas, labeling

   rating = label_schemas.create_label_schema(
       name="dispatch_plan_rating",
       type="feedback",
       title="Plan quality",
       instruction="Is the ranking sensible, and are the drafted messages ready to send?",
       input=label_schemas.InputCategorical(options=["Poor", "Fair", "Good", "Excellent"]),
   )
   ```
   A label schema name must be unique in its review app. If it already exists, reuse it.

2. Create a **labeling session**, which returns a review URL:
   ```python
   session = labeling.create_labeling_session(
       name="Dispatch Plan Review - <firstname>",
       label_schemas=[rating.name],
   )
   print(session.url)
   ```

3. Add traces to the session. Pass **`Trace` objects** from `mlflow.search_traces(..., return_type="list")`, not trace
   IDs. A trace ID string is parsed as JSON, and that is why the earlier attempt failed with `Unable to parse trace JSON`:
   ```python
   plan_traces = [t for t in mlflow.search_traces(experiment_ids=[exp.experiment_id], return_type="list")
                  if "dispatch plan" in (t.info.request_preview or "").lower()]
   session.add_traces(plan_traces)
   ```
   Verified: two plan traces were added to the session.

4. Open the review URL, read the chat and its trace, and rate the plan. The page shows the chat, a **View full trace**
   button that opens the spans, and the **Plan quality** feedback form.

   On `marc-demo` we rated the Thursday plan **Good** and saved it. The rating is logged as a `HUMAN` assessment. The counter
   read `1 questions to review` before the rating and 33% after it, and we did not find out why it counted one question for
   two traces. After a judge run, the experiment also lists a second, quoted-JSON copy of each plan trace, and our rating
   landed on one of those copies. Check which trace a labeling item points to before you count on it.
<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_review_rating_form.png" width="90%" alt="Review App: the plan trace with the Plan quality feedback form, showing Poor, Fair, Good and Excellent">
</div>

<div style="text-align:left;">
  <img src="../artifacts/Deep%20Dive/dd_review_rating_logged.png" width="90%" alt="Review App after saving: the item is marked Reviewed and Good is the saved rating">
</div>


> [!NOTE]
> The older `databricks.agents.review_app` module is deprecated. Use the MLflow 3 labeling API above. The labeling
> functions need the `databricks-agents` package (`pip install databricks-agents`).

## Where to look in the workspace

Open the experiment from **Experiments** (under AI/ML) and pick `marc-<firstname>-uc`. Its tabs are **Traces**,
**Evaluation runs**, **Scorers** and **Reviews**. Your spans are also in Catalog Explorer, under your catalog,
your schema, and the table named `<experiment-id>_otel_spans`.

## 💡 Key takeaways

- **Each chat message is one trace.** The root `invoke` span holds what was asked and what was answered.
- **Link the experiment to Unity Catalog before the first deploy** to make the span tree readable.
- **Each node appears once** in the current code. Autolog is off, and the explicit node spans record the approval pause as paused.
- **A judge scores traces against a plain-English rule.** Run it on the traces the rule is about, and check its verdicts against people.
- **Human review is the last word.** Add `Trace` objects to the session, and rate in the Review App.
