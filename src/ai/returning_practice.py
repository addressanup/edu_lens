"""Choose what to offer a returning learner from validated, text-free lesson history."""

from typing import NamedTuple


class SavedPractice(NamedTuple):
    """A previous check and its follow-up, independent of the worksheet currently in view."""

    item: int
    plan: str | None
    prior: dict | None
    elapsed: int | None

    @property
    def priority(self):
        # Offer guidance on outstanding gaps before another check on a skill already reviewed.
        return {"review": 0, "parallel": 1, "retention": 2, None: 3}[self.plan]


def returning_practice(attempts, catalog, now_ms):
    """Return exposure per item and the newest answered check per skill, in follow-up order."""
    seen = {}
    latest_by_skill = {}
    for attempt in sorted(attempts, key=lambda attempt: attempt["started"], reverse=True):
        item = attempt["item"]
        started = attempt["started"]
        seen.setdefault(item, started)
        if attempt["result"] == "asked" or catalog[item].get("retired"):
            continue
        skill = catalog[item]["skill"]
        if skill in latest_by_skill:
            continue

        elapsed = None
        days = max(0, (now_ms - started) // 86_400_000)
        if attempt["result"] != "matched" or attempt.get("reasoningStatus") != "valid":
            plan = "review"
        elif days >= 3:
            plan, elapsed = "retention", days
        else:
            plan = None
        latest_by_skill[skill] = SavedPractice(item, plan, attempt, elapsed)

    # Iteration is newest first. Equal timestamps retain the order sent by the device.
    return seen, sorted(latest_by_skill.values(), key=lambda practice: practice.priority)
