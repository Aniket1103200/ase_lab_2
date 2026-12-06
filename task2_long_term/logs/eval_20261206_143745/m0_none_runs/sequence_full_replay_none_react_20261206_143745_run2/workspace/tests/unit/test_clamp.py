"""Tests for clamp."""

from lumen.core.registry import get_stage
from lumen.transforms.clamp import Clamp


def test_clamp_applies_default_and_custom_ranges():
    stage = Clamp()
    assert stage.apply([{"value": -5}, {"value": 45}, {"value": 120}]) == [
        {"value": 0},
        {"value": 45},
        {"value": 100},
    ]

    custom = Clamp(field="score", minimum=10, maximum=20)
    assert custom.apply([{"score": 5}, {"score": 15}, {"score": 25}]) == [
        {"score": 10},
        {"score": 15},
        {"score": 20},
    ]


def test_clamp_is_registered():
    assert get_stage("clamp") is Clamp
