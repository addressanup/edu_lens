"""Fictional worksheets exercise the tool. These test judgments are engineering fixtures."""

import json

import pytest

from scripts import review_methods as methods


@pytest.fixture
def completed():
    packet = methods.template()
    packet["reviewer"] = "test-only"
    for case, group in zip(methods._corpus(), packet["questions"], strict=True):
        by_text = {case[kind]: judgment for kind, judgment in methods.ENGINEERING.items()}
        for row in group["reference"]:
            row["judgment"] = by_text[row["explanation"]]
        # Mirror the current tutor only to exercise the successful comparison path.
        # These are fictional test rows and provide no educator judgments.
        for row in group["notation"]:
            actual = methods._observed(group["item"], row["explanation"])
            row["judgment"] = next(name for name, outcome in methods.OUTCOMES.items()
                                   if outcome == (actual["method"], actual["phase"]))
        kind = list(methods.ENGINEERING)[case["item"] % 4]
        group["heldOut"] = [{"explanation": "My work was this. " + case[kind], "judgment": methods.ENGINEERING[kind]}]
    return packet


def test_blind_template_has_all_questions_and_labels_are_blank():
    form = methods.template()
    assert form["version"] == 2
    assert [q["item"] for q in form["questions"]] == list(range(15))
    assert form["reviewer"] == ""
    assert len(form["candidateSha256"]) == 64
    for q, case in zip(form["questions"], methods._corpus(), strict=True):
        assert q["display"] == methods.CHECKS[q["item"]]["display"]
        assert q["givenAnswer"] == methods.CHECKS[q["item"]]["answer"]
        assert q["heldOut"] == [{"explanation": "", "judgment": None}]
        assert {r["explanation"] for r in q["reference"]} == {case[kind] for kind in methods.ENGINEERING}
        assert {r["explanation"] for r in q["notation"]} == set(methods.NOTATION.get(q["item"], ()))
        assert all(set(r) == {"explanation", "judgment"} and r["judgment"] is None for r in q["reference"] + q["notation"])
    assert "3/4 × 2/2 = 6/8" in methods.NOTATION[0]
    assert {"3x+2=17; 3x=15; x=5", "(17-2)/3=5"} <= set(methods.NOTATION[11])


def test_engineering_examples_are_scored_through_the_lesson():
    result = methods.baseline()
    assert result["status"] == "engineering examples agree" and "reviewer" not in result and "notation" not in result
    assert result["reference"] == {
        "cases": 60, "agree": 60, "falseCredits": 0, "falseMisconceptions": 0, "differences": [],
    }


def test_completed_synthetic_form_preserves_source_and_counts(completed):
    report = methods.compare(completed)
    assert report["status"] == "reviewed cases agree"
    assert (report["reference"]["agree"], report["notation"]["agree"], report["heldOut"]["agree"]) == (60, 8, 15)
    assert report["reviewSha256"] == methods.fingerprint(completed)
    assert "reviewer" not in report and completed["reviewer"] not in json.dumps(report)


@pytest.mark.parametrize("change", [
    lambda r: r.update(private_note="private-marker"),
    lambda r: r["questions"][0].update(private_note="private-marker"),
    lambda r: r["questions"][0]["heldOut"][0].update(private_note="private-marker"),
    lambda r: r["questions"][0]["reference"][0].update(private_note="private-marker"),
    lambda r: r["questions"][0]["notation"][0].update(private_note="private-marker"),
    lambda r: r["questions"][0]["reference"].reverse(),
    lambda r: r["questions"][0]["notation"].reverse(),
    lambda r: r["questions"][0].update(givenAnswer=6.0),
    lambda r: r["questions"][0]["heldOut"][0].update(explanation="x" + " " * 1000),
    lambda r: r["questions"][0]["heldOut"][0].update(explanation="private-marker\ud800"),
    lambda r: r.update(reviewer="private-marker\udfff"),
])
def test_exact_structure_unicode_and_untrimmed_bounds_before_scoring(completed, monkeypatch, change):
    change(completed)
    monkeypatch.setattr(methods, "_observed", lambda *_: pytest.fail("Invalid worksheet reached scoring"))
    with pytest.raises(methods.ReviewError) as failure:
        methods.compare(completed)
    assert "private-marker" not in str(failure.value)


@pytest.mark.parametrize("engineering", [False, True])
def test_drift_during_comparison_discards_results(completed, monkeypatch, engineering):
    digests = iter((completed["candidateSha256"], "changed"))
    monkeypatch.setattr(methods, "_identity", lambda: next(digests))
    with pytest.raises(methods.ReviewError, match="candidate changed"):
        methods.baseline() if engineering else methods.compare(completed)


def test_extra_genuinely_distinct_held_out_rows_remain_supported(completed):
    completed["reviewer"] = "a" * 101
    completed["questions"][0]["heldOut"].append({"explanation": "I tried a drawing first.", "judgment": "clarify"})
    report = methods.compare(completed)
    assert report["heldOut"]["cases"] == 16
    assert completed["reviewer"] not in json.dumps(report)


def test_unrecognized_observation_cannot_echo_a_learner_explanation(completed, monkeypatch):
    observe = methods._observed
    monkeypatch.setattr(methods, "_observed", lambda item, text: observe(item, text) | {"gap": "private-marker"})
    with pytest.raises(methods.ReviewError) as failure:
        methods.compare(completed)
    assert "private-marker" not in str(failure.value)


def test_modes_distinguish_false_credits_false_misconceptions_and_missed_clarification(completed):
    group = completed["questions"][0]
    rows = {r["judgment"]: r for r in group["reference"]}
    rows["credit"]["judgment"] = "clarify"
    rows["review"]["judgment"] = "credit"
    rows["correct"]["judgment"] = "review"
    report = methods.compare(completed)
    assert report["status"] == "blocked"
    result = report["reference"]
    assert (result["agree"], result["falseCredits"], result["falseMisconceptions"]) == (57, 1, 1)
    assert {r["observed"]["phase"] for r in result["differences"]} == {"clarify", "finished"}
    for difference in result["differences"]:
        assert difference["item"] == 0
        row = group["reference"][difference["row"] - 1]
        assert row["judgment"] == difference["expected"]
        assert row["explanation"] not in json.dumps(report)
    assert report["heldOut"]["agree"] == 15


def test_held_out_mismatch_blocks_when_all_reference_cases_agree(completed):
    completed["questions"][0]["heldOut"][0]["judgment"] = "clarify"
    report = methods.compare(completed)
    assert report["status"] == "blocked" and report["heldOut"]["falseCredits"] == 1
    assert report["reference"]["agree"] == 60


def test_mismatch_in_fixed_notation_alone_blocks_and_preserves_other_results(completed):
    row = completed["questions"][11]["notation"][1]
    row["judgment"] = "clarify" if row["judgment"] == "credit" else "credit"
    report = methods.compare(completed)
    assert report["status"] == "blocked"
    assert (report["reference"]["agree"], report["notation"]["agree"], report["heldOut"]["agree"]) == (60, 7, 15)
    difference, = report["notation"]["differences"]
    assert (difference["item"], difference["row"], difference["expected"]) == (11, 2, row["judgment"])
    assert row["explanation"] not in json.dumps(report)


def test_notation_duplicate_check_preserves_grouping_and_mathematical_operations():
    normalize = methods._normalized
    assert normalize("(17-2)/3=5") == normalize("(17 − 2) ÷ 3 = 5.")
    assert normalize("(17-2)/3=5") != normalize("17-2/3=5")
    assert normalize("(17-2)/3=5") != normalize("(17+2)/3=5")
    assert normalize("3/4 × 2/2 = 6/8") == normalize("3 / 4 x 2 / 2 = 6 / 8")


def test_ungraded_help_request_is_reported_as_a_mismatch(completed):
    completed["questions"][0]["heldOut"][0]["explanation"] = "Can you explain?"
    report = methods.compare(completed)
    assert report["status"] == "blocked"
    actual = report["heldOut"]["differences"][0]["observed"]
    assert actual["method"] is None and actual["phase"] == "reason"


@pytest.mark.parametrize("issue", [
    "reviewer", "stale", "version", "missing_item", "duplicate_item", "changed_prompt", "changed_answer",
    "missing_reference", "duplicate_reference", "changed_reference", "empty_label", "invalid_label",
    "missing_held_out", "reference_copied", "duplicate_held_out", "blank_method", "empty_text", "too_long", "only_credit",
    "version_one", "omit_notation", "missing_notation", "changed_notation", "duplicate_notation",
    "extra_notation", "blank_notation", "notation_copied", "notation_copied_from_later_item",
])
def test_incomplete_or_substituted_evidence_blocks_before_grading(completed, issue, monkeypatch):
    group = completed["questions"][0]
    reference = group["reference"]
    held = group["heldOut"][0]
    if issue == "reviewer":
        completed["reviewer"] = " "
    elif issue == "stale":
        completed["candidateSha256"] = "0" * 64
    elif issue == "version":
        completed["version"] = True
    elif issue == "version_one":
        completed["version"] = 1
    elif issue == "missing_item":
        completed["questions"].pop()
    elif issue == "duplicate_item":
        completed["questions"][1] = group
    elif issue == "changed_prompt":
        group["display"] += " + 1"
    elif issue == "changed_answer":
        group["givenAnswer"] = 0
    elif issue == "missing_reference":
        reference.pop()
    elif issue == "duplicate_reference":
        reference[1] = reference[0]
    elif issue == "changed_reference":
        reference[0]["explanation"] += "!"
    elif issue == "omit_notation":
        del group["notation"]
    elif issue == "missing_notation":
        group["notation"].pop()
    elif issue == "changed_notation":
        group["notation"][0]["explanation"] += "!"
    elif issue == "duplicate_notation":
        group["notation"][1] = group["notation"][0]
    elif issue == "extra_notation":
        completed["questions"][1]["notation"] = [group["notation"][0]]
    elif issue == "blank_notation":
        group["notation"][0]["judgment"] = None
    elif issue == "notation_copied":
        held["explanation"] = "3 / 4 * 2 / 2 = 6 / 8"
    elif issue == "notation_copied_from_later_item":
        held["explanation"] = "3 X + 2 = 17, 3 x = 15, X = 5."
    elif issue == "empty_label":
        reference[0]["judgment"] = None
    elif issue == "invalid_label":
        held["judgment"] = ["credit"]
    elif issue == "missing_held_out":
        group["heldOut"] = []
    elif issue == "reference_copied":
        held["explanation"] = "   " + reference[0]["explanation"].upper() + "!!!"
    elif issue == "duplicate_held_out":
        completed["questions"][1]["heldOut"][0] = held
    elif issue == "blank_method":
        held["explanation"] = " . ! "
    elif issue == "empty_text":
        held["explanation"] = ""
    elif issue == "too_long":
        held["explanation"] = "x" * 1001
    else:
        for q in completed["questions"]:
            q["heldOut"][0]["judgment"] = "credit"
    monkeypatch.setattr(methods, "_observed", lambda *_: pytest.fail("An incomplete packet reached scoring"))
    with pytest.raises(ValueError):
        methods.compare(completed)


def test_answer_and_item_survive_method_decision(completed, monkeypatch):
    actual = methods._observed

    def changed(item, explanation):
        result = actual(item, explanation)
        if item == 0:
            result["answer"] = "revisit"
        return result

    monkeypatch.setattr(methods, "_observed", changed)
    report = methods.compare(completed)
    assert report["status"] == "blocked" and report["heldOut"]["agree"] == 14
    assert report["heldOut"]["differences"][0]["observed"]["answer"] == "revisit"


def test_cli_blocks_blank_or_malformed_input_without_disclosing_a_label(tmp_path, capsys):
    assert methods.main(["template"]) == 0
    blank = capsys.readouterr().out
    path = tmp_path / "review.json"
    for content in (blank, "{", '{"judgment":"review","judgment":"credit"}'):
        path.write_text(content)
        assert methods.main(["compare", str(path)]) == 1
        output = json.loads(capsys.readouterr().out)
        assert output["status"] == "blocked" and "differences" not in output


@pytest.mark.parametrize("payload", [
    b'{"private-marker":{"a":1,"a":2}}', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e900}',
    b'{"a":"\xff"}', b"[" * 1500 + b"]" * 1500, b" " * (1024 * 1024) + b"{}",
])
def test_cli_blocks_ambiguous_or_oversize_files_without_echo(tmp_path, capsys, monkeypatch, payload):
    monkeypatch.setattr(methods, "compare", lambda *_: pytest.fail("Invalid JSON reached the comparator"))
    path = tmp_path / "private-marker"
    path.write_bytes(payload)
    assert methods.main(["compare", str(path)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["status"] == "blocked"
    assert "private-marker" not in captured.out + captured.err


def test_cli_rejects_missing_or_symlinked_worksheets_and_masks_unexpected_failures(tmp_path, capsys, monkeypatch):
    path = tmp_path / "private-marker.json"
    link = tmp_path / "link"
    link.symlink_to(path)
    monkeypatch.setattr(methods, "compare", lambda *_: pytest.fail("Opened a link"))
    for name in (path, link):
        assert methods.main(["compare", str(name)]) == 1
        response = capsys.readouterr()
        assert "private-marker" not in response.out + response.err
    path.write_text("{}")
    assert methods.main(["compare", str(link)]) == 1
    capsys.readouterr()

    def faulty(_):
        raise ValueError("private-marker diagnostic")

    monkeypatch.setattr(methods, "compare", faulty)
    assert methods.main(["compare", str(path)]) == 1
    response = capsys.readouterr()
    assert "private-marker" not in response.out + response.err
