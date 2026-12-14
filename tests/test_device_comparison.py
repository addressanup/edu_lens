"""Only independently recorded, comparable physical-device trials can inform the pilot."""

import json
from uuid import uuid4

import pytest

from scripts import compare_device_trials as comparison
from scripts.android_package import PACKAGE, PHONE_PACKAGE
from scripts.device_protocol import load_protocol


@pytest.fixture
def batches(tmp_path):
    protocol = tmp_path / "trial.json"
    protocol.write_text(
        json.dumps(
            {
                "mode": "phone",
                "task": "interruption",
                "seconds": 30,
                "repetitions": 3,
                "setup": "Private fixture instructions",
                "maxPeakAppPssKiB": 60000,
                "maxJankyPercent": 10,
            }
        )
    )
    base = tmp_path / "baseline"
    candidate = tmp_path / "candidate"
    reading = {"batteryStatus": "charging", "batteryPercent": 80, "batteryTemperatureC": 32, "appPssKiB": 45000}
    for group, directory in enumerate((base, candidate)):
        directory.mkdir()
        for i in range(3):
            run = {
                "format": 2,
                "captureId": str(uuid4()),
                "startedUtc": f"2026-12-12T00:0{group * 3 + i}:00.000Z",
                "trial": load_protocol(protocol) | {"serverRevision": "a" * 40},
                "versionName": "1.4.0",
                "versionCode": 6,
                "scope": "phone-only-local",
                "package": PHONE_PACKAGE,
                "apkSha256": ("c" if group else "b") * 64,
                "signerSha256": None,
                "device": {"model": "Fixture Phone", "androidApi": 35, "abi": "arm64-v8a"},
                "before": reading,
                "after": reading,
                "peakAppPssKiB": 50000 + i * 1000 + group * 500,
                "elapsedSeconds": 31.0,
                "requestedSeconds": 30,
                "sampleCount": 7,
                "renderedFrames": 10 * (i + 1),
                "jankyFrames": i,
                "jankyPercent": round(10 * i / (i + 1), 2),
            }
            (directory / f"{i}.json").write_text(json.dumps(run))
    return protocol, base, candidate


def edit(path, **changes):
    data = json.loads(path.read_text())
    for key, value in changes.items():
        if isinstance(value, dict):
            data[key].update(value)
        else:
            data[key] = value
    path.write_text(json.dumps(data))


def arguments(batches):
    plan, old, new = batches
    return ["--protocol", str(plan), "--baseline", str(old), "--candidate", str(new)]


def test_weighted_frames_and_memory_range(batches):
    result = comparison.compare(*batches)
    assert result["candidateBudget"] == "within"
    assert result["candidate"]["budgetMisses"] == {"memory": 0, "frames": 0}
    assert result["candidate"]["pooledJankyPercent"] == 5
    assert result["candidate"]["peakAppPssKiB"] == {"min": 50500, "median": 51500, "max": 52500}
    assert result["medianPeakChangeKiB"] == 500
    assert "Private" not in json.dumps(result)


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"peakAppPssKiB": 60001}, "memory"),
        ({"renderedFrames": 100000, "jankyFrames": 10001, "jankyPercent": 10.0}, "frames"),
        ({"renderedFrames": 0, "jankyFrames": 0, "jankyPercent": None}, "missing"),
    ],
)
def test_an_individual_miss_cannot_be_hidden_by_a_median_or_rounded_percentage(batches, changes, reason, capsys):
    edit(batches[2] / "2.json", **changes)
    assert comparison.main(arguments(batches)) == 1
    result = json.loads(capsys.readouterr().out)
    if reason == "missing":
        assert result["candidateBudget"] == "incomplete"
    else:
        assert result["candidateBudget"] == "exceeded" and result["candidate"]["budgetMisses"][reason] == 1


def test_unbudgeted_glasses_standby_uses_null_instead_of_zero_percent(batches):
    plan, base, new = batches
    edit(plan, mode="glasses", task="standby", maxPeakAppPssKiB=None, maxJankyPercent=None)
    for directory in (base, new):
        for path in directory.iterdir():
            edit(
                path,
                scope="dual-mode-distribution",
                package=PACKAGE,
                signerSha256="d" * 64,
                trial=load_protocol(plan),
                renderedFrames=0,
                jankyFrames=0,
                jankyPercent=None,
            )
    result = comparison.compare(*batches)
    assert result["candidateBudget"] == "unbudgeted"
    assert result["candidate"]["pooledJankyPercent"] is None
    edit(new / "1.json", signerSha256="e" * 64)
    with pytest.raises(ValueError):
        comparison.compare(*batches)


@pytest.mark.parametrize(
    "change",
    [
        {"format": 1},
        {"format": True},
        {"sampleCount": 8},
        {"elapsedSeconds": 29.99},
        {"elapsedSeconds": float("inf")},
        {"startedUtc": "2026-12-12T00:00:15.000Z"},
        {"startedUtc": "2026-02-30T00:10:00.000Z"},
        {"captureId": "Private serial"},
        {"device": {"androidApi": 29}},
        {"device": {"model": "sdk_gphone64_arm64"}},
        {"device": {"abi": "x86"}},
        {"device": {"serial": "Private serial"}},
        {"trial": {"serverRevision": "4" * 40}},
        {"trial": {"seconds": 10}},
        {"trial": {"mode": "glasses"}},
        {"trial": {"protocolSha256": "b" * 64}},
        {"trial": {"repetitions": 5}},
        {"versionCode": 7},
        {"versionName": "1.4.1"},
        {"apkSha256": "a" * 64},
        {"package": PACKAGE},
        {"signerSha256": "e" * 64},
        {"before": {"appPssKiB": 52000}},
        {"after": {"batteryPercent": -1}},
        {"renderedFrames": True},
        {"jankyPercent": 0.1},
        {"jankyFrames": 22},
        {"after": {"batteryTemperatureC": float("nan")}},
    ],
)
def test_malformed_mixed_and_private_inputs_are_blocked_without_echo(batches, change, capsys):
    edit(batches[2] / "0.json", **change)
    assert comparison.main(arguments(batches)) == 1
    result = capsys.readouterr()
    assert not result.out and "blocked" in result.err and "Private" not in result.err
    assert str(batches[0].parent) not in result.err


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "failed",
        "extra",
        "duplicate",
        "reused-id",
        "symlink",
        "same-build",
        "changed-budget",
        "changed-setup",
        "changed-task",
    ],
)
def test_reused_partial_or_retrospectively_changed_evidence_is_blocked(batches, issue):
    plan, old, new = batches
    target = new / "2.json"
    if issue == "missing":
        target.unlink()
    elif issue == "failed":
        target.write_bytes(b"")
    elif issue == "extra":
        (old / "discarded.json").write_bytes(b"")
    elif issue == "duplicate":
        target.write_text('{"format": 1, ' + target.read_text()[1:])
    elif issue == "reused-id":
        edit(target, captureId=json.loads((old / "1.json").read_text())["captureId"])
    elif issue == "symlink":
        target.symlink_to(target.rename(new.parent / "external.json"))
    elif issue == "same-build":
        for path in new.iterdir():
            edit(path, apkSha256="b" * 64)
    elif issue == "changed-budget":
        edit(plan, maxJankyPercent=99)
    elif issue == "changed-setup":
        edit(plan, setup="A different fixture.")
    else:
        edit(plan, task="history")
    with pytest.raises(ValueError):
        comparison.compare(*batches)


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "both"},
        {"setup": "   "},
        {"task": "Private"},
        {"repetitions": 2},
        {"seconds": True},
        {"maxJankyPercent": 101},
        {"maxPeakAppPssKiB": -1},
    ],
)
def test_reject_invalid_protocol(batches, change):
    edit(batches[0], **change)
    with pytest.raises(ValueError):
        load_protocol(batches[0])


@pytest.mark.parametrize("group", [1, 2])
def test_missing_interior_reading_blocks_memory_claim_in_either_batch(batches, group):
    path = batches[group] / "0.json"
    edit(path, sampleCount=6)
    assert comparison.compare(*batches)["candidateBudget"] == "incomplete"
    edit(path, sampleCount=2)
    with pytest.raises(ValueError):
        comparison.compare(*batches)
    edit(path, peakAppPssKiB=45000)
    assert comparison.compare(*batches)["candidateBudget"] == "incomplete"


def test_frame_budget_is_inclusive_at_exact_decimal_threshold(batches):
    plan, base, new = batches
    edit(plan, maxJankyPercent=0.57)
    for directory in (base, new):
        for path in directory.iterdir():
            edit(path, trial=load_protocol(plan), renderedFrames=10000, jankyFrames=57, jankyPercent=0.57)
    assert comparison.compare(*batches)["candidateBudget"] == "within"


def test_compare_server_revisions_without_relabeling_same_app(batches):
    for path in batches[2].iterdir():
        edit(path, apkSha256="b" * 64, trial={"serverRevision": "c" * 40})
    assert comparison.compare(*batches)["candidateBudget"] == "within"
    for path in batches[2].iterdir():
        edit(path, versionCode=7)
    with pytest.raises(ValueError):
        comparison.compare(*batches)
