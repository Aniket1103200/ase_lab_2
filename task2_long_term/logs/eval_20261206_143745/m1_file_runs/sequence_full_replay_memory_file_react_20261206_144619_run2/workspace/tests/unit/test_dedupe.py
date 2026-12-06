"""Tests for the dedupe transform."""

from lumen.core.registry import get_stage
from lumen.transforms.dedupe import Dedupe


def test_dedupe_keeps_first_record_for_each_id():
    records = [
        {"id": 1, "value": "first"},
        {"id": 1, "value": "duplicate"},
        {"id": 2, "value": "other"},
    ]

    assert Dedupe().apply(records) == [records[0], records[2]]


def test_dedupe_can_use_a_different_field():
    records = [{"group": "a", "value": 1}, {"group": "a", "value": 2}]

    assert Dedupe(field="group").apply(records) == [records[0]]


def test_dedupe_is_registered():
    assert get_stage("dedupe") is Dedupe
