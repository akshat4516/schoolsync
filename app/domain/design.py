"""A table design: the columns of a suggestion or a saved version."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal, get_args

from app.domain.casting import DATE_FORMATS
from app.errors import InvalidSuggestion

Meaning = Literal[
    "student_id", "student_name", "class", "section", "date_of_birth", "admission_date", "house", "class_teacher",
    "room", "class_strength", "date", "attendance_status", "subject", "exam", "exam_date", "marks", "max_marks",
    "remarks", "other",
]
ColumnType = Literal["text", "integer", "decimal", "date", "boolean"]
MEANINGS = frozenset(get_args(Meaning))
NUMERIC_TYPES = frozenset({"integer", "decimal"})


@dataclass(frozen=True)
class Column:
    source_name: str
    meaning: str
    type: str
    can_be_empty: bool
    part_of_id: bool
    format: str | None = None
    empty_values: tuple[str, ...] = ()
    confidence: float | None = None

    @property
    def required(self) -> bool:
        """An empty value in this column makes the row unusable."""
        return self.part_of_id or not self.can_be_empty

    def rules(self) -> tuple:
        """Everything that affects the clean table. Confidence and the order of empty values don't."""
        return (self.meaning, self.type, self.format, self.can_be_empty, self.part_of_id, frozenset(self.empty_values))

    def to_dict(self) -> dict[str, Any]:
        out = {"source_name": self.source_name, "meaning": self.meaning, "type": self.type,
               "can_be_empty": self.can_be_empty, "part_of_id": self.part_of_id,
               "empty_values": list(self.empty_values)}
        if self.format is not None:
            out["format"] = self.format
        if self.confidence is not None:
            out["confidence"] = self.confidence
        return out


@dataclass(frozen=True)
class Design:
    columns: tuple[Column, ...]

    @classmethod
    def from_dicts(cls, columns: list[dict[str, Any]]) -> Design:
        """Build a design and check the rules that involve more than one field."""
        built = []
        for c in columns:
            col = Column(**{**c, "empty_values": tuple(c.get("empty_values") or ())})
            if col.type != "date":
                col = replace(col, format=None)
            elif col.format not in DATE_FORMATS:
                raise InvalidSuggestion(
                    f"Column '{col.source_name}' is a date, so it needs a format: one of {', '.join(DATE_FORMATS)}.")
            built.append(col)
        for field in ("source_name", "meaning"):
            values = [getattr(c, field) for c in built]
            repeated = sorted({v for v in values if values.count(v) > 1})
            if repeated:
                raise InvalidSuggestion(f"Each {field} can be used once. Repeated: {', '.join(repeated)}.")
        return cls(tuple(built))

    def to_dicts(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self.columns]

    @property
    def id_columns(self) -> tuple[Column, ...]:
        return tuple(c for c in self.columns if c.part_of_id)

    def by_meaning(self, meaning: str) -> Column | None:
        return next((c for c in self.columns if c.meaning == meaning), None)

    def with_overrides(self, overrides: list[dict[str, Any]]) -> Design:
        """Merge a person's changes in by source_name. Only the fields given change."""
        merged = {c.source_name: c.to_dict() for c in self.columns}
        for o in overrides:
            if o["source_name"] not in merged:
                raise InvalidSuggestion(f"Column '{o['source_name']}' is not in this suggestion, so it can't be changed.")
            merged[o["source_name"]].update(o)
        return Design.from_dicts(list(merged.values()))
