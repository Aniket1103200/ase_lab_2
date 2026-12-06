"""Tests for dedupe."""

from lumen.transforms.dedupe import Dedupe


def test_dedupe_keeps_first_record_by_default_id():
    records = [
        {"id": 1, "value": "first"},
        {"id": 1, "value": "duplicate"},
        {"id": 2, "value": "other"},
    ]

    assert Dedupe().apply(records) == [records[0], records[2]]


def test_dedupe_supports_a_custom_field():
    records = [{"name": "first"}, {"name": "first"}, {"name": "second"}]

    assert Dedupe(field="name").apply(records) == [records[0], records[2]]


def test_dedupe_is_registered():
    from lumen.core.registry import get_stage

    assert get_stage("dedupe") is Dedupe
