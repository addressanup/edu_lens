import json

import pytest

from scripts import packaged_performance as ui


def sample():
    return {"firstReportMs": 253, "historyMs": 130, "frames": 75, "jankyFrames": 3,
            "firstVisibleLessons": [100, 92, 84, 76], "firstVisibleSeconds": [100, 92, 84, 76]}


@pytest.mark.parametrize("size", [100, 1000, 2500])
def test_seeded_durations_follow_the_journal_order_even_for_same_time_reports(size):
    entries = ui.history_entries(size)
    assert len(entries) == size
    assert len({row["started"] for row in entries}) == size // 2
    ordered = sorted(entries, key=lambda row: (-row["started"], row["lessonId"]))
    assert [row["seconds"] for row in ordered] == list(range(size, 0, -1))
    assert ui.report(0)["seconds"] == 42  # Do not change server and native baseline fixtures.


@pytest.mark.parametrize("invalid", [
    {"firstReportMs": 15001}, {"historyMs": 15001}, {"frames": 0}, {"jankyFrames": 76}, {"firstReportMs": 0}, {"historyMs": -1},
    {"firstVisibleLessons": [100, 95, 95, 90]}, {"firstVisibleLessons": [100, 92, 96, 84]},
    {"firstVisibleLessons": [100, 90, 80]}, {"firstVisibleLessons": [100, 90, 80, 0]},
    {"firstVisibleLessons": [2500, 92, 84, 76]}, {"jankyFrames": True}, {"raw": "extra"},
    {"firstVisibleSeconds": [99, 92, 84, 76]}, {"firstVisibleSeconds": [100, 92, 83, 76]},
    {"firstVisibleSeconds": [100, 92, 84, 76.0]}, {"firstVisibleSeconds": [100, 92, 84]},
    {"firstVisibleSeconds": None},
])
def test_rejects_missing_motion_invalid_timings_and_unexpected_payload(invalid):
    with pytest.raises(RuntimeError):
        ui.check_metrics(sample() | invalid, 100)


def test_rates_are_weighted_by_actual_frames():
    first = sample()
    ui.check_metrics(first, 100)
    second = first | {"frames": 25, "jankyFrames": 12, "firstReportMs": 347}
    result = ui.summarize([first, second])
    assert result["medianFirstReportMs"] == 300
    assert result["frames"] == 100
    assert result["jankyPercent"] == 15


def test_metrics_are_read_only_after_successful_instrumentation(monkeypatch):
    calls = []

    class Device:
        def test(self, name, **opts):
            calls.append((name, opts))
            raise RuntimeError("interrupted")

        def run(self, *args):
            if "cat" in args:
                pytest.fail("read stale results after interruption")

    class Screen:
        def __init__(self, device):
            pass

        def launch(self):
            pass

        def wait(self, *_args, **_kwargs):
            pass

        def tap(self, node):
            pass

        def fill_learner_key(self, key):
            pass

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(ui, "Screen", Screen)
    with pytest.raises(RuntimeError, match="interrupted"):
        ui.exercise(Device(), "temporary", 100)
    assert calls == [("PackagedHistoryPerformanceTest", {"packagedHistorySize": "100"}), "closed"]
    assert "temporary" not in json.dumps(calls)


@pytest.mark.parametrize("failure", ["wrong-app", "wrong-instrumentation", "replaced-app", "replaced-instrumentation", None])
def test_each_installed_release_and_observer_are_checked_around_the_measured_ui(tmp_path, monkeypatch, failure):
    from contextlib import nullcontext

    class Device:
        def reverse(self, *_):
            return nullcontext()

    class Client:
        base_url = "http://127.0.0.1:3210"

    seen = []
    monkeypatch.setattr(ui, "record_service", lambda *_: nullcontext(Client()))
    monkeypatch.setattr(ui, "fresh_install", lambda *_: nullcontext())
    monkeypatch.setattr(ui, "sync", lambda *_args, **_kwargs: ({"cursor": 9}, {}))
    monkeypatch.setattr(ui, "verify", lambda *_args, **_kwargs: None)

    def installed(_device, package, digest):
        assert (package, digest) in {(ui.PACKAGE, "release"), (ui.TEST_PACKAGE, "instrumentation")}
        expected = {"wrong-app": 1, "wrong-instrumentation": 2, "replaced-instrumentation": 4, "replaced-app": 5}
        seen.append(digest)
        if expected.get(failure) == len(seen):
            raise RuntimeError("installed package changed")

    def measure(*_):
        seen.append("timed")
        return sample()

    monkeypatch.setattr(ui, "installed_bytes", installed)
    monkeypatch.setattr(ui, "exercise", measure)
    args = (Device(), tmp_path / "release.apk", 100, "release", "instrumentation")
    if failure:
        stage = "installed-before" if failure.startswith("wrong") else "installed-after"
        with pytest.raises(RuntimeError, match=stage):
            ui.trial(*args)
    else:
        assert ui.trial(*args) == sample()
        assert seen == ["release", "instrumentation", "timed", "instrumentation", "release"]
    if failure in ("wrong-app", "wrong-instrumentation"):
        assert "timed" not in seen


def test_packaged_command_binds_both_files_and_emits_times_ranges_and_swipe_counts(tmp_path, monkeypatch, capsys):
    import hashlib

    from scripts.android_package import Version
    from tests.test_android_history import EmulatorProperties

    release = tmp_path / "release.apk"
    tests = tmp_path / "test.apk"
    release.write_bytes(b"fake release")
    tests.write_bytes(b"fake instrumentation")
    digests = [hashlib.sha256(path.read_bytes()).hexdigest() for path in [release, tests]]
    monkeypatch.setattr(ui, "packaged_version", lambda _: Version("1.4.0", 6))
    monkeypatch.setattr(ui, "Emulator", EmulatorProperties)
    monkeypatch.setattr(ui.sys, "argv", ["ui", "--apk", str(release), "--test-apk", str(tests), "--size", "100", "--runs", "2"])
    values = iter([sample(), sample() | {"historyMs": 230}])

    def trial(_, apk, size, release_sha, test_sha):
        assert apk == release and size == 100 and [release_sha, test_sha] == digests
        return next(values)

    monkeypatch.setattr(ui, "trial", trial)
    ui.main()
    result = json.loads(capsys.readouterr().out)
    assert result["measurementVersion"] == 2
    assert [result["apkSha256"], result["instrumentationSha256"]] == digests
    assert result["emulator"]["displayPixels"] == "720x1600"
    assert result["sizes"]["100"]["completedTrials"] == 2 and result["sizes"]["100"]["verifiedSwipes"] == 6
    assert result["sizes"]["100"]["summary"]["historyMs"] == {"min": 130, "median": 180, "max": 230}


def test_changed_matrix_identity_withholds_packaged_results(tmp_path, monkeypatch, capsys):
    from scripts.android_package import Version

    apk = tmp_path / "synthetic.apk"
    apk.write_bytes(b"synthetic")
    monkeypatch.setattr(ui, "packaged_version", lambda _: Version("1.4.0", 6))
    monkeypatch.setattr(ui, "Emulator", object)
    environments = iter([{"workflowRevision": "a" * 40}, {"workflowRevision": "b" * 40}])
    monkeypatch.setattr(ui, "measurement_environment", lambda device: next(environments))
    monkeypatch.setattr(ui, "trial", lambda *_: sample())
    monkeypatch.setattr(ui.sys, "argv", ["ui", "--size", "100", "--runs", "1", "--apk", str(apk), "--test-apk", str(apk)])
    with pytest.raises(RuntimeError, match="environment"):
        ui.main()
    assert capsys.readouterr().out == ""
