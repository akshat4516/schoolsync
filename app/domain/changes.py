"""What changed between two designs, and whether a person has to agree to it."""
from dataclasses import dataclass, replace

from app.domain.design import Column, Design


@dataclass(frozen=True)
class Change:
    type: str | None  # None when nothing changed
    needs_person: bool = False


def compare(old: Design | None, new: Design) -> Change:
    if old is None:
        return Change("first_version")
    before = {c.source_name: c for c in old.columns}
    after = {c.source_name: c for c in new.columns}
    added = [c for name, c in after.items() if name not in before]
    removed = [c for name, c in before.items() if name not in after]
    edited = [(c, after[name]) for name, c in before.items() if name in after and c.rules() != after[name].rules()]
    if not (added or removed or edited):
        return Change(None)

    kind = _classify(added, removed, edited)
    renamed = {removed[0].source_name: added[0].source_name} if kind == "column_renamed" else {}
    old_id = {renamed.get(c.source_name, c.source_name) for c in old.id_columns}
    new_id = {c.source_name for c in new.id_columns}
    loses_required = kind != "column_renamed" and any(not c.can_be_empty for c in removed)
    return Change(kind, needs_person=kind == "other" or loses_required or old_id != new_id)


def _classify(added: list[Column], removed: list[Column], edited: list[tuple[Column, Column]]) -> str:
    if edited:
        only_widened = all(a.type == "integer" and replace(a, type="decimal").rules() == b.rules() for a, b in edited)
        return "type_widened" if only_widened and not added and not removed else "other"
    if not removed:
        return "column_added"
    if not added:
        return "column_removed"
    if len(added) == len(removed) == 1 and (added[0].meaning, added[0].type) == (removed[0].meaning, removed[0].type):
        return "column_renamed"
    return "other"
