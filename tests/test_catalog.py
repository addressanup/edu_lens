"""The first public companion saved the position in its bundled array as the item ID."""
import pytest

from src.ai.catalog import CHECKS, indexed_checks


def test_reordered_or_retired_catalog_keeps_android_1_4_reports_readable():
    legacy_displays = [
        "3/4 = ?/8", "2/3 = ?/6", "2/5 = ?/10", "5/6 = ?/18", "3/5 = ?/20",
        "2:3 = 6:?", "5:15 = 15:?", "4:10 = 6:?", "x + 7 = 11", "3x = 21",
        "x - 5 = 3", "3x + 2 = 17", "2x - 5 = 9", "3x/4 = ?x/12", "5x/6 = ?x/24",
    ]
    reordered = [item | {"retired": True} for item in reversed(CHECKS)]
    assert [item["display"] for item in indexed_checks(reordered)[:15]] == legacy_displays


@pytest.mark.parametrize("bad_id", [None, 0, True, 999])
def test_ambiguous_or_missing_exercise_ids_fail_during_load(bad_id):
    with pytest.raises(ValueError, match="ID"):
        indexed_checks([*CHECKS[:1], CHECKS[1] | {"id": bad_id}, *CHECKS[2:]])
