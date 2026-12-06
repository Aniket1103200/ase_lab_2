"""Tests for dedupe."""

from lumen.transforms.dedupe import Dedupe


def test_dedupe_keeps_first_record_by_default_id():
    stage = Dedupe()
    assert stage.apply([
        {"id": 1, "value": "first"},
        {"id": 2, "value": "other"},
        {"id": 1, "value": "duplicate"},
    ]) == [
        {"id": 1, "value": "first"},
        {"id": 2, "value": "other"},
    ]


def test_dedupe_accepts_custom_field():
    stage = Dedupe(field="name")
    assert stage.apply([
        {"name": "Ada", "id": 1},
        {"name": "Lin", "id": 2},
        {"name": "Ada", "id": 3},
    ]) == [
        {"name": "Ada", "id": 1},
        {"name": "Lin", "id": 2},
    ]


def test_dedupe_is_registered():
    from lumen.core.registry import get_stage

    assert get_stage("dedupe") is Dedupe
