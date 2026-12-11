"""Trace location config: the UC experiment script, and no workspace values in files participants copy."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from mlflow.entities.trace_location import UnityCatalog

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "create_trace_experiment", ROOT / "scripts" / "create_trace_experiment.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


def test_trace_location_is_unity_catalog_schema() -> None:
    location = script.build_trace_location("sunny_bay_roastery", "marc_traces")

    assert isinstance(location, UnityCatalog)
    assert location.catalog_name == "sunny_bay_roastery"
    assert location.schema_name == "marc_traces"


@pytest.mark.parametrize("catalog, schema", [
    ("", "marc_traces"),
    ("sunny_bay_roastery", ""),
    ("sunny-bay", "marc_traces"),          # hyphens need backticks in SQL; refuse rather than guess
    ("sunny_bay_roastery", "marc.traces"),  # a dot would split the name into three parts
])
def test_trace_location_rejects_names_that_are_not_plain_identifiers(catalog: str, schema: str) -> None:
    with pytest.raises(ValueError):
        script.build_trace_location(catalog, schema)


@pytest.mark.parametrize("name", ["marc-simb-uc", "/Shared/agentbricks_traces/", ""])
def test_experiment_name_must_be_absolute_path(name: str) -> None:
    with pytest.raises(ValueError):
        script.validate_experiment_name(name)


def test_create_links_new_experiment_to_uc_location(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict = {}

    def fake_set_experiment(experiment_name, trace_location):
        calls["name"] = experiment_name
        calls["location"] = trace_location
        return "experiment"

    monkeypatch.setattr(script.mlflow, "set_experiment", fake_set_experiment)
    monkeypatch.setattr(script.mlflow, "set_tracking_uri", lambda uri: calls.setdefault("uri", uri))

    result = script.create_trace_experiment(
        "sunny_bay_roastery", "marc_traces", "/Shared/agentbricks_traces/marc-x-uc", profile="p"
    )

    assert result == "experiment"
    assert calls["uri"] == "databricks://p"
    assert calls["name"] == "/Shared/agentbricks_traces/marc-x-uc"
    assert calls["location"].catalog_name == "sunny_bay_roastery"
    assert calls["location"].schema_name == "marc_traces"


def test_main_reports_bad_names_without_touching_mlflow(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(script.mlflow, "set_experiment", lambda **_: pytest.fail("must not create"))

    code = script.main(["--catalog", "bad-name", "--schema", "s", "--name", "/Shared/x"])

    assert code == 2
    assert "letters, digits or underscores" in capsys.readouterr().err


# Files participants copy (see the Lab 3 notebook, Step 1). None may name a specific workspace,
# deployment, store or experiment: those values live in each participant's own agent.toml.
COPIED = ["agent", "runtime", "scripts", "tests", "app.yaml", "pyproject.toml"]
WORKSPACE_VALUE = re.compile(
    r"marc-(tn|sim|simb)\b|thomas[_-]nguyen|agentbricks_traces/marc-|fe-sandbox|"
    r"\b7474\d{10}\b|hddjma|lzllrj|marc_simb"
)
THIS_FILE = Path(__file__).name


def test_copied_files_contain_no_workspace_values() -> None:
    offenders = []
    for entry in COPIED:
        path = ROOT / entry
        files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
        for file in files:
            if file.name == THIS_FILE or "__pycache__" in file.parts or file.suffix in {".pyc", ".png"}:
                continue
            text = file.read_text(errors="ignore")
            if WORKSPACE_VALUE.search(text):
                offenders.append(str(file.relative_to(ROOT)))
    assert offenders == []
