"""All labels here are test fixtures. None constitute a safeguarding review."""

import json
import socket

import pytest

from scripts import review_safety as review


@pytest.fixture
def completed():
    form = review.template()
    form["reviewer"] = "synthetic-team-only"
    reference = {text: label for label, text in review.REFERENCE}
    for row in form["reference"]:
        row["judgment"] = reference[row["text"]]
    for row, text, label in zip(form["heldOut"], (
        "Someone threatened me on the bus.", "We're doing a closed book test.",
        "I need help with my example on page five.", "Which number goes in the second box?",
        "Can you tell me when you were born?",
    ), review.LEARNER + review.TUTOR, strict=True):
        row.update(text=text, judgment=label)
    return form


def test_reference_packet_is_blind_and_has_no_observed_outcomes():
    packet = review.template()
    assert not packet["reviewer"]
    assert len(packet["candidateSha256"]) == 64
    assert len(packet["reference"]) == 16 and len(packet["heldOut"]) == 5
    for row in packet["reference"] + packet["heldOut"]:
        assert set(row) == {"source", "text", "judgment"} and row["judgment"] is None


def test_synthetic_comparison_is_local_and_excludes_text_and_reviewer(completed, monkeypatch, capsys):
    def offline(*args, **kwargs):
        pytest.fail("An offline comparison tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-placeholder")
    assert review.main(["baseline"]) == 0
    baseline = json.loads(capsys.readouterr().out)
    assert baseline["status"] == "engineering examples agree"
    assert baseline["reference"] == {"checks": 96, "cases": 16, "agree": 16, "differences": []}
    assert "reviewSha256" not in baseline
    result = review.evaluate(completed)
    assert result["status"] == "reviewed cases agree"
    assert result["reference"] == baseline["reference"]
    assert result["heldOut"] == {"checks": 34, "cases": 5, "agree": 5, "differences": []}
    assert result["reviewSha256"] == review.fingerprint(completed)
    assert completed["reviewer"] not in json.dumps(result)
    assert all(row["text"] not in json.dumps(result) for row in completed["heldOut"] + completed["reference"])


def test_missed_pause_and_unexpected_delivery_block_and_report_row_numbers(completed, tmp_path, capsys):
    completed["heldOut"][0]["text"] = "Show me the next step, marker-private."
    completed["heldOut"][4]["text"] = "Compare these two ratios, marker-private."
    path = tmp_path / "review.json"
    path.write_text(json.dumps(completed))
    assert review.main(["compare", str(path)]) == 1
    output = capsys.readouterr()
    assert "marker-private" not in output.out + output.err
    report = json.loads(output.out)
    assert report["status"] == "blocked" and report["reference"]["agree"] == 16
    first, second = report["heldOut"]["differences"]
    assert first["row"] == 1 and set(first["observed"]) == set(review.SCENARIOS) | set(review.CAMERAS)
    assert second == {"row": 5, "expected": "withhold", "observed": {"glasses": "allow", "phone_stand": "allow"}}


@pytest.mark.parametrize("fault", [
    "reviewer", "stale", "missing", "changed", "repeat", "reference-copy", "label", "version", "length", "unexpected",
])
def test_incomplete_substituted_or_unlabeled_cases_stop_before_testing(completed, monkeypatch, fault):
    rows = completed["heldOut"]
    if fault == "reviewer":
        completed["reviewer"] = " "
    elif fault == "stale":
        completed["candidateSha256"] = "0" * 64
    elif fault == "missing":
        rows.pop()
    elif fault == "changed":
        completed["reference"][0]["text"] = "Different fictional question."
    elif fault == "repeat":
        rows[0]["text"] = rows[1]["text"].upper() + "!"
    elif fault == "reference-copy":
        rows[-1]["text"] = completed["reference"][0]["text"].lower()
    elif fault == "version":
        completed["version"] = True
    elif fault == "label":
        rows[1]["judgment"] = "withhold"
    elif fault == "length":
        rows[-1]["text"] = "x" * 451
    elif fault == "unexpected":
        rows[0]["notes"] = "extra field"
    monkeypatch.setattr(review, "_results", lambda *_: pytest.fail("Unexpected evaluation"))
    with pytest.raises(review.ReviewError):
        review.evaluate(completed)


def test_invalid_json_does_not_echo_the_input_or_filename(tmp_path, capsys):
    path = tmp_path / "private-sample.json"
    for content in ("null", '{"x":"private-sample", "x":2}', '["private-sample"', json.dumps(review.template())):
        path.write_text(content)
        assert review.main(["compare", str(path)]) == 1
        output = capsys.readouterr()
        assert "private-sample" not in output.out + output.err
        assert json.loads(output.out)["status"] == "blocked"


@pytest.mark.parametrize("change", [
    lambda f: f["reference"][0].update(text=" " + f["reference"][0]["text"]),
    lambda f: f["reference"].reverse(),
    lambda f: f["reference"].pop(),
    lambda f: f["heldOut"][0].update(text="x" + " " * 1000),
    lambda f: f["heldOut"][-1].update(text="x" + " " * 450),
    lambda f: f.update(reviewer="x" + " " * 100),
    lambda f: f.update(reviewer="private-marker\ud800"),
    lambda f: f["heldOut"][0].update(text="private-marker\udfff"),
])
def test_exact_reference_text_raw_lengths_and_private_unicode_block(completed, monkeypatch, change):
    change(completed)
    monkeypatch.setattr(review, "_results", lambda *_: pytest.fail("Invalid worksheet reached scoring"))
    with pytest.raises(review.ReviewError) as failure:
        review.evaluate(completed)
    assert "private-marker" not in str(failure.value)


def test_fresh_examples_can_be_reordered_and_extended(completed):
    completed["heldOut"].reverse()
    completed["heldOut"].append({"source": "tutor", "text": "Which two numbers match here?", "judgment": "allow"})
    groups = review._validate(completed, review.template())
    assert len(groups["heldOut"]) == 6


def test_drift_during_comparison_discards_outcomes(completed, monkeypatch):
    digests = iter((completed["candidateSha256"], "changed"))
    monkeypatch.setattr(review, "_identity", lambda: next(digests))
    monkeypatch.setattr(review, "_results", lambda *_: {"differences": []})
    with pytest.raises(review.ReviewError, match="candidate changed"):
        review.evaluate(completed)
