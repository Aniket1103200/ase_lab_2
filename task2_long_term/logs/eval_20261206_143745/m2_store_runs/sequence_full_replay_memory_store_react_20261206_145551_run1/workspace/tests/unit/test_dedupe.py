"""Tests for dedupe."""

from lumen.core.registry import get_stage
from lumen.transforms.dedupe import Dedupe


def test_dedupe_keeps_first_occurrence_by_id():
    records = [
        {"id": 1, "value": "first"},
        {"id": 2, "value": "other"},
        {"id": 1, "value": "duplicate"},
    ]

    assert Dedupe().apply(records) == records[:2]


def test_dedupe_uses_configured_field():
    records = [{"name": "first"}, {"name": "second"}, {"name": "first"}]

    assert Dedupe(field="name").apply(records) == records[:2]


def test_dedupe_is_registered():
    assert get_stage("dedupe") is Dedupe
