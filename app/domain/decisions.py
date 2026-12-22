"""From check results to a decision."""
from app.domain.changes import Change
from app.domain.checks import DATA_CHECKS, CheckResult

APPROVED, NEEDS_REVIEW, REJECTED = "approved", "needs_review", "rejected"


def decide(checks: list[CheckResult], change: Change) -> str:
    """The automatic decision on a new suggestion."""
    failing = {c.check for c in checks if not c.passed}
    if "column_exists" in failing:
        return REJECTED
    return NEEDS_REVIEW if failing or change.needs_person else APPROVED


def blocks_approval(checks: list[CheckResult]) -> list[CheckResult]:
    """Failures a person can't wave through. Judgement checks and risky changes are theirs to accept."""
    return [c for c in checks if not c.passed and c.check in DATA_CHECKS]
