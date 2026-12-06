"""Transform: dedupe."""

from __future__ import annotations

from lumen.core.registry import register
from lumen.core.stage import Stage


@register("dedupe")
class Dedupe(Stage):
    """Keeps the first record for each distinct value in a field."""

    def __init__(self, field: str = "id"):
        self.field = field

    def apply(self, records: list[dict]) -> list[dict]:
        """Returns records with later duplicate field values removed."""
        seen: set = set()
        out: list[dict] = []
        for record in records:
            value = record.get(self.field)
            if value not in seen:
                seen.add(value)
                out.append(dict(record))
        return out
