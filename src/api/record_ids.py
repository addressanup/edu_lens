"""Lesson identities shared by record validation, migration and sync."""

UUID_PATTERN = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
LEGACY_PREFIX = "legacy-"


def legacy_id(stamp: int) -> str:
    return f"{LEGACY_PREFIX}{stamp}"


def legacy_stamp(lesson_id: str) -> int | None:
    """Only a validated, migrated lesson ID encodes its original start time."""
    if lesson_id.startswith(LEGACY_PREFIX):
        return int(lesson_id.removeprefix(LEGACY_PREFIX))
    return None
