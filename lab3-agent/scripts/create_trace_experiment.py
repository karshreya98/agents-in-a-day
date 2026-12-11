"""Create the MLflow experiment that stores this agent's traces in Unity Catalog.

Why this exists: by default the agent's traces go to a managed experiment whose span data is written
to DBFS. In some workspaces the app cannot read that data, so the span tree is missing. A
Unity Catalog (UC) trace location stores spans in tables in a schema you own instead.

UC links only to an experiment that has no traces yet, so create a new experiment with this script,
then bind it to the agent before the first deploy:

  uv run python scripts/create_trace_experiment.py \\
      --catalog <catalog> --schema <schema> \\
      --name /Shared/agentbricks_traces/<deployment>-uc --profile <your-profile>
  agentbricks --profile <your-profile> tracing bind --experiment-name /Shared/agentbricks_traces/<deployment>-uc
  agentbricks --profile <your-profile> deploy --source .

The catalog and schema are yours (for example, the Lab 0 catalog and a schema you created). The
script writes nothing into this project; the experiment name goes into agent.toml through
`agentbricks tracing bind`.
"""
from __future__ import annotations

import argparse
import re
import sys

import mlflow
from mlflow.entities.trace_location import UnityCatalog

# Unity Catalog names we accept without backticks: letters, digits and underscores only.
_UC_NAME = re.compile(r"[A-Za-z0-9_]+")


def tracking_uri(profile: str | None) -> str:
    """The Databricks tracking URI for a CLI profile, or the default workspace when none is given."""
    return f"databricks://{profile}" if profile else "databricks"


def build_trace_location(catalog: str, schema: str) -> UnityCatalog:
    """The UC location for the traces. Raises ValueError for names that are not plain UC identifiers."""
    for label, value in (("catalog", catalog), ("schema", schema)):
        if not _UC_NAME.fullmatch(value or ""):
            raise ValueError(f"The {label} must be letters, digits or underscores only, got {value!r}.")
    return UnityCatalog(catalog_name=catalog, schema_name=schema)


def validate_experiment_name(name: str) -> str:
    """Experiment names are absolute workspace paths, such as /Shared/agentbricks_traces/<deployment>-uc."""
    if not name.startswith("/") or name.endswith("/"):
        raise ValueError(f"The experiment name must be an absolute workspace path, got {name!r}.")
    return name


def create_trace_experiment(catalog: str, schema: str, name: str, profile: str | None = None):
    """Create the experiment and link it to the UC location. Returns the MLflow experiment."""
    location = build_trace_location(catalog, schema)
    validate_experiment_name(name)
    mlflow.set_tracking_uri(tracking_uri(profile))
    return mlflow.set_experiment(experiment_name=name, trace_location=location)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--catalog", required=True, help="Your Unity Catalog catalog, for example the Lab 0 catalog.")
    parser.add_argument("--schema", required=True, help="A schema you own in that catalog, for example marc_<firstname>_traces.")
    parser.add_argument("--name", required=True, help="New experiment path, for example /Shared/agentbricks_traces/<deployment>-uc.")
    parser.add_argument("--profile", help="Databricks CLI profile to use. Omit for the default workspace.")
    args = parser.parse_args(argv)

    try:
        experiment = create_trace_experiment(args.catalog, args.schema, args.name, args.profile)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2

    tables = getattr(experiment, "tags", {}) or {}
    print(f"Experiment {experiment.name} (id {experiment.experiment_id}) now stores traces in Unity Catalog.")
    print(f"Span table: {tables.get('mlflow.experiment.databricksTraceSpanStorageTable', '(not reported)')}")
    print("Next: bind it to your agent, then deploy:")
    profile_flag = f"--profile {args.profile} " if args.profile else ""
    print(f"  agentbricks {profile_flag}tracing bind --experiment-name {experiment.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
