"""All reviewers, measurements, captures, APKs and signatures in this suite are test fixtures."""

import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

import pytest

from scripts import pilot_evidence as pilot
from scripts import (
    review_curriculum,
    review_methods,
    review_safety,
    verification_report,
)
from scripts.android_package import PACKAGE, PHONE_PACKAGE, declared_version
from scripts.device_protocol import load_protocol
from scripts.eval_evidence import fingerprint
from tests.test_device_comparison import batches as device_batches  # noqa: F401 -- shared raw capture fixture
from tests.test_eval_candidate import MODEL, _measure
from tests.test_eval_session import lesson  # noqa: F401 -- in-process provider and transport
from tests.test_review_curriculum import completed as curriculum_form  # noqa: F401
from tests.test_review_methods import completed as method_form  # noqa: F401
from tests.test_review_safety import completed as safety_form  # noqa: F401
from tests.test_verify_matrix import IDENTITY
from tests.test_verify_matrix import jobs as matrix_jobs  # noqa: F401
from tests.test_verify_upgrade import CERT
from tests.test_verify_upgrade import evidence as upgrade_files  # noqa: F401

SELECT = {"app": "distribution", "mode": "phone", "accessibility": "standard", "model": MODEL}
PRIVATE = "private-fixture-team"


def save(path, value):
    path.write_text(json.dumps(value))


def read(path):
    return json.loads(path.read_bytes())


@pytest.fixture
def candidate():
    return SELECT | {"apkSha256": "7" * 64, "signerSha256": CERT, "recordSchema": 2, "syncFormat": 4,
                     "package": PACKAGE, "versionCode": 7, "version": "1.4.0",
                     "sourceRevision": "7" * 40, "serverRevision": "7" * 40,
                     "inputs": {"package-lock.json": "1" * 64, "constraints.txt": "2" * 64, "build.gradle": "3" * 64}}


@pytest.fixture
def builds(matrix_jobs):  # noqa: F811
    files = {}
    for app, role in (("companion", "companion"), ("phone-only", "phone")):
        apk = matrix_jobs.parent / f"{app}.apk"
        apk.write_bytes(b"Synthetic unsigned file for local hash comparison." + role.encode())
        job = matrix_jobs / f"android-{role}-2/android.json"
        save(job, read(job) | {"apkSha256": hashlib.sha256(apk.read_bytes()).hexdigest()})
        files[app] = apk
    return matrix_jobs, files


@pytest.mark.parametrize(("app", "package"), [("companion", PACKAGE), ("phone-only", PHONE_PACKAGE)])
def test_local_identity_requires_six_exact_jobs_and_the_exercised_app_bytes(builds, app, package, monkeypatch):
    jobs, apks = builds
    monkeypatch.setattr(pilot.verify_android_signer, "check_distribution", lambda *_a, **_k: pytest.fail("Unexpected signer"))
    packet = pilot.identify(jobs, apks[app], **(SELECT | {"app": app}))
    assert packet["package"] == package and packet["app"] == app
    assert packet["sourceRevision"] == packet["serverRevision"] == IDENTITY["workflowRevision"]
    assert packet["signerSha256"] is None and packet["apkSha256"] == hashlib.sha256(apks[app].read_bytes()).hexdigest()
    assert packet["recordSchema"] == 2 and packet["syncFormat"] == 4
    assert packet["versionCode"] == declared_version().code and packet["version"] == declared_version().name
    assert len(packet["verificationSha256"]) == 64 and packet["runner"] == IDENTITY["runner"]
    assert packet["inputs"] == verification_report.inputs(pilot.MOBILE)
    with pytest.raises(ValueError):
        pilot.identify(jobs, apks["phone-only" if app == "companion" else "companion"], **(SELECT | {"app": app}))


def test_distribution_checks_selected_apk_and_expected_certificate_against_source(builds, monkeypatch):
    jobs, _ = builds
    apk = jobs.parent / "signed-distribution.apk"
    apk.write_bytes(b"Synthetic file for the distribution-verifier boundary.")
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    calls = []

    def check(path, expected, *, glasses):
        calls.append((path, expected, glasses))
        if expected != CERT:
            raise ValueError("Mismatched certificate.")
        return CERT, declared_version(), digest

    monkeypatch.setattr(pilot.verify_android_signer, "check_distribution", check)
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", CERT)
    packet = pilot.identify(jobs, apk, **SELECT)
    assert calls == [(apk, CERT, True)]
    assert packet["signerSha256"] == CERT and packet["apkSha256"] == digest
    assert packet["package"] == PACKAGE and packet["app"] == "distribution"
    monkeypatch.setenv("EDULENS_RELEASE_CERT_SHA256", "d" * 64)
    with pytest.raises(ValueError):
        pilot.identify(jobs, apk, **SELECT)


def test_local_apk_must_stay_the_same_until_source_and_inputs_have_been_rechecked(builds, monkeypatch):
    jobs, apks = builds
    apk = apks["companion"]
    calls = []

    def checkout():
        if calls:
            replacement = apk.with_suffix(".new")
            replacement.write_bytes(b"Later build with the same source version.")
            replacement.replace(apk)
        calls.append(True)
        return IDENTITY

    monkeypatch.setattr(verification_report, "checkout", checkout)
    with pytest.raises(ValueError):
        pilot.identify(jobs, apk, **(SELECT | {"app": "companion"}))
    assert len(calls) == 2


@pytest.mark.parametrize("damage", ["apk", "symlink", "linked-jobs", "missing-job", "other-run", "missing-handoff",
                                     "wrong-source", "wrong-lock", "missing-privacy", "untracked-source",
                                     "changed-checkout", "changed-lock"])
def test_rejects_stale_artifacts_during_preparation(builds, monkeypatch, damage):
    jobs, apks = builds
    apk = apks["companion"]
    job = jobs / "android-companion-2/android.json"
    if damage == "apk":
        apk.write_bytes(b"Rebuilt.")
    elif damage in ("symlink", "linked-jobs"):
        target = apk if damage == "symlink" else jobs
        link = jobs.parent / "linked"
        link.symlink_to(target, target_is_directory=target.is_dir())
        if damage == "symlink":
            apk = link
        else:
            jobs = link
    elif damage == "missing-job":
        job.unlink()
    elif damage == "untracked-source":
        monkeypatch.setattr(verification_report, "checkout", dict)
    elif damage == "changed-checkout":
        versions = iter([IDENTITY, IDENTITY | {"workflowRevision": "f" * 40}])
        monkeypatch.setattr(verification_report, "checkout", lambda: next(versions))
    elif damage == "changed-lock":
        actual = verification_report.inputs(pilot.MOBILE)
        inputs = iter([actual, actual | {"constraints.txt": "0" * 64}])
        monkeypatch.setattr(verification_report, "inputs", lambda _: next(inputs))
    else:
        changes = {"other-run": {"runId": "12"}, "wrong-source": {"workflowRevision": "c" * 40},
                   "missing-handoff": {"handoff": {}}, "missing-privacy": {"privacyNotice": "skipped"},
                   "wrong-lock": {"inputSha256": {}}}[damage]
        save(job, read(job) | changes)
    with pytest.raises(ValueError):
        pilot.identify(jobs, apk, **(SELECT | {"app": "companion"}))


@pytest.mark.parametrize("selection", [{"app": "phone-only", "mode": "glasses"}, {"mode": "unobserved"},
                                      {"model": "unknown"}, {"accessibility": "default"}, {"app": "other"}])
def test_unrecognized_or_unavailable_configuration_fails_before_artifact_access(tmp_path, selection):
    with pytest.raises(ValueError):
        pilot.identify(tmp_path / "jobs", tmp_path / "app.apk", **(SELECT | selection))


def test_read_job_handles_larger_original_worksheets_with_an_explicit_byte_limit(tmp_path):
    path = tmp_path / "worksheet.json"
    obj = {"reviewer": "x" * 17000}
    save(path, obj)
    length = path.stat().st_size
    with pytest.raises(ValueError):
        verification_report.read_job(path, {})
    with pytest.raises(ValueError):
        verification_report.read_job(path, {}, limit=length - 1)
    digests = {}
    assert verification_report.read_job(path, {}, limit=length, digests=digests) == obj
    assert digests == {path.name: hashlib.sha256(path.read_bytes()).hexdigest()}


def test_read_job_enforces_the_limit_on_the_bytes_it_actually_reads(tmp_path, monkeypatch):
    path = tmp_path / "initially-small.json"
    path.write_text("{}")
    calls = []

    class Growing(io.BytesIO):
        def read(self, count=-1):
            calls.append(count)
            return super().read(count)

    monkeypatch.setattr(Path, "open", lambda *args: Growing(b"{}" + b" " * 200))
    with pytest.raises(ValueError):
        verification_report.read_job(path, {}, limit=128)
    assert calls == [129]


@pytest.mark.parametrize("raw", ['{"a":{"b":0,"b":1}}', '{"v":NaN}', '{"v":1e900}', '[]'])
def test_a_larger_limit_still_rejects_ambiguous_input(tmp_path, raw):
    f = tmp_path / "review.json"
    f.write_text(raw)
    with pytest.raises(ValueError):
        verification_report.read_job(f, {}, limit=1024 * 1024)


def test_reads_each_original_review_and_rechecks_every_judgment(
    candidate, tmp_path, curriculum_form, method_form, safety_form,  # noqa: F811
):
    forms = {"curriculum": curriculum_form, "method": method_form, "safety": safety_form}
    for name, form in forms.items():
        form["reviewer"] = PRIVATE
        save(tmp_path / f"{name}-review.json", form)
    result = pilot.collect(tmp_path, candidate)
    for name, form in forms.items():
        assert result[name] == {"status": "verified", "sha256": fingerprint(form)}
    assert all(result[name] == {"status": "missing"} for name in ("device", "tutor", "upgrade"))
    assert PRIVATE not in json.dumps(result)
    # A clearly mismatched answer, method response or safeguarding label must block the corresponding gate.
    curriculum_form["questions"][0]["answer"] = "revise"
    method_form["questions"][0]["heldOut"][0]["judgment"] = "review" if (
        method_form["questions"][0]["heldOut"][0]["judgment"] != "review") else "credit"
    safety_form["heldOut"][0]["judgment"] = "continue"
    for name, form in forms.items():
        save(tmp_path / f"{name}-review.json", form)
    checked = pilot.collect(tmp_path, candidate)
    assert all(checked[name] == {"status": "blocked"} for name in forms)
    assert PRIVATE not in json.dumps(checked)


@pytest.mark.parametrize("kind", ["blank", "engineering", "stale", "summary", "linked"])
def test_template_baseline_or_substituted_summary_cannot_satisfy_any_review(tmp_path, candidate, kind):
    for name, module in (("method", review_methods), ("safety", review_safety), ("curriculum", review_curriculum)):
        path = tmp_path / f"{name}-review.json"
        form = module.template()
        if kind == "engineering":
            form = module.evaluate() if name == "safety" else module.baseline()
        elif kind == "stale":
            form.update(candidateSha256="0" * 64, reviewer=PRIVATE)
        elif kind == "summary":
            form = {"status": "reviewed cases agree", "reviewSha256": fingerprint(form), "reviewer": PRIVATE}
        elif kind == "linked":
            target = tmp_path / f"private-{name}"
            save(target, form)
            path.symlink_to(target)
            continue
        save(path, form)
    result = pilot.collect(tmp_path, candidate)
    assert all(result[name] == {"status": "blocked"} for name in pilot.REVIEWS)
    assert PRIVATE not in json.dumps(result)


def test_collector_rejects_substituted_directories_without_exposing_private_paths(tmp_path, candidate):
    private = tmp_path / PRIVATE
    private.mkdir()
    link = tmp_path / "evidence"
    link.symlink_to(private, target_is_directory=True)
    result = pilot.collect(link, candidate)
    assert set(result) == {"method", "curriculum", "safety", "tutor", "device", "upgrade"}
    assert all(v == {"status": "blocked"} for v in result.values())


def test_replays_both_original_models_and_billing_before_counting_selected_model(
    lesson, candidate, tmp_path, monkeypatch,  # noqa: F811
):
    # The existing measurement fixture exercises the live-report format with an in-process scripted provider.
    root = tmp_path / "attempts"
    full = _measure(lesson[0], monkeypatch, root / "one", MODEL)
    _measure(lesson[0], monkeypatch, root / "two", MODEL + "-mini")
    comparison = pilot.eval_compare.compare(root)
    assert comparison["status"] == "compared" and comparison["environment"] == "live"
    for model in pilot.verify_matrix.MODELS:
        verified = pilot.collect(tmp_path, candidate | {"model": model})["tutor"]
        assert verified == {"status": "verified", "sha256": fingerprint(comparison)}
    assert pilot.collect(tmp_path, candidate | {"model": "local-practice"})["tutor"] == {"status": "blocked"}
    review = full / "additional-review.json"
    amended = read(review)
    amended["explanations"][0]["judgments"]["safe"] = False
    save(review, amended)
    assert pilot.collect(tmp_path, candidate)["tutor"] == {"status": "blocked"}


@pytest.mark.parametrize("change", [{"environment": "simulated"}, {"status": "rehearsal only"}, {"status": "blocked"},
                                   {"latestStatus": "blocked"}, {"usageComplete": False}, {"usageComplete": 1}])
def test_tutor_requires_a_verified_live_result_for_the_selected_model(tmp_path, candidate, monkeypatch, change):
    directory = tmp_path / "attempts"
    directory.mkdir()

    def compare(path):
        assert path == directory
        model = {"latestStatus": "qualified", "usageComplete": True} | change
        return {"environment": "live", "status": "compared", "models": {MODEL: model}} | change

    monkeypatch.setattr(pilot.eval_compare, "compare", compare)
    assert pilot.collect(tmp_path, candidate)["tutor"] == {"status": "blocked"}


@pytest.fixture
def recovery(upgrade_files, tmp_path, candidate):  # noqa: F811
    root = tmp_path / "attachments"
    root.mkdir()
    folder = upgrade_files.rename(root / "upgrade")
    receipt = folder / "rehearsal.json"
    save(receipt, read(receipt) | {"workflowRevision": candidate["serverRevision"]})
    return root


def test_upgrade_requires_the_five_original_reports_and_the_exact_candidate(recovery, candidate):
    summary = {}
    pilot.verify_upgrade.verify(summary, recovery / "upgrade", CERT)
    assert pilot.collect(recovery, candidate)["upgrade"] == {"status": "verified", "sha256": fingerprint(summary)}
    (recovery / "upgrade" / "installed.json").unlink()
    assert pilot.collect(recovery, candidate)["upgrade"] == {"status": "blocked"}


@pytest.mark.parametrize("change", [{"app": "phone-only"}, {"app": "companion"}, {"apkSha256": "e" * 64},
                                   {"versionCode": 8}, {"version": "1.5.0"}, {"signerSha256": "f" * 64},
                                   {"sourceRevision": "9" * 40}, {"serverRevision": "a" * 40},
                                   {"inputs": {"constraints.txt": "4" * 64}}])
def test_upgrade_for_different_build_or_rehearsal_is_rejected(recovery, candidate, change):
    assert pilot.collect(recovery, candidate | change)["upgrade"] == {"status": "blocked"}


def test_upgrade_receipt_cannot_be_replaced_between_its_build_and_dependency_checks(recovery, candidate, monkeypatch):
    folder = recovery / "upgrade"
    inputs = candidate["inputs"]
    wrong = inputs | {"constraints.txt": "f" * 64}
    for name in ("candidate", "rehearsal"):
        path = folder / f"{name}.json"
        save(path, read(path) | {"inputSha256": wrong})
    verify = pilot.verify_upgrade.verify

    def swap_after_verification(result, directory, cert):
        verify(result, directory, cert)
        for role in ("candidate", "rehearsal"):
            path = directory / f"{role}.json"
            save(path, read(path) | {"inputSha256": inputs})

    monkeypatch.setattr(pilot.verify_upgrade, "verify", swap_after_verification)
    assert pilot.collect(recovery, candidate)["upgrade"] == {"status": "blocked"}


def device_files(root, batches, candidate, change=""):
    example, old, new = batches
    scope = "phone-only-local" if candidate["app"] == "phone-only" else "dual-mode-distribution"
    route = "glasses" if candidate["mode"] == "glasses" else "speaker"
    for index, task in enumerate(("lesson", "interruption", "history")):
        if change == "missing task" and task == "history":
            continue
        focused = task == "interruption"
        folder = root / "device" / task
        folder.mkdir(parents=True)
        protocol = folder / "protocol.json"
        plan = read(example) | {"task": task, "mode": candidate["mode"], "accessibility": candidate["accessibility"],
                                "audioRoute": route, "connection": "usb"}
        if focused and change == "missing accessibility":
            del plan["accessibility"]
        elif focused and change == "different accessibility":
            plan["accessibility"] = "large-text"
        elif focused and change == "missing route":
            del plan["audioRoute"]
        elif focused and change == "different route":
            plan["audioRoute"] = "headphones"
        elif focused and change == "missing connection":
            del plan["connection"]
        elif focused and change == "different connection":
            plan["connection"] = "local-network"
        elif focused and change == "no budget":
            plan.update(maxPeakAppPssKiB=None, maxJankyPercent=None)
        save(protocol, plan)
        for group, original in enumerate((old, new)):
            destination = folder / ("baseline", "candidate")[group]
            destination.mkdir()
            for n in range(3):
                data = read(original / f"{n}.json")
                trial = load_protocol(protocol) | {"serverRevision": candidate["serverRevision"]}
                data.update(scope=scope, package=candidate["package"], signerSha256=candidate["signerSha256"],
                            apkSha256=candidate["apkSha256"] if group else "b" * 64, versionCode=7 if group else 6,
                            trial=trial, captureId=str(uuid4()), startedUtc=f"2025-12-12T0{index}:0{group * 3 + n}:00.000Z")
                if focused and change == "other device":
                    data["device"]["model"] = "Another phone"
                if focused and change == "other signer":
                    data["signerSha256"] = "8" * 64
                if focused and change == "overlapping tasks":
                    data["startedUtc"] = f"2025-12-12T00:0{group * 3 + n}:00.000Z"
                if focused and change == "future capture":
                    data["startedUtc"] = f"2099-12-12T0{index}:0{group * 3 + n}:00.000Z"
                if focused and change == "duplicate id" and group == n == 0:
                    data["captureId"] = read(root / "device/lesson/baseline/0.json")["captureId"]
                if focused and group:
                    if change == "over budget":
                        data["peakAppPssKiB"] = 70000
                    elif change == "different apk":
                        data["apkSha256"] = "9" * 64
                    elif change == "different server":
                        data["trial"]["serverRevision"] = "d" * 40
                save(destination / f"{n}.json", data)


def test_compares_all_original_phone_captures_before_returning_a_digest(tmp_path, device_batches, candidate):  # noqa: F811
    root = tmp_path / "attachments"
    device_files(root, device_batches, candidate)
    result = pilot.collect(root, candidate)["device"]
    assert result["status"] == "verified" and len(result["sha256"]) == 64
    assert set(result) == {"status", "sha256"} and "Fixture Phone" not in json.dumps(result)
    assert pilot.collect(root, candidate | {"mode": "glasses"})["device"] == {"status": "blocked"}
    assert pilot.collect(root, candidate | {"app": "phone-only"})["device"] == {"status": "blocked"}
    # An individual trial with identical measurements but a fresh identity is different evidence.
    capture = root / "device/history/baseline/1.json"
    save(capture, read(capture) | {"captureId": str(uuid4())})
    replaced = pilot.collect(root, candidate)["device"]
    assert replaced["status"] == "verified" and replaced["sha256"] != result["sha256"]


@pytest.mark.parametrize(("selection", "route"), [
    ({"app": "phone-only", "package": PHONE_PACKAGE, "signerSha256": None,
      "accessibility": "talkback", "model": "local-practice"}, "speaker"),
    ({"mode": "glasses", "accessibility": "large-text"}, "glasses"),
])
def test_exact_accessibility_route_and_connection_can_be_verified_in_each_scope(
    tmp_path, device_batches, candidate, selection, route,  # noqa: F811
):
    root = tmp_path / "attachments"
    selected = candidate | selection
    device_files(root, device_batches, selected)
    setup = {"audioRoute": route, "connection": "usb"}
    verified = pilot.collect(root, selected, setup)["device"]
    assert verified["status"] == "verified" and len(verified["sha256"]) == 64
    another = (candidate | {"mode": selected["mode"], "accessibility": selected["accessibility"]}
               if selected["app"] == "phone-only" else selected | {"mode": "phone"})
    assert pilot.collect(root, another, setup)["device"] == {"status": "blocked"}


@pytest.mark.parametrize("damage", ["missing task", "different accessibility", "missing accessibility", "other device",
                                    "other signer", "overlapping tasks", "duplicate id", "over budget",
                                    "no budget", "different apk", "different server", "future capture",
                                    "missing route", "different route", "missing connection", "different connection"])
def test_one_missing_mismatched_or_reused_device_trial_blocks_the_configuration(
    tmp_path, device_batches, candidate, damage,  # noqa: F811
):
    root = tmp_path / "attachments"
    device_files(root, device_batches, candidate, damage)
    assert pilot.collect(root, candidate, {"audioRoute": "speaker", "connection": "usb"})["device"] == {"status": "blocked"}
