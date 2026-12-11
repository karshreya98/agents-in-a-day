"""Node spans: one per graph node, and the approval pause is recorded as paused, not as an error."""
import os

import pytest
from langgraph.errors import GraphInterrupt

os.environ["AGENT_DRY_RUN"] = "1"
os.environ.pop("AGENT_MEMORY_STORE", None)

from agent import agent as marc  # noqa: E402
from agent import dispatch  # noqa: E402


class FakeSpan:
    """Stands in for an MLflow span: records its name, outputs, and whether an exception left it."""

    started: list["FakeSpan"] = []

    def __init__(self, name: str) -> None:
        self.name = name
        self.outputs = None
        self.exception = None
        FakeSpan.started.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.exception = exc_type
        return False

    def set_inputs(self, inputs) -> None:
        self.inputs = inputs

    def set_outputs(self, outputs) -> None:
        self.outputs = outputs


@pytest.fixture
def spans(monkeypatch):
    FakeSpan.started = []
    monkeypatch.setattr(dispatch.mlflow, "start_span", lambda name, span_type: FakeSpan(name))
    return FakeSpan.started


def test_traced_node_records_its_output(spans) -> None:
    @dispatch._traced_node("score")
    def score(state):
        return {"ranked": [1]}

    assert score({}) == {"ranked": [1]}
    assert [s.name for s in spans] == ["score"]
    assert spans[0].outputs == {"ranked": [1]}
    assert spans[0].exception is None


def test_approval_pause_is_recorded_as_paused_not_as_error(spans) -> None:
    @dispatch._traced_node("approval_gate")
    def gate(state):
        raise GraphInterrupt(())

    with pytest.raises(GraphInterrupt):
        gate({})

    assert [s.name for s in spans] == ["approval_gate"]
    assert spans[0].outputs == {"status": "paused for human approval"}
    assert spans[0].exception is None, "the pause must leave the span without an exception"


def test_every_graph_node_is_traced_once() -> None:
    # The four nodes are wrapped; the wrapper is the only span source (autolog is off).
    for node in (dispatch.assess, dispatch.score, dispatch.approval_gate, dispatch.execute):
        assert node.__wrapped__ is not None, f"{node.__name__} is not wrapped by _traced_node"


def test_configure_does_not_enable_langchain_autolog(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(marc, "configure_tracing", lambda *args, **kwargs: calls.append((args, kwargs)))

    marc.configure()

    assert calls == [((), {})], "configure() must call the runtime tracing setup with no autolog argument"
