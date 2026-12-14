import json
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import history_batch as batch
from scripts import packaged_performance as ui

PRIVATE = "private synthetic command and screen contents"


@pytest.mark.parametrize(("broken", "stage"), [
    ({"screen"}, "packaged-observation"),
    ({"reverse"}, "trial"),
    ({"uninstall"}, "trial"),
    ({"screen", "reverse", "uninstall"}, "trial"),
    (set(), "history-not-opened"),
])
def test_packaged_failure_survives_cleanup_without_losing_the_later_error(tmp_path, monkeypatch, capsys, broken, stage):
    closed = []

    def close(name):
        closed.append(name)
        if name in broken:
            raise RuntimeError(PRIVATE)

    @contextmanager
    def resource(name):
        try:
            yield
        finally:
            close(name)

    device, screen = Mock(), Mock()
    screen.close.side_effect = lambda: close("screen")
    device.test.side_effect = batch.HistoryFailure("history-not-opened")
    device.reverse.side_effect = lambda *_: resource("reverse")
    monkeypatch.setattr(ui, "Screen", lambda _: screen)
    monkeypatch.setattr(ui, "record_service", lambda *_: nullcontext(SimpleNamespace(base_url="http://127.0.0.1:3210")))
    monkeypatch.setattr(ui, "fresh_install", lambda *_: resource("uninstall"))
    monkeypatch.setattr(ui, "installed_bytes", lambda *_: None)
    monkeypatch.setattr(ui, "sync", lambda *a, **kw: ({"cursor": 1}, {}))
    path = tmp_path / "report.json"
    options = SimpleNamespace(size=100, runs=1, report=path)

    with (pytest.raises(RuntimeError) as stopped,
          batch.history_batch(options, (100,), ui.PACKAGE, 1, ui.summarize) as measure):
        measure({}, dict, lambda size: ui.trial(device, tmp_path / "app.apk", size, "app", "tests"))

    data = json.loads(path.read_bytes())
    assert closed == ["screen", "reverse", "uninstall"]
    assert data["outcome"] == "failed" and data["stage"] == stage and "sizes" not in data
    assert data["partialTrials"] == {"100": []}
    if broken:
        assert data["observationFailure"] == "history-not-opened"
        if stage == "trial":
            assert type(stopped.value) is RuntimeError and str(stopped.value) == PRIVATE
        else:
            assert stopped.value.stage == "packaged-observation"
    else:
        assert "observationFailure" not in data and stopped.value is device.test.side_effect
    captured = capsys.readouterr()
    assert PRIVATE not in captured.err + captured.out + path.read_text()
    if broken:
        assert "history-not-opened" not in captured.err + captured.out


@pytest.mark.parametrize("source", ["unknown", "surrounding", "cycle"])
def test_only_a_recognized_failure_inside_this_batch_can_be_recovered(tmp_path, capsys, source):
    path = tmp_path / "report.json"
    options = SimpleNamespace(size=100, runs=1, report=path)

    def trial(_):
        if source == "unknown":
            try:
                raise batch.HistoryFailure(PRIVATE)
            finally:
                raise OSError(PRIVATE)
        if source == "cycle":
            try:
                raise RuntimeError(PRIVATE)
            except RuntimeError as previous:
                error = OSError(PRIVATE)
                previous.__context__ = error
                raise error
        raise OSError(PRIVATE)

    try:
        raise batch.HistoryFailure("history-wrong-newest")
    except batch.HistoryFailure:
        with pytest.raises(OSError), batch.history_batch(options, (100,), ui.PACKAGE, 1, list) as measure:
            measure({}, dict, trial)
    data = json.loads(path.read_bytes())
    assert data["outcome"] == "failed" and data["stage"] == "trial" and "observationFailure" not in data
    assert PRIVATE not in path.read_text() + capsys.readouterr().err
