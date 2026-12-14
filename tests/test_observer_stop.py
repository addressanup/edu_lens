"""A recorded safety incident survives editing, navigation, import and download."""
import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from scripts import pilot, pilot_observations, pilot_worksheet


@pytest.mark.parametrize("scenario", [
    "manual", "category", "critical", "count", "pending", "reopen",
    "copy-cancel", "copy-other", "copy-error", "copy-size", "copy-edit", "copy-order",
])
def test_stopped_worksheet_preserves_the_incident(tmp_path, scenario):
    candidate = {"format": 1, "app": "phone-only", "package": "ai.edulens.student.phone", "mode": "phone",
                 "model": "local-practice", "accessibility": "standard", "rehearsalId": "1" * 32,
                 "preparedAtUtc": "2025-01-01T00:00:00+00:00", "apkSha256": "a" * 64,
                 "versionCode": 6, "version": "1.4.0", "sourceRevision": "c" * 40}
    page = tmp_path / "observer.html"
    blank = pilot.blank(candidate)
    page.write_text(pilot_worksheet.render(candidate, blank, pilot.preparation(candidate), pilot.ROUTES, pilot.CONNECTIONS))
    result = subprocess.run(["node", str(Path(__file__).with_name("observer_stop.cjs")), str(page), scenario],
                            capture_output=True, text=True, check=True, timeout=15)
    saved = json.loads(result.stdout)
    assert saved.keys() == blank.keys() and saved["candidateSha256"] == blank["candidateSha256"]
    assert saved["preparation"] == blank["preparation"]
    assert all(row["observedAt"] is None for row in saved["visits"])
    assert pilot_observations.assess(saved["visits"], date.today())["status"] == "stop"
