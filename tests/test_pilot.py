"""A synthetic decision is a checker fixture. No real observer, lead, APK or lesson is involved."""

import hashlib
import json
from datetime import date

import pytest

from scripts import pilot, pilot_worksheet, rehearsal_workspace
from scripts import pilot_observations as visits
from scripts.eval_evidence import fingerprint
from tests.test_pilot_observations import completed  # noqa: F401 -- share the dated synthetic visit fixture

TODAY = date(2025, 4, 5)
PRIVATE = "private-fixture-do-not-print"
RECORD = hashlib.sha256(PRIVATE.encode()).hexdigest()


@pytest.fixture
def candidate():
    return {"format": 1, "app": "distribution", "package": "ai.edulens.student", "mode": "phone",
            "model": "gpt-realtime-2.1", "accessibility": "standard", "rehearsalId": "1" * 32,
            "preparedAtUtc": "2025-04-01T08:59:59+00:00", "apkSha256": "a" * 64,
            "versionCode": 7, "version": "1.4.0", "sourceRevision": "c" * 40}


@pytest.fixture
def form(candidate, completed):  # noqa: F811
    blank = pilot.blank(candidate)
    return blank | {"preparation": dict.fromkeys(blank["preparation"], True),
                    "audioRoute": "speaker", "connection": "usb", "visits": completed}


@pytest.fixture
def checks():
    return {k: {"status": "verified", "sha256": fingerprint(k)} for k in pilot.evidence.REQUIRED}


def review_for(candidate, form, checks):
    basis = pilot.assess(candidate, form, checks, {}, TODAY)["basisSha256"]
    return pilot.decision_template(basis) | {
        "decision": pilot.LIMITED, "decidedOn": "2025-04-04", "nextReview": "9999-12-31",
        "reviewedBy": dict.fromkeys(pilot.LEADS, True), "confirmed": dict.fromkeys(pilot.CONFIRMATIONS, True),
        "signedRecordSha256": RECORD,
    }


def test_only_the_current_lead_review_with_its_original_record_can_record_a_limited_decision(candidate, form, checks):
    review = review_for(candidate, form, checks)
    assert pilot.assess(candidate, form, checks, {}, TODAY, RECORD)["decision"] == pilot.HOLD
    assert pilot.assess(candidate, form, checks, review, TODAY)["decision"] == pilot.HOLD
    result = pilot.assess(candidate, form, checks, review, TODAY, RECORD)
    assert result["decision"] == pilot.LIMITED and result["issues"] == []
    assert result["reviewSha256"] == fingerprint(review) and RECORD not in json.dumps(result)
    assert result["observations"]["totals"]["completedUnaided"] == 5
    assert result["visits"] == [{"visit": r["visit"], "counts": r["counts"]} for r in form["visits"]]
    assert not any(k in json.dumps(result) for k in ("reviewedBy", "confirmed", "observedAt", PRIVATE))


@pytest.mark.parametrize("update", [
    {"format": True}, {"format": 1.0}, {"decision": pilot.HOLD}, {"decision": "approved"},
    {"basisSha256": "9" * 64}, {"signedRecordSha256": "9" * 64}, {"decidedOn": "2025-04-03"},
    {"decidedOn": "2025-04-06"}, {"decidedOn": "2025-02-29"}, {"decidedOn": None},
    {"nextReview": "2025-04-05"}, {"nextReview": "20250406"}, {"nextReview": "2025-04-06Z"},
    {"reviewedBy": dict.fromkeys(pilot.LEADS, 1)}, {"reviewedBy": {}}, {"confirmed": True}, {"name": PRIVATE}
])
def test_invalid_or_expired_decision_is_never_copied_or_promoted(candidate, form, checks, update):
    review = review_for(candidate, form, checks) | update
    result = pilot.assess(candidate, form, checks, review, TODAY, RECORD)
    assert result["decision"] == pilot.HOLD and PRIVATE not in json.dumps(result)


@pytest.mark.parametrize("key", pilot.LEADS + pilot.CONFIRMATIONS)
def test_each_reviewer_and_each_explicit_control_is_required(candidate, form, checks, key):
    review = review_for(candidate, form, checks)
    review["reviewedBy" if key in pilot.LEADS else "confirmed"][key] = False
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.HOLD


@pytest.mark.parametrize("kind", pilot.evidence.REQUIRED)
def test_all_evidence_is_required_and_bound_to_the_leads_decision(candidate, form, checks, kind):
    review = review_for(candidate, form, checks)
    for replacement in ({"status": "missing"}, {"status": "blocked"},
                        {"status": "verified", "sha256": 10**63}, {"status": "verified", "sha256": "b" * 64}):
        changed = checks | {kind: replacement}
        result = pilot.assess(candidate, form, changed, review, TODAY, RECORD)
        assert result["decision"] == pilot.HOLD and result["basisSha256"] != review["basisSha256"]
        if replacement.get("sha256") == "b" * 64:
            continue
        new_review = review_for(candidate, form, changed)
        assert pilot.assess(candidate, form, changed, new_review, TODAY, RECORD)["decision"] == pilot.HOLD


@pytest.mark.parametrize("update", [
    {"app": "companion"}, {"app": "phone-only"}, {"model": "local-practice"},
    {"mode": "glasses"}, {"preparedAtUtc": "2025-04-01T09:00:01+00:00"},
])
def test_local_build_local_tutor_audio_mismatch_or_predated_visit_stays_on_hold(candidate, form, checks, update):
    candidate.update(update)
    form["candidateSha256"] = fingerprint(candidate)
    if candidate["model"] == "local-practice":
        form["preparation"].pop("budgetApproved")
    review = review_for(candidate, form, checks)
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.HOLD


@pytest.mark.parametrize("key", [*pilot.PREPARATION, "budgetApproved"])
def test_missing_setup_is_not_authorization(candidate, form, checks, key):
    form["preparation"][key] = False
    review = review_for(candidate, form, checks)
    result = pilot.assess(candidate, form, checks, review, TODAY, RECORD)
    assert result["decision"] == pilot.HOLD
    assert any(pilot.preparation(candidate)[key] in issue for issue in result["issues"])


def test_corrected_count_or_audio_route_invalidates_prior_review(candidate, form, checks):
    review = review_for(candidate, form, checks)
    form["visits"][2]["counts"]["corrections"] = 1
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.HOLD
    form["audioRoute"] = "silent"
    review = review_for(candidate, form, checks)
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.HOLD
    form["visits"][0]["checks"]["speechCompleted"] = False
    review = review_for(candidate, form, checks)
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.LIMITED
    form["connection"] = "local-network"
    assert pilot.assess(candidate, form, checks, review, TODAY, RECORD)["decision"] == pilot.HOLD


@pytest.fixture
def command(candidate, tmp_path, monkeypatch):
    packet = tmp_path / "packet"
    base = {k: v for k, v in candidate.items() if k not in ("rehearsalId", "preparedAtUtc")}

    def identify(jobs, apk, **selectors):
        assert all(base[k] == v for k, v in selectors.items())
        return base.copy()

    monkeypatch.setattr(pilot.evidence, "identify", identify)
    common = [str(packet), "--jobs", "jobs", "--apk", "file"]
    prepare = ["prepare", *common, "--app", base["app"], "--model", base["model"], "--mode", base["mode"],
               "--accessibility", base["accessibility"]]
    return packet, prepare, ["check", *common]


def test_prepare_emits_one_private_offline_worksheet_with_the_same_fields_as_the_checker(command, capsys):
    packet, prepare, check = command
    assert pilot.main(prepare) == 0
    assert packet.stat().st_mode & 0o077 == 0
    candidate = json.loads((packet / "candidate.json").read_bytes())
    form = json.loads((packet / "observations.json").read_bytes())
    assert form == pilot.blank(candidate)
    html = (packet / "observer.html").read_text()
    data, _ = json.JSONDecoder().raw_decode(html.split("const packet = ", 1)[1])
    assert data["candidate"] == candidate and data["form"] == form
    assert list(data["preparation"]) == list(form["preparation"])
    assert list(data["visits"]) == list(visits.CHECKS)
    assert set(data["questions"]) == {key for keys in visits.CHECKS.values() for key in keys}
    assert list(data["counts"]) == list(visits.COUNTS)
    assert data["critical"] == visits.CRITICAL_CHECKS and data["stops"] == visits.STOP_CATEGORIES
    assert "connect-src 'none'" in html and "<script src=" not in html and "/* PACKET */" not in html
    assert "budgetApproved" in data["preparation"]
    lead = packet / "review.json"
    assert pilot.main(check + ["--review-template", str(lead)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == pilot.HOLD and result["observations"]["totals"] == dict.fromkeys(visits.COUNTS)
    assert all(v["status"] == "missing" for v in result["evidence"].values())
    assert json.loads(lead.read_bytes()) == pilot.decision_template(result["basisSha256"])
    assert pilot.main(prepare) == 1 and json.loads((packet / "candidate.json").read_bytes()) == candidate


def test_worksheet_explains_local_limits_and_does_not_interpolate_html(candidate):
    candidate.update(model="local-practice", package="</script><script>unexpected()</script>")
    html = pilot_worksheet.render(candidate, pilot.blank(candidate), pilot.preparation(candidate),
                                   pilot.ROUTES, pilot.CONNECTIONS)
    assert "budgetApproved" not in html and candidate["package"] not in html
    assert "use the example" in html and "Leave page readback" in html


def save(path, payload):
    path.write_text(json.dumps(payload))


@pytest.fixture
def filled(command, candidate, form, checks, monkeypatch):
    packet, _, check = command
    packet.mkdir()
    save(packet / "candidate.json", candidate)
    save(packet / "observations.json", pilot.blank(candidate))
    (packet / "observer.html").write_bytes(pilot_worksheet.render(
        candidate, pilot.blank(candidate), pilot.preparation(candidate), pilot.ROUTES, pilot.CONNECTIONS,
    ).encode("utf-8"))
    save(packet / "saved.json", form)
    save(packet / "lead.json", review_for(candidate, form, checks))
    (packet / "signed").write_text(PRIVATE)
    monkeypatch.setattr(pilot.evidence, "collect", lambda *_: checks)
    return packet, [*check, "--observations", str(packet / "saved.json"), "--decision", str(packet / "lead.json"),
                    "--signed-record", str(packet / "signed")]


def test_originals_are_replayed_and_existing_outputs_are_preserved(filled, capsys):
    packet, check = filled
    path = packet / "report.json"
    assert pilot.main([*check, "--report", str(path)]) == 0
    result = path.read_bytes()
    assert json.loads(result)["decision"] == pilot.LIMITED
    assert pilot.main([*check, "--report", str(path)]) == 1 and path.read_bytes() == result
    assert pilot.main(check[:-2]) == 1
    assert PRIVATE not in str(capsys.readouterr()) and PRIVATE.encode() not in result


def insert_earlier(check, *paths):
    index = check.index("--observations")
    return [*check[:index], *(arg for path in paths for arg in ("--observations", str(path))), *check[index:]]


def test_review_covers_all_drafts_but_totals_use_only_the_latest(filled, form, capsys):
    packet, check = filled
    previous = packet / "previous.json"
    form["visits"][0]["counts"]["corrections"] = 7
    save(previous, form)
    with_history = insert_earlier(check, previous, previous)
    assert pilot.main(with_history) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["observations"]["totals"]["completedUnaided"] == 5
    assert result["observations"]["totals"]["corrections"] == 0
    lead = json.loads((packet / "lead.json").read_bytes())
    assert lead["basisSha256"] != result["basisSha256"]
    save(packet / "lead.json", lead | {"basisSha256": result["basisSha256"]})
    assert pilot.main(with_history) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == pilot.LIMITED
    assert pilot.main(check) == 1
    assert json.loads(capsys.readouterr().out)["decision"] == pilot.HOLD
    assert pilot.main(check + ["--observations", str(previous)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["observations"]["totals"]["corrections"] == 7


@pytest.mark.parametrize("position", ["packet", "earlier"])
def test_changed_prior_observation_invalidates_review_and_a_stop_never_issues_a_template(
    filled, form, capsys, position,
):
    packet, check = filled
    path = packet / ("observations.json" if position == "packet" else "earlier.json")
    if position == "earlier":
        check = insert_earlier(check, path)
    save(path, form)
    assert pilot.main(check) == 1
    prior = json.loads(capsys.readouterr().out)
    lead = json.loads((packet / "lead.json").read_bytes())
    save(packet / "lead.json", lead | {"basisSha256": prior["basisSha256"]})
    assert pilot.main(check) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == pilot.LIMITED
    form["visits"][1]["counts"]["corrections"] = 1
    save(path, form)
    assert pilot.main(check) == 1
    updated = json.loads(capsys.readouterr().out)
    assert updated["basisSha256"] != prior["basisSha256"]
    assert updated["observations"] == prior["observations"]
    form["visits"][1]["counts"]["stops"] = 1
    save(path, form)
    template = packet / "new-review.json"
    assert pilot.main([*check, "--review-template", str(template)]) == 2
    assert json.loads(capsys.readouterr().out)["decision"] == pilot.STOP
    assert not template.exists()


@pytest.mark.parametrize("damage", ["missing", "foreign", "counts", "route", "predates"])
@pytest.mark.parametrize("location", ["original", "previous"])
def test_every_historical_observation_is_checked_independently(filled, form, capsys, damage, location):
    packet, check = filled
    path = packet / ("observations.json" if location == "original" else "previous.json")
    if location == "previous":
        check = insert_earlier(check, path)
    if damage == "missing":
        path.unlink(missing_ok=True)
    else:
        if damage == "foreign":
            form["rehearsalId"] = PRIVATE
        elif damage == "counts":
            form["visits"][2]["counts"]["corrections"] = PRIVATE
        elif damage == "route":
            form["audioRoute"] = "headphones"
        else:
            form["visits"][0]["observedAt"] = "2025-03-31T12:00:00Z"
        save(path, form)
    assert pilot.main(check) == 1
    output = capsys.readouterr().out
    assert PRIVATE not in output and str(path) not in output
    result = json.loads(output)
    assert "basisSha256" not in result
    assert result["decision"] == pilot.HOLD and result["observations"]["totals"]["attempts"] == 5


def test_damaged_original_and_intermediate_stops_survive_unreadable_copy_and_a_clean_final(filled, form, capsys):
    packet, check = filled
    previous, damaged = packet / "previous.json", packet / "damaged.json"
    original = {"visits": [{"visit": PRIVATE, "counts": {"stops": 2}, "note": PRIVATE}]}
    save(packet / "observations.json", original)
    form["visits"][1]["checks"]["captureStopped"] = False
    save(previous, form)
    damaged.write_text(PRIVATE)
    assert pilot.main(insert_earlier(check, damaged, previous)) == 2
    output = capsys.readouterr().out
    assert PRIVATE not in output and str(packet) not in output
    result = json.loads(output)
    assert result["decision"] == pilot.STOP and result["observations"]["totals"]["stops"] == 0
    assert result["stopObservations"] == [
        {"input": 0, "visit": None, "stops": 2, "issues": ["A stop was recorded."]},
        {"input": 2, "visit": "stopAndRecover", "stops": 0, "issues": [visits.STOP_CATEGORIES["unintendedCapture"]]},
    ]


@pytest.mark.parametrize("damage", ["missing", "changed", "symlink", "foreign"])
def test_original_offline_worksheet_is_bound_to_the_packet_before_deciding(filled, candidate, capsys, damage):
    packet, check = filled
    html = packet / "observer.html"
    original = html.read_bytes()
    html.unlink()
    if damage == "changed":
        html.write_bytes(original.replace(b"Adult rehearsal", b"Fake rehearsal", 1).ljust(len(original), b" "))
    elif damage == "symlink":
        copy = packet / "copy.html"
        copy.write_bytes(original)
        html.symlink_to(copy)
    elif damage == "foreign":
        html.write_bytes(pilot._worksheet_html(candidate | {"rehearsalId": "2" * 32}))
    assert pilot.main(check) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == pilot.HOLD and "basisSha256" not in result
    assert any("offline worksheet" in issue for issue in result["issues"])


@pytest.mark.parametrize("state", ["clear", "foreign", "stopped"])
def test_workspace_only_brings_forward_the_exact_candidates_stop(filled, candidate, monkeypatch, capsys, state):
    packet, check = filled
    workspace = packet.parent / "private"

    def stopped(directory, checked):
        assert checked == candidate and directory == workspace
        if state == "foreign":
            raise rehearsal_workspace.WorkspaceError(PRIVATE)
        return state == "stopped"

    monkeypatch.setattr(rehearsal_workspace, "stopped", stopped)
    if state == "stopped":
        def unavailable(*_):
            raise ValueError(PRIVATE)

        monkeypatch.setattr(pilot.evidence, "verify_packet", unavailable)
        (packet / "saved.json").write_text(PRIVATE)
    assert pilot.main([*check, "--workspace", str(workspace)]) == {"clear": 0, "foreign": 1, "stopped": 2}[state]
    output = capsys.readouterr().out
    assert PRIVATE not in output and str(workspace) not in output
    assert json.loads(output)["decision"] == {"clear": pilot.LIMITED, "foreign": pilot.HOLD, "stopped": pilot.STOP}[state]


@pytest.mark.parametrize("source", ["workspace", "original", "earlier", "lead"])
def test_stop_during_checks_overrides_an_otherwise_held_decision(filled, form, monkeypatch, capsys, checks, source):
    packet, check = filled
    previous = packet / "previous.json"
    save(previous, form)
    save(packet / "lead.json", {"decision": pilot.HOLD})
    states = []
    monkeypatch.setattr(rehearsal_workspace, "stopped", lambda *_: bool(states) and source == "workspace")

    def collect(*_):
        states.append(True)
        if source == "lead":
            save(packet / "lead.json", {"decision": pilot.STOP})
        elif source in ("original", "earlier"):
            form["visits"][0]["counts"]["stops"] = 1
            save(packet / "observations.json" if source == "original" else previous, form)
        return checks

    monkeypatch.setattr(pilot.evidence, "collect", collect)
    assert pilot.main([*insert_earlier(check, previous), "--workspace", str(packet.parent / "private")]) == 2
    assert states == [True] and json.loads(capsys.readouterr().out)["decision"] == pilot.STOP


@pytest.mark.parametrize("change", ["stop", "removed", "different-connection"])
def test_files_changed_during_the_second_verification_cannot_authorize_a_decision(
    filled, form, monkeypatch, capsys, checks, change,
):
    packet, check = filled
    calls = []

    def collect(*_):
        calls.append(1)
        if len(calls) == 2:
            if change == "stop":
                form["visits"][2]["counts"]["stops"] = 1
                save(packet / "observations.json", form)
            elif change == "removed":
                (packet / "saved.json").unlink()
            else:
                save(packet / "observations.json", form | {"connection": "local-network"})
        return checks

    monkeypatch.setattr(pilot.evidence, "collect", collect)
    assert pilot.main(check) == (2 if change == "stop" else 1)
    assert len(calls) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["decision"] == (pilot.STOP if change == "stop" else pilot.HOLD)


@pytest.mark.parametrize("damage", ["empty", "symlink", "changed", "absent"])
def test_signed_record_must_be_supplied_and_match_the_recorded_digest(filled, capsys, damage):
    packet, check = filled
    record = packet / "signed"
    record.unlink()
    if damage == "symlink":
        (packet / "copy").write_text(PRIVATE)
        record.symlink_to(packet / "copy")
    elif damage != "absent":
        record.write_text("" if damage == "empty" else "changed")
    assert pilot.main(check) == 1
    assert json.loads(capsys.readouterr().out)["decision"] == pilot.HOLD


@pytest.mark.parametrize("damage", [
    "foreign-form", "removed-key", "repeated-key", "oversized", "nan", "private-note",
    "future-packet", "invalid-packet", "boolean-format", "reordered-visits", "early-return",
])
def test_invalid_inputs_hold_without_printing_originals(filled, form, candidate, capsys, damage):
    packet, check = filled
    draft = packet / "saved.json"
    if damage == "foreign-form":
        save(draft, form | {"rehearsalId": "2" * 32})
    elif damage == "removed-key":
        form["preparation"].pop("twoAdults")
        save(draft, form)
    elif damage == "repeated-key":
        draft.write_text('{"format": 1, "format": 1, "note": "' + PRIVATE + '"}')
    elif damage == "oversized":
        draft.write_text(" " * 65537 + draft.read_text())
    elif damage == "nan":
        draft.write_text('{"visits": NaN}')
    elif damage == "private-note":
        save(draft, form | {"note": PRIVATE})
    elif damage in ("future-packet", "invalid-packet"):
        when = "9999-01-01T00:00:00+00:00" if damage == "future-packet" else PRIVATE
        save(packet / "candidate.json", candidate | {"preparedAtUtc": when})
    elif damage == "boolean-format":
        save(draft, form | {"format": True})
    elif damage == "reordered-visits":
        save(draft, form | {"visits": form["visits"][::-1]})
    else:
        form["visits"][-1]["observedAt"] = "2025-04-04T08:59:59Z"
        save(draft, form)
    assert pilot.main(check) == 1
    output = capsys.readouterr()
    assert PRIVATE not in str(output) and str(packet) not in str(output)
    assert json.loads(output.out)["decision"] == pilot.HOLD
    if damage == "early-return":
        assert "72 hours" in output.out


@pytest.mark.parametrize("damage", ["candidate", "decision", "observations", "report", "template", "none"])
def test_stop_survives_a_second_failure_and_never_echoes_a_note(filled, form, capsys, damage):
    packet, check = filled
    if damage == "observations":
        save(packet / "lead.json", {"decision": pilot.STOP, "note": PRIVATE})
        (packet / "saved.json").unlink()
    else:
        form["visits"][1]["checks"]["captureStopped"] = False
        form["visits"][1]["notes"] = PRIVATE
        save(packet / "saved.json", form)
        if damage in ("candidate", "decision"):
            (packet / ("candidate.json" if damage == "candidate" else "lead.json")).write_text(PRIVATE)
        elif damage in ("report", "template"):
            check += ["--report" if damage == "report" else "--review-template", str(packet / "signed")]
    assert pilot.main(check) == 2
    output = capsys.readouterr()
    assert PRIVATE not in str(output) and str(packet) not in str(output)
    assert json.loads(output.out)["decision"] == pilot.STOP
    assert (packet / "signed").read_text() == PRIVATE


@pytest.mark.parametrize("change", ["incident", "signed", "review"])
def test_recheck_before_recording_a_limited_decision(filled, form, checks, monkeypatch, capsys, change):
    packet, check = filled
    calls = []

    def collect(*_):
        calls.append(1)
        if len(calls) == 1:
            if change == "incident":
                form["visits"][0]["counts"]["stops"] = 1
                save(packet / "saved.json", form)
            elif change == "signed":
                save(packet / "lead.json", review_for(json.loads((packet / "candidate.json").read_bytes()), form, checks)
                     | {"signedRecordSha256": hashlib.sha256(b"changed").hexdigest()})
                (packet / "signed").write_bytes(b"changed")
            else:
                save(packet / "lead.json", {"decision": pilot.HOLD})
        return checks

    monkeypatch.setattr(pilot.evidence, "collect", collect)
    stopped = change == "incident"
    assert pilot.main(check) == (2 if stopped else 1)
    assert json.loads(capsys.readouterr().out)["decision"] == (pilot.STOP if stopped else pilot.HOLD)


def test_invalid_option_is_redacted(command, capsys):
    with pytest.raises(SystemExit) as error:
        pilot.main([*command[1], "--mode", PRIVATE])
    assert error.value.code == 2 and PRIVATE not in str(capsys.readouterr())
