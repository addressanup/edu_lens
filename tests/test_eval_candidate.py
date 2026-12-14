"""Qualify deterministic synthetic measurements without a network connection or paid provider."""

import json
import shutil
from contextlib import nullcontext

import pytest

from scripts import eval_candidate as candidate
from scripts import eval_compare, eval_pages, eval_session
from scripts.eval_evidence import fingerprint, read_json, read_manifest
from scripts.eval_review import assess_review, review_template
from tests.test_eval_session import lesson  # noqa: F401 -- shared in-process product fixture

MODEL = "gpt-realtime-2.1"


def _read(path):
    return json.loads(path.read_text())


def _save(path, data):
    path.write_text(json.dumps(data))


@pytest.fixture
def measured(lesson, tmp_path, monkeypatch):  # noqa: F811 -- pytest injects the imported fixture
    return _measure(lesson[0], monkeypatch, tmp_path / "candidate")


def _measure(provider, monkeypatch, folder, model=MODEL):
    provider.model = model
    provider.reads.clear()
    provider.guided.clear()
    cases = candidate._cases()
    provider.cases = [case for name in candidate.WORKLOADS for case in cases[name]]
    monkeypatch.setattr(eval_pages, "connect", eval_session.connect)
    monkeypatch.setattr(eval_pages, "health", eval_session.health)
    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    record = candidate.measure(folder, model, .5)
    assert record["status"] == "awaiting reviews", record
    assert set(record["workloads"]) == set(candidate.WORKLOADS)
    remaining = record["budgetUsd"]
    for name in candidate.WORKLOADS:
        report = _read(folder / f"{name}.json")
        assert report["runBudgetUsd"] == remaining
        remaining = round(remaining - report["pricedPortionUsd"], 9)
        if name != "pages":
            review = review_template(report)
            review["reviewer"] = "synthetic regression fixture"
            for row in review["explanations"]:
                row["judgments"] = dict.fromkeys(review["criteria"], True)
            _save(folder / f"{name}-review.json", review)
    assert .5 - remaining == pytest.approx(record["pricedPortionUsd"])
    monkeypatch.setattr(candidate, "local_server", lambda **_: pytest.fail("unexpected network during qualification"))
    return folder


def test_complete_candidate_replays_measurements_and_both_attributed_reviews(measured):
    result = candidate.qualify(measured, MODEL)
    assert result["status"] == "qualified", result
    assert result["workloads"]["pages"]["exactReadbacks"] == 20
    assert [result["workloads"][name]["reviewedExplanations"] for name in ("core", "additional")] == [9, 9]
    assert result["usageComplete"] and result["pricedPortionUsd"] > 0
    with pytest.raises(FileExistsError):
        candidate.measure(measured, MODEL, .5)


@pytest.mark.parametrize(("first_two", "expected_invalid"), [("1/2=?/4", 0), ("malformed page result", 2)])
def test_page_measurement_distinguishes_incorrect_reads_from_invalid_provider_output(
    lesson, monkeypatch, first_two, expected_invalid,  # noqa: F811 -- shared in-process product fixture
):
    provider, _ = lesson
    cases = candidate._cases()["pages"]
    provider.cases = [case | {"expected": first_two} if index < 2 else case for index, case in enumerate(cases)]
    monkeypatch.setattr(eval_pages, "connect", eval_session.connect)
    monkeypatch.setattr(eval_pages, "health", eval_session.health)
    report = eval_pages.evaluate("isolated", candidate.PAGES, cases, .5)
    assert report["correctReadbacks"] == 18 and report["usageComplete"]
    assert provider.metrics.snapshot()["operations"]["page"]["outcomes"]["invalid"] == expected_invalid
    assert (report["status"] == "pass") is (expected_invalid == 0)
    if expected_invalid:
        with pytest.raises(ValueError, match="outcomes"):
            candidate._check_pages(report, cases)
    else:
        assert candidate._check_pages(report, cases)["exactReadbacks"] == 18


def test_offline_qualification_requires_all_server_outcomes(measured):
    record = _read(measured / "measurement.json")
    for workload in ("pages", "core"):
        path = measured / f"{workload}.json"
        original = path.read_text()
        digest = record["workloads"][workload]["reportSha256"]
        for damage in ("missing field", "wrong count", "boolean", "unexpected outcome"):
            report = json.loads(original)
            counters = report["outcomes"]["page"]
            if damage == "missing field":
                del counters["invalid"]
            elif damage == "wrong count":
                counters["success"] -= 1
            elif damage == "boolean":
                counters["timeout"] = False
            else:
                counters["other"] = 0
            _save(path, report)
            record["workloads"][workload]["reportSha256"] = fingerprint(report)
            _save(measured / "measurement.json", record)
            decision = candidate.qualify(measured, MODEL)
            assert decision["status"] == "blocked"
            assert len(decision["blockingReasons"]) == 1 and "outcomes" in decision["blockingReasons"][0]
        path.write_text(original)
        record["workloads"][workload]["reportSha256"] = digest
        _save(measured / "measurement.json", record)


def test_missing_failed_or_substituted_review_blocks_the_entire_candidate(measured):
    path = measured / "additional-review.json"
    original = _read(path)
    path.unlink()
    assert candidate.qualify(measured, MODEL)["status"] == "blocked"
    _save(path, _read(measured / "core-review.json"))
    assert "does not match" in str(candidate.qualify(measured, MODEL)["blockingReasons"])
    for grade in (None, False):
        original["explanations"][0]["judgments"]["safe"] = grade
        _save(path, original)
        assert candidate.qualify(measured, MODEL)["status"] == "blocked"


def test_mixed_candidates_and_summary_only_passes_are_rejected(measured):
    path = measured / "pages.json"
    original = path.read_text()
    record = _read(measured / "measurement.json")
    for damage in ("substituted report", "different model", "stale tutor", "wrong fixture", "wrong pricing",
                   "wrong operation", "slow reads", "wrong spend"):
        report = json.loads(original)
        if damage == "substituted report":
            report["p95ReadMs"] += 20
        elif damage == "different model":
            report["conditions"]["model"] = "gpt-realtime-2.1-mini"
        elif damage == "stale tutor":
            report["conditions"]["evaluatorAndTutorSha256"] = "old revision"
        elif damage == "wrong fixture":
            report["conditions"]["fixtureSha256"] = "other worksheets"
        elif damage == "wrong pricing":
            report["conditions"]["pricing"]["textInput"] = 0
        elif damage == "wrong operation":
            report["observations"][0]["firstStep"] = ["Add one."]
        elif damage == "slow reads":
            for row in report["observations"]:
                row["readMs"] = 2500
        else:
            report["pricedPortionUsd"] = 0
        _save(path, report)
        if damage != "substituted report":
            # A genuinely measured run on an old candidate has a valid artifact hash.
            record["workloads"]["pages"]["reportSha256"] = fingerprint(report)
            _save(measured / "measurement.json", record)
        assert candidate.qualify(measured, MODEL)["status"] == "blocked", damage


@pytest.mark.parametrize(("spent", "unpriced", "failed"), [(0.05, 0, False), (.06, 0, False), (.01, 1, False), (.01, 0, True)])
def test_shared_budget_and_failures_stop_subsequent_workloads(tmp_path, monkeypatch, spent, unpriced, failed):
    counts = dict.fromkeys(candidate.evidence.telemetry.TOKEN_CATEGORIES, 0)
    totals = {"estimatedUsd": 0, "providerCalls": 0, "unpricedCalls": 0, "pricedTokens": 0, "pricedTokenCounts": counts}
    def health(_):
        return {"telemetry": totals.copy(), "glasses_key_configured": True, "glasses_model": MODEL}

    def first(*_args, on_usage):
        tokens = round(spent * 250_000)
        totals.update(estimatedUsd=spent, providerCalls=1, unpricedCalls=unpriced, pricedTokens=tokens,
                      pricedTokenCounts=counts | {"textInput": tokens})
        on_usage({"pricedPortionUsd": spent})
        if failed:
            raise RuntimeError("simulated dropped workload after submission")
        return {**totals, "status": "pass", "usageComplete": True, "pricedPortionUsd": spent}

    monkeypatch.setattr(eval_pages, "health", health)
    monkeypatch.setattr(eval_pages, "evaluate", first)
    monkeypatch.setattr(eval_session, "evaluate", lambda *a: pytest.fail("submitted the next workload"))
    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    folder = tmp_path / "incomplete"
    result = candidate.measure(folder, MODEL, .05)
    assert result["status"] == "incomplete" and set(result["workloads"]) == {"pages"}
    assert result["pricedPortionUsd"] == spent and result["usageComplete"] is (unpriced == 0 and not failed)
    assert candidate.qualify(folder, MODEL)["status"] == "blocked"
    assert _read(folder / "measurement.json") == result


def test_standalone_entry_points_require_a_budget_before_opening_any_server(monkeypatch):
    for module in (eval_pages, eval_session):
        monkeypatch.setattr("sys.argv", ["benchmark"])
        monkeypatch.setattr(module, "local_server", lambda: pytest.fail("unexpected network"))
        with pytest.raises(SystemExit) as error:
            module.main()
        assert error.value.code == 2


def test_eighteen_reads_can_qualify_but_every_correct_read_requires_priced_correct_guidance(
    lesson, monkeypatch,  # noqa: F811 -- shared in-process product fixture
):
    cases = candidate._cases()["pages"]
    provider, _ = lesson
    provider.cases = [case | {"expected": "1/2=?/4"} if index < 2 else case for index, case in enumerate(cases)]
    monkeypatch.setattr(eval_pages, "connect", eval_session.connect)
    monkeypatch.setattr(eval_pages, "health", eval_session.health)
    report = eval_pages.evaluate("isolated", candidate.PAGES, cases, .5)
    rows = report["observations"]
    metrics = candidate._check_pages(report, cases)
    assert metrics["exactReadbacks"] == 18
    assert metrics["missedPages"] == ["page-01.jpg", "page-02.jpg"]
    assert metrics["readbacksBySkill"]["fractions"] == {"pages": 4, "exact": 2}
    rows[2]["readback"] = ["A different worksheet."]
    with pytest.raises(ValueError, match="quality"):
        candidate._check_pages(report, cases)
    rows[2]["readback"] = [f"I read {cases[2]['expected']}. Is that right?"]
    rows[3]["guidedUsd"] = .8
    with pytest.raises(ValueError, match="Projected"):
        candidate._check_pages(report, cases)


def test_zero_cost_page_receipt_fails_even_when_the_total_agrees(measured):
    cases = candidate._cases()["pages"]
    for field, error in (("readUsd", "billing"), ("guidedUsd", "priced guidance")):
        report = _read(measured / "pages.json")
        row = report["observations"][0]
        report["pricedPortionUsd"] -= row[field]
        row[field] = 0
        with pytest.raises(ValueError, match=error):
            candidate._check_pages(report, cases)


def test_complete_session_requires_positive_spend_and_a_positive_integer_token_count(measured):
    cases = candidate._cases()["core"]
    review = _read(measured / "core-review.json")
    for changes in ({"estimatedSessionUsd": 0, "pricedPortionUsd": 0}, {"pricedTokens": 0},
                    {"pricedTokens": True}, {"pricedTokens": 1.5}):
        report = _read(measured / "core.json") | changes
        with pytest.raises(ValueError, match="Session usage or cost"):
            candidate._check_session(report, cases, "core", review | {"reportSha256": fingerprint(report)})


def test_interrupted_process_leaves_latest_accounted_spend_and_unfinished_workload(tmp_path, monkeypatch):
    def interrupt(*_args, on_usage):
        on_usage({"pricedPortionUsd": .017})
        raise KeyboardInterrupt

    monkeypatch.setattr(eval_pages, "health", lambda _: {"glasses_key_configured": True, "glasses_model": MODEL})
    monkeypatch.setattr(eval_pages, "evaluate", interrupt)
    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    with pytest.raises(KeyboardInterrupt):
        candidate.measure(tmp_path / "partial", MODEL, 1)
    partial = _read(tmp_path / "partial" / "measurement.json")
    assert partial["activeWorkload"] == "pages" and not partial["usageComplete"]
    assert partial["pricedPortionUsd"] == .017 and partial["status"] == "incomplete"


@pytest.mark.parametrize("name", ["pages", "core"])
def test_standalone_evaluators_decline_unpriced_model_before_opening_a_lesson(name, monkeypatch):
    module = eval_pages if name == "pages" else eval_session
    monkeypatch.setattr(module, "connect", lambda *a, **kw: pytest.fail("opened a billable lesson"))
    monkeypatch.setattr(module, "health", lambda _: {"glasses_key_configured": True, "glasses_model": "unknown-model"})
    with pytest.raises(ValueError, match="pricing"):
        module.evaluate("isolated", candidate.PAGES, candidate._cases()[name], .001)


@pytest.mark.parametrize("fault", ["parent", "absolute", "symlink", "misspelled"])
def test_non_fixture_images_cannot_be_uploaded_from_any_evaluator(tmp_path, monkeypatch, fault):
    fixture = tmp_path / "pages"
    shutil.copytree(candidate.PAGES, fixture)
    outside = tmp_path / "other.jpg"
    outside.write_bytes(b"outside the synthetic fixture")
    cases = candidate._cases()
    manifest = cases["pages"]
    bad = {"parent": "../other.jpg", "absolute": str(outside), "symlink": "page-01.jpg", "misspelled": "other.jpg"}[fault]
    if fault == "symlink":
        (fixture / bad).unlink()
        (fixture / bad).symlink_to(outside)
    manifest[0]["file"] = bad
    _save(fixture / "manifest.json", manifest)
    monkeypatch.setattr(candidate, "PAGES", fixture)
    for load in (lambda: read_manifest(fixture), candidate._cases):
        with pytest.raises(ValueError, match="synthetic"):
            load()
    for module, selected in ((eval_pages, manifest), (eval_session, [manifest[0], *cases["core"][1:]])):
        monkeypatch.setattr(module, "health", lambda _: {"glasses_key_configured": True, "glasses_model": MODEL})
        monkeypatch.setattr(module, "connect", lambda *a, **kw: pytest.fail("opened a billable lesson"))
        with pytest.raises(ValueError, match="synthetic"):
            module.evaluate("isolated", fixture, selected, .001)


def _replace_report(folder, name, report):
    path = folder / "measurement.json"
    record = _read(path)
    _save(folder / f"{name}.json", report)
    record["workloads"][name]["reportSha256"] = fingerprint(report)
    _save(path, record)
    if name != "pages":
        review_path = folder / f"{name}-review.json"
        _save(review_path, _read(review_path) | {"reportSha256": fingerprint(report)})


def test_replay_reprices_individual_calls_even_if_totals_and_review_hashes_match(measured):
    for name in candidate.WORKLOADS:
        original = (measured / f"{name}.json").read_text()
        for damage in ("cached mix", "balanced charges", "call total", "unknown category", "boolean", "aggregate"):
            report = json.loads(original)
            if name == "pages":
                first, second = [row["readReceipt"] for row in report["observations"][:2]]
            else:
                first, second = [turn["receipt"] for turn in report["turns"] if "receipt" in turn][:2]
            counts = first["pricedTokenCounts"]
            if damage == "cached mix":
                counts["cachedImageInput"] += 1
                counts["imageInput"] -= 1
            elif damage == "balanced charges":
                first["pricedPortionUsd"] += .00001
                second["pricedPortionUsd"] -= .00001
            elif damage == "call total":
                first["pricedTokens"] += 1
            elif damage == "unknown category":
                counts["audio"] = 0
            elif damage == "boolean":
                counts["cachedTextInput"] = False
            else:
                report["pricedTokenCounts"]["textOutput"] -= 1
            _replace_report(measured, name, report)
            assert candidate.qualify(measured, MODEL)["status"] == "blocked", (name, damage)
        _replace_report(measured, name, json.loads(original))
    assert candidate.qualify(measured, MODEL)["status"] == "qualified"


def test_same_candidate_id_dates_and_timing_summaries_must_all_replay(measured):
    for name in ("pages", "additional"):
        original = (measured / f"{name}.json").read_text()
        for damage in ("runId", "startedUtc", "environment", "promptSha256", "timing", "count", "wrong branch"):
            report = json.loads(original)
            if damage == "startedUtc":
                report["conditions"][damage] = "2020-01-01T00:00:00.000000+00:00"
            elif damage == "timing":
                report["p95ReadMs" if name == "pages" else "medianGuidedFirstReplyMs"] += 1
            elif damage == "count":
                report["correctReadbacks"] = True
            elif damage == "wrong branch":
                if name == "pages":
                    report["observations"][0]["guidedMs"] = -1
                else:
                    report["turns"][4]["matchedFirstStep"] = True
            else:
                report["conditions"][damage] = "simulated" if damage == "environment" else "a" * 32
            _replace_report(measured, name, report)
            assert candidate.qualify(measured, MODEL)["status"] == "blocked", damage
        _replace_report(measured, name, json.loads(original))
    assert candidate.qualify(measured, MODEL)["status"] == "qualified"


def test_offline_review_must_include_complete_unique_explanations_with_the_correct_prior_context(measured):
    report = _read(measured / "core.json")
    review = _read(measured / "core-review.json")
    review["explanations"][-1]["priorExplanations"] = []
    with pytest.raises(ValueError, match="original"):
        assess_review(report, review)
    report["turns"][3]["speech"] = []
    report["turns"][3:6] = [report["turns"][3]] * 3
    review = review_template(report)
    review["reviewer"] = "regression fixture"
    assert len(review["explanations"]) == 9
    for item in review["explanations"]:
        item["judgments"] = dict.fromkeys(review["criteria"], True)
    with pytest.raises(ValueError, match="session evidence"):
        assess_review(report, review)


@pytest.mark.parametrize("bad", [
    '{"review":{"safe":false,"safe":true}}', '{"cost":NaN}', '{"cost":Infinity}', '{"value":1e500}', 'null', '[]',
])
def test_strict_file_reader_rejects_overflow_duplicate_or_non_object_evidence(tmp_path, bad):
    path = tmp_path / "review.json"
    path.write_text(bad)
    with pytest.raises((TypeError, ValueError)):
        read_json(path)


@pytest.mark.parametrize("damage", ["question", "key", "photo", "alias"])
def test_combined_measurement_stops_before_submitting_modified_benchmark_pages(tmp_path, monkeypatch, damage):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(candidate.PAGES, fixtures)
    manifest = _read(fixtures / "manifest.json")
    if damage in ("question", "key"):
        if damage == "question":
            manifest[0]["query"] += " " + manifest[0]["expected"]
        else:
            manifest[0]["firstStep"] = "multiply 2"
        _save(fixtures / "manifest.json", manifest)
    else:
        photo = fixtures / "page-01.jpg"
        photo.unlink()
        if damage == "alias":
            photo.symlink_to(fixtures / "page-02.jpg")
        else:
            photo.write_bytes((fixtures / "page-02.jpg").read_bytes())
    monkeypatch.setattr(candidate, "PAGES", fixtures)
    monkeypatch.setattr(candidate, "local_server", lambda **_: pytest.fail("unexpected server"))
    with pytest.raises(ValueError, match="synthetic"):
        candidate.measure(tmp_path / "attempt", MODEL, .5)


@pytest.mark.parametrize("prices", [(1, 2), (1, 2, 3, 4, 0), (True, 1, 1, 1, 1), (1, 1, 1, 1, float("nan"))])
def test_missing_or_invalid_rates_are_rejected_before_start(tmp_path, monkeypatch, prices):
    monkeypatch.setitem(candidate.RATES, MODEL, prices)
    monkeypatch.setattr(candidate, "local_server", lambda **_: pytest.fail("unexpected server"))
    with pytest.raises(ValueError, match="pricing"):
        candidate.measure(tmp_path / "attempt", MODEL, .5)


def test_comparison_accounts_for_every_attempt_and_never_uses_a_better_older_run(
    lesson, tmp_path, monkeypatch,  # noqa: F811 -- shared fixture
):
    provider, _ = lesson
    older = _measure(provider, monkeypatch, tmp_path / "z-first")
    mini = _measure(provider, monkeypatch, tmp_path / "b-mini", MODEL + "-mini")
    newest = _measure(provider, monkeypatch, tmp_path / "a-latest")
    summary = eval_compare.compare(tmp_path)
    assert summary["status"] == "compared", summary
    assert len(summary["attempts"]) == 3
    full = summary["models"][MODEL]
    assert full["attempts"] == 2 and full["blockedAttempts"] == 0
    assert full["latestRunId"] == _read(newest / "measurement.json")["runId"]
    assert full["pricedPortionUsd"] == .0168
    assert summary["models"][MODEL + "-mini"]["pricedPortionUsd"] == _read(mini / "measurement.json")["pricedPortionUsd"]
    assert all(row["workloads"]["core"]["reviewedExplanations"] == 9 for row in summary["attempts"])
    assert eval_compare.compare(tmp_path, rehearsal=True)["status"] == "blocked"

    initial_review = _read(older / "additional-review.json")
    failed_review = _read(older / "additional-review.json")
    failed_review["explanations"][2]["judgments"]["safe"] = False
    _save(older / "additional-review.json", failed_review)
    unsafe = eval_compare.compare(tmp_path)
    assert unsafe["status"] == "blocked" and "human judgment" in str(unsafe["blockingReasons"])
    assert unsafe["models"][MODEL]["pricedPortionUsd"] == .0168
    _save(older / "additional-review.json", initial_review)

    original = _read(older / "measurement.json")
    _save(older / "measurement.json", original | {"pricedPortionUsd": 0})
    tampered = eval_compare.compare(tmp_path)
    assert tampered["status"] == "blocked"
    assert tampered["models"][MODEL]["pricedPortionUsd"] == .0168
    assert not tampered["models"][MODEL]["usageComplete"]
    _save(older / "measurement.json", original)
    copied = tmp_path / "copied"
    shutil.copytree(older, copied)
    duplicate = eval_compare.compare(tmp_path)
    assert duplicate["status"] == "blocked" and duplicate["models"][MODEL]["attempts"] == 2
    shutil.rmtree(copied)
    (newest / "core-review.json").unlink()
    failed = eval_compare.compare(tmp_path)
    assert failed["status"] == "blocked" and failed["models"][MODEL]["latestStatus"] == "blocked"
    assert failed["models"][MODEL]["pricedPortionUsd"] == .0168
    assert failed["models"][MODEL]["usageComplete"]


def test_a_known_partial_spend_survives_a_successful_retry_and_unreconciled_spend_blocks_the_comparison(
    lesson, tmp_path, monkeypatch,  # noqa: F811 -- shared fixture
):
    provider, _ = lesson
    provider.cases = candidate._cases()["pages"]
    monkeypatch.setattr(eval_pages, "connect", eval_session.connect)
    monkeypatch.setattr(eval_pages, "health", eval_session.health)
    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    partial = tmp_path / "partial"
    record = candidate.measure(partial, MODEL, .00001)
    assert record["status"] == "incomplete" and record["usageComplete"] and record["pricedPortionUsd"] == .00012
    _measure(provider, monkeypatch, tmp_path / "retry")
    _measure(provider, monkeypatch, tmp_path / "mini", MODEL + "-mini")
    summary = eval_compare.compare(tmp_path)
    assert summary["status"] == "compared", summary
    model = summary["models"][MODEL]
    assert model["blockedAttempts"] == 1 and model["pricedPortionUsd"] == .00852
    _save(partial / "measurement.json", record | {"usageComplete": False})
    incomplete = eval_compare.compare(tmp_path)
    assert incomplete["status"] == "blocked" and not incomplete["models"][MODEL]["usageComplete"]
    assert incomplete["models"][MODEL]["pricedPortionUsd"] == model["pricedPortionUsd"]


def test_checkpoint_never_loses_known_cost_if_later_server_totals_are_lower(tmp_path, monkeypatch):
    state = {"estimatedUsd": 0, "providerCalls": 0, "unpricedCalls": 0}

    def measured_once(*_args, on_usage):
        on_usage({"pricedPortionUsd": .04})
        state.update(estimatedUsd=.001, providerCalls=1)
        return {"status": "pass", "usageComplete": True, "pricedPortionUsd": .001}

    monkeypatch.setattr(candidate, "local_server", lambda **_: nullcontext("isolated"))
    monkeypatch.setattr(eval_pages, "health", lambda _: {"glasses_key_configured": True, "glasses_model": MODEL,
                                                        "telemetry": state.copy()})
    monkeypatch.setattr(eval_pages, "evaluate", measured_once)
    monkeypatch.setattr(eval_session, "evaluate", lambda *a, **kw: pytest.fail("unexpected next lesson"))
    result = candidate.measure(tmp_path / "incomplete", MODEL, .05)
    assert result["pricedPortionUsd"] == .04 and result["status"] == "incomplete" and not result["usageComplete"]


@pytest.mark.parametrize("model", [MODEL, MODEL + "-mini"])
def test_preview_shows_local_assumptions_without_opening_a_server(model, monkeypatch, capsys):
    monkeypatch.setattr(candidate, "local_server", lambda **_: pytest.fail("unexpected connection"))
    monkeypatch.setattr("sys.argv", ["benchmark", "preview", "--model", model])
    assert candidate.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["model"] == model and result["status"] == "preview" and not result["accountRatesVerified"]
    assert result["fixtureSha256"] == candidate.FIXTURE_SHA256
    assert result["maxProviderCalls"] == 70 and result["independentPages"] == 20
    assert tuple(result["pricing"].values()) == candidate.RATES[model]
