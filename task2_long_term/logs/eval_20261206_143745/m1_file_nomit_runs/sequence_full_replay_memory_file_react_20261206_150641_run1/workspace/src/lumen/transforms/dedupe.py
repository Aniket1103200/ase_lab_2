"""Transform: dedupe."""

from __future__ import annotations

from lumen.core.registry import register
from lumen.core.stage import Stage


@register("dedupe")
class Dedupe(Stage):
    """Removes records with a field value that has already appeared."""

    def __init__(self, field: str = "id"):
        self.field = field

    def apply(self, records: list[dict]) -> list[dict]:
        """Keeps the first record for each field value."""
        seen: set = set()
        out: list[dict] = []
        for record in records:
            value = record.get(self.field)
            if value in seen:
                continue
            seen.add(value)
            out.append(dict(record))
        return out
