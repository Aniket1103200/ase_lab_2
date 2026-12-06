"""Tests for the pipeline."""

import lumen.core.pipeline as pipeline_module
from lumen.core.pipeline import Pipeline
from lumen.core.stage import Stage


class Doubler(Stage):
    """Doubles the value field."""

    def apply(self, records):
        """Doubles every value."""
        return [{**record, "value": record["value"] * 2} for record in records]


def test_pipeline_applies_stages_in_order():
    pipeline = Pipeline(stages=[Doubler(), Doubler()])
    assert pipeline.run([{"value": 1}]) == [{"value": 4}]


def test_pipeline_without_stages_returns_input():
    assert Pipeline(stages=[]).run([{"value": 1}]) == [{"value": 1}]


def test_pipeline_reads_max_batch_from_config(monkeypatch):
    monkeypatch.setattr(pipeline_module, "get_config", lambda: type("Config", (), {
        "get": lambda self, key, default=None: 125 if key == "pipeline.max_batch" else default
    })())
    assert Pipeline(stages=[]).max_batch == 125


def test_pipeline_max_batch_defaults_when_missing(monkeypatch):
    monkeypatch.setattr(pipeline_module, "get_config", lambda: type("Config", (), {
        "get": lambda self, key, default=None: default
    })())
    assert Pipeline(stages=[]).max_batch == 250
