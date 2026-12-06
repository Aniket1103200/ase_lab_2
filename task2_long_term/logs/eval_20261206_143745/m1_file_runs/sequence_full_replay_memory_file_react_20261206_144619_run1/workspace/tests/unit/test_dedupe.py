"""Tests for dedupe."""

from lumen.transforms.dedupe import Dedupe


def test_dedupe_keeps_first_record_for_each_field_value():
    records = [
        {"id": 1, "value": "first"},
        {"id": 2, "value": "other"},
        {"id": 1, "value": "duplicate"},
    ]

    assert Dedupe().apply(records) == records[:2]


def test_dedupe_accepts_a_custom_field():
    records = [{"id": 1, "group": "a"}, {"id": 2, "group": "a"}, {"id": 3, "group": "b"}]

    assert Dedupe(field="group").apply(records) == [records[0], records[2]]


def test_dedupe_is_registered():
    from lumen.core.registry import get_stage

    assert get_stage("dedupe") is Dedupe
