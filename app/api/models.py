"""Request bodies. Strict: "true" is not a boolean and "1" is not a number."""
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.domain.design import ColumnType, Meaning


def _storable(text: str) -> str:
    """PostgreSQL text can't hold NUL characters or broken Unicode, so neither can any raw row."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("contains characters that aren't valid text") from None
    if "\x00" in text:
        raise ValueError("contains a NUL character")
    return text


Text = Annotated[str, AfterValidator(_storable)]
SourceName = Annotated[Text, Field(min_length=1, max_length=200)]


class Body(BaseModel):
    model_config = ConfigDict(strict=True)


class ColumnIn(Body):
    source_name: SourceName
    meaning: Meaning
    type: ColumnType
    format: str | None = None
    can_be_empty: bool
    part_of_id: bool
    empty_values: list[Text] = []
    confidence: Annotated[float, Field(ge=0, le=1)] | None = None


class SuggestionIn(Body):
    tenant_id: str | None = None
    dataset: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
    columns: Annotated[list[ColumnIn], Field(min_length=1)]


class ColumnOverride(Body):
    """Only the fields that are sent change, and none of them can be null."""
    source_name: SourceName
    meaning: Meaning = None
    type: ColumnType = None
    format: str = None
    can_be_empty: bool = None
    part_of_id: bool = None
    empty_values: list[Text] = None


class ApprovalIn(Body):
    approved_by: Text | None = None
    columns: list[ColumnOverride] = []

    def overrides(self) -> list[dict[str, Any]]:
        return [c.model_dump(exclude_unset=True) for c in self.columns]


class BuildIn(Body):
    version: int


class JoinSide(Body):
    dataset: Text
    column: Meaning
    version: int | None = None


class JoinIn(Body):
    left: JoinSide
    right: JoinSide
