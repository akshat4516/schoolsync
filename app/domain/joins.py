"""Is a join safe? Decided from counts, never from column names."""
from dataclasses import asdict, dataclass
from typing import Any

MIN_MATCH_PERCENT = 95


@dataclass(frozen=True)
class JoinCounts:
    left_rows: int
    right_rows: int
    left_non_empty: int
    left_matched: int       # non-empty left rows with at least one right row
    left_unique: bool
    right_unique: bool
    double_counts: bool     # some left row matches more than one right row


def assess(c: JoinCounts) -> dict[str, Any]:
    kind = f"{'one' if c.left_unique else 'many'}_to_{'one' if c.right_unique else 'many'}"
    enough = c.left_non_empty > 0 and c.left_matched * 100 >= c.left_non_empty * MIN_MATCH_PERCENT
    out = asdict(c)
    del out["left_non_empty"], out["left_matched"]
    return {**out, "kind": kind,
            "match_rate": c.left_matched / c.left_non_empty if c.left_non_empty else 0.0,
            "decision": "safe" if enough and not c.double_counts else "unsafe"}
