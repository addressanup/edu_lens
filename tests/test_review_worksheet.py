"""Every portable worksheet must agree with exactly one independent review."""

import base64
import hashlib
import json
import re
from pathlib import Path

import pytest

from scripts import (
    pilot,
    pilot_worksheet,
    review_curriculum,
    review_methods,
    review_safety,
    review_worksheet,
    worksheet_assets,
)
from scripts.eval_evidence import fingerprint
from scripts.verification_report import same_json


def embedded(html):
    assert html.count("<script>") == html.count("</script>") == 1
    assert all(value not in html for value in ("/* PACKET */", "/* STYLES */", "<script src=", "localStorage",
                                               "sessionStorage", "fetch(", "XMLHttpRequest", "innerHTML"))
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in html
    for policy in ("default-src", "connect-src", "form-action", "base-uri"):
        assert policy + " 'none'" in html
    assert not re.search(r'<(?:link|img|iframe|object|form)\b', html)
    return json.JSONDecoder().raw_decode(script.split("const packet = ", 1)[1])[0]


@pytest.mark.parametrize("kind,template", [
    ("method", review_methods.template), ("safety", review_safety.template), ("curriculum", review_curriculum.template),
])
def test_private_form_is_deterministic_and_identical_to_one_blank_review(kind, template, tmp_path, capsys):
    path = tmp_path / "private-review.html"
    assert review_worksheet.main([kind, str(path)]) == 0
    assert path.stat().st_mode & 0o077 == 0
    html = path.read_text()
    assert html == review_worksheet.render(kind)
    data = embedded(html)
    assert same_json(data["form"], template())
    assert data["subject"] == kind and not data["form"]["reviewer"]
    assert set(data) == {"subject", "title", "form", "choices", "roles" if kind == "safety" else "skills"}
    for label in ("engineering examples agree", "reviewed cases agree", "falseCredits", "falseMisconceptions",
                  "catalogAnswer", "reviewForm", "reviewSha256", str(Path.cwd()), str(tmp_path)):
        assert label not in html
    assert review_worksheet.main([kind, str(path)]) == 1
    assert path.read_text() == html and str(tmp_path) not in capsys.readouterr().err


def test_curriculum_hides_answers_and_groups_all_pairs_without_reordering_items():
    packet = embedded(review_worksheet.render("curriculum"))
    form = packet["form"]
    assert len(form["questions"]) == 17 and len(form["pairs"]) == 22
    assert all(row["answer"] is None and set(row) == {"item", "question", "display", "answer"}
               for row in form["questions"])
    assert all(row["relationship"] is None for row in form["pairs"])
    assert "givenAnswer" not in form["questions"][0] and "notation" not in packet
    assert set(packet["choices"]) == {"parallel", "different", "revise"}
    skills = {q["item"]: skill for q, skill in zip(form["questions"], packet["skills"], strict=True)}
    assert all(skills[p["first"]] == skills[p["second"]] for p in form["pairs"])


@pytest.mark.parametrize("subject", review_worksheet.SUBJECTS)
def test_review_identity_includes_the_rubric_and_browser_judgment_mapping(monkeypatch, subject):
    template = review_worksheet.SUBJECTS[subject][1]
    original = template()["candidateSha256"]
    read_bytes = Path.read_bytes
    for source in (Path(review_worksheet.__file__), worksheet_assets.ASSETS / "review_rows.js"):
        with monkeypatch.context() as context:
            context.setattr(Path, "read_bytes", lambda path, changed=source:
                            read_bytes(path) + (b"changed" if path == changed else b""))
            assert template()["candidateSha256"] != original
    assert template()["candidateSha256"] == original


def test_method_labels_and_reference_examples_match_without_scoring_unseen_work():
    packet = embedded(review_worksheet.render("method"))
    assert set(packet["choices"]) == review_methods.OUTCOMES.keys()
    groups = packet["form"]["questions"]
    assert len(groups) == len(packet["skills"]) == 15
    assert len(set(packet["skills"])) == 5
    assert sum(len(group["reference"]) for group in groups) == 60
    assert sum(len(group["notation"]) for group in groups) == 8
    assert all(group["heldOut"] == [{"explanation": "", "judgment": None}] for group in groups)
    assert all(row["judgment"] is None for group in groups for key in review_methods.SETS for row in group[key])


def test_safety_judgments_remain_role_specific_and_blank():
    data = embedded(review_worksheet.render("safety"))
    assert data["roles"] == {"learner": list(review_safety.LEARNER), "tutor": list(review_safety.TUTOR)}
    assert set(data["choices"]) == set(review_safety.LEARNER + review_safety.TUTOR)
    assert len(data["form"]["reference"]) == 16 and len(data["form"]["heldOut"]) == 5
    assert all(row["judgment"] is None for group in ("reference", "heldOut") for row in data["form"][group])
    assert "take priority" not in json.dumps(data).lower()


def test_candidate_text_remains_data_inside_the_inline_script(monkeypatch):
    data = review_worksheet.packet("method")
    text = "</script><script>unexpected()</script> /* SCRIPT */ <!-- TITLE -->"
    data["form"]["questions"][0]["question"] = text
    monkeypatch.setattr(review_worksheet, "packet", lambda _: data)
    html = review_worksheet.render("method")
    assert text not in html
    assert fingerprint(embedded(html)) == fingerprint(data)


def test_original_observer_also_uses_the_restricted_script_and_shows_return_command():
    candidate = {"model": "local-practice", "mode": "phone", "app": "phone-only", "rehearsalId": "1" * 32}
    form = pilot.blank(candidate)
    page = pilot_worksheet.render(candidate, form, pilot.preparation(candidate), pilot.ROUTES, pilot.CONNECTIONS)
    packet = embedded(page)
    assert packet["form"] == form
    assert "check what I remember" in packet["visits"]["returnVisit"][1]
    assert "When to stop" in page and "Open method questions" not in page


@pytest.mark.parametrize("name", ["review.json", "other.html", "missing/file.html"])
def test_never_overwrite_an_original_or_emit_private_paths(tmp_path, capsys, name):
    target = tmp_path / "original"
    target.write_bytes(b"original")
    path = tmp_path / name
    if name == "other.html":
        path.symlink_to(target)
    assert review_worksheet.main(["safety", str(path)]) == 1
    assert target.read_bytes() == b"original"
    message = capsys.readouterr().err
    assert str(tmp_path) not in message and name not in message
