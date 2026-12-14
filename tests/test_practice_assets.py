"""Check the report data actually shipped in the release and instrumentation APKs."""

import json
import shutil
import struct
import warnings
import zipfile

import pytest

from scripts import practice_assets

ITEMS = "assets/fraction_checks.json"
TOPICS = "assets/school_practice.json"
SCORE = "assets/score_events_v1.json"


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


@pytest.fixture
def catalogs(tmp_path):
    source = tmp_path / "curriculum"
    shutil.copytree(practice_assets.PRACTICE, source)
    items = json.loads((source / "fraction_checks.json").read_bytes())
    topics = json.loads((source / "school_practice.json").read_bytes())
    items[0]["retired"] = True
    items[1]["retired"] = False
    items.append(items[2] | {"id": len(items), "display": "An archived example", "retired": True})
    items.reverse()
    topics["counting"]["privateDetail"] = "PRIVATE-VALUE"
    (source / "fraction_checks.json").write_bytes(encode(items))
    (source / "school_practice.json").write_bytes(encode(topics))
    expected = {
        ITEMS: [{key: value for key, value in item.items() if key in ("id", "display", "skill", "retired")}
                for item in items],
        TOPICS: {key: {"topic": entry["topic"], "activity": entry["activity"]} for key, entry in topics.items()},
    }
    return source, expected


def write_apk(tmp_path, expected, extras=()):
    path = tmp_path / "test.apk"
    with warnings.catch_warnings(), zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        warnings.simplefilter("ignore", UserWarning)  # Some negative controls deliberately repeat a ZIP member.
        for name, value in [*expected.items(), *extras]:
            archive.writestr(name, value if isinstance(value, bytes) else encode(value))
    return path


def rejected(apk, source, **options):
    with pytest.raises(ValueError) as caught:
        practice_assets.verify_practice_assets(apk, source, **options)
    assert str(caught.value) == "The APK practice assets must match the report fields in the curriculum."
    assert caught.value.__suppress_context__


def test_preserves_original_order_retired_ids_false_and_absent_flags_and_activities(tmp_path, catalogs):
    source, expected = catalogs
    extras = [("classes.dex", b"synthetic compiled code"), ("assets/dexopt/baseline.prof", b"\x00"),
              ("assets/app.config", {"app": "EduLens"}), ("assets/fonts/manifest.json", {"display": "normal"}),
              ("assets/license.txt", b"[Licensed]"), ("assets/dependency/table.json", [1, 2, 3])]
    result = practice_assets.verify_practice_assets(write_apk(tmp_path, expected, extras), source)
    assert result == practice_assets.practice_asset_counts(source) == {
        "reportItems": len(expected[ITEMS]), "practiceTopics": len(expected[TOPICS])}


@pytest.mark.parametrize("damage", [
    "missing-items", "missing-topics", "source-questions", "source-topics", "proposal", "reordered",
    "forgotten-history", "wrong-display", "missing-skill", "wrong-topic", "wrong-activity", "missing-topic",
    "extra-topic-field", "extra-item-field", "unexpected-retired", "omitted-retired", "null-for-false",
    "one-for-true", "number-for-bool", "float-for-id", "null-item", "array-topic", "dict-for-list", "list-for-dict",
])
def test_each_field_and_the_entire_catalog_are_checked(tmp_path, catalogs, damage):
    source, expected = catalogs
    items, topics = expected[ITEMS], expected[TOPICS]
    if damage == "missing-items":
        del expected[ITEMS]
    elif damage == "missing-topics":
        del expected[TOPICS]
    elif damage.startswith("source-"):
        name = ITEMS if damage == "source-questions" else TOPICS
        expected[name] = (source / name.split("/")[-1]).read_bytes()
    elif damage == "proposal":
        items.append({"id": len(items), "skill": "ratios", "display": "PRIVATE-VALUE"})
    elif damage == "reordered":
        items.reverse()
    elif damage == "forgotten-history":
        del items[0]
    elif damage == "wrong-display":
        items[0]["display"] += " changed"
    elif damage == "missing-skill":
        del items[0]["skill"]
    elif damage in ("wrong-topic", "wrong-activity"):
        topics["counting"][damage.removeprefix("wrong-")] = "PRIVATE-VALUE"
    elif damage == "missing-topic":
        del topics["counting"]
    elif damage == "extra-topic-field":
        topics["counting"]["answer"] = "PRIVATE-VALUE"
    elif damage == "extra-item-field":
        items[0]["answer"] = "PRIVATE-VALUE"
    elif damage == "unexpected-retired":
        next(item for item in items if "retired" not in item)["retired"] = False
    elif damage == "omitted-retired":
        del items[0]["retired"]
    elif damage == "null-for-false":
        next(item for item in items if item.get("retired") is False)["retired"] = None
    elif damage == "one-for-true":
        items[0]["retired"] = 1
    elif damage == "number-for-bool":
        next(item for item in items if item["id"] == 0)["id"] = False
    elif damage == "float-for-id":
        items[0]["id"] = float(items[0]["id"])
    elif damage == "null-item":
        items[0] = None
    elif damage == "array-topic":
        topics["counting"] = ["Counting", "A topic"]
    elif damage == "dict-for-list":
        expected[ITEMS] = {"items": items}
    else:
        expected[TOPICS] = list(topics.values())
    rejected(write_apk(tmp_path, expected), source)


@pytest.mark.parametrize("name,source_file", [
    ("assets/proposed_checks.json", None), ("assets/review_forms.json", None),
    ("assets/unrelated.json", None), ("assets/backup/FRACTION_CHECKS.JSON", None),
    ("assets/schemas/SCHOOL_PRACTICE.JSON", None), ("res/raw/review_forms.json", None),
    ("assets/nested/renamed.json", "proposed_checks.json"), ("assets/nested/renamed.json", "review_forms.json"),
    ("assets/nested/renamed.txt", "fraction_checks.json"), ("assets/nested/renamed.json", "school_practice.json"),
    ("assets/library/nested.json", "wrapped-proposals"), ("assets/nested/library.json", "projection"),
    ("assets/library/nested.json", "single-proposed-display"), ("assets/library/nested.json", "one-review-form"),
    ("assets/../assets/school_practice.json", None), ("assets\\PRIVATE-VALUE.json", None), (ITEMS, None),
])
def test_detects_extra_assets_and_renamed_curriculum(tmp_path, catalogs, name, source_file):
    source, expected = catalogs
    if source_file == "projection":
        content = list(reversed(expected[ITEMS]))
    elif source_file == "wrapped-proposals":
        content = {"metadata": {"fixtures": json.loads((source / "proposed_checks.json").read_bytes())}}
    elif source_file == "single-proposed-display":
        item = json.loads((source / "proposed_checks.json").read_bytes())[0]
        content = {"nested": [{"skill": item["skill"], "display": item["display"]}]}
    elif source_file == "one-review-form":
        groups = json.loads((source / "review_forms.json").read_bytes())
        label, items = next(iter(next(iter(groups.values())).items()))
        content = {"extra": "other library data", label: items}
    elif source_file:
        content = json.loads((source / source_file).read_bytes())
    else:
        content = {}
    rejected(write_apk(tmp_path, expected, [(name, content)]), source)


def test_only_the_instrumentation_apk_can_include_the_exact_lesson_score_fixture(tmp_path, catalogs):
    source, expected = catalogs
    fixture = (practice_assets.ROOT / "tests/fixtures/lesson_events" / SCORE.split("/")[-1]).read_bytes()
    apk = write_apk(tmp_path, expected, [(SCORE, fixture)])
    rejected(apk, source)
    assert practice_assets.verify_practice_assets(apk, source, instrumentation=True) == practice_assets.practice_asset_counts(source)
    rejected(write_apk(tmp_path, expected, [(SCORE, {"private": "PRIVATE-VALUE"})]), source, instrumentation=True)
    rejected(write_apk(tmp_path, expected, [("assets/nested/score_events_v1.json", fixture)]), source, instrumentation=True)


@pytest.mark.parametrize("damage", [
    "duplicate-json", "overflow", "nan", "encoding", "oversized", "not-zip", "corrupt-member",
    "duplicate-non-curriculum", "missing-source", "non-object-item", "duplicate-source-key", "duplicate-source-id",
    "short-source", "boolean-id", "invalid-retired", "invalid-source-display", "invalid-source-topic",
])
def test_unreadable_or_ambiguous_inputs_fail_privately(tmp_path, catalogs, damage):
    source, expected = catalogs
    items, topics = source / "fraction_checks.json", source / "school_practice.json"
    if damage == "duplicate-json":
        expected[TOPICS] = b'{"counting":"PRIVATE-VALUE",' + encode(expected[TOPICS])[1:]
    elif damage in ("overflow", "nan"):
        expected[ITEMS] = b'[' + (b"1e99999" if damage == "overflow" else b"NaN") + b']'
    elif damage == "encoding":
        expected[ITEMS] = b"\xffPRIVATE-VALUE"
    elif damage == "oversized":
        expected[ITEMS] = b" " * (4 * 1024 * 1024 + 1)
    elif damage == "missing-source":
        items.unlink()
    elif damage == "duplicate-source-key":
        topics.write_bytes(b'{"counting":null,' + topics.read_bytes()[1:])
    elif damage in ("non-object-item", "duplicate-source-id", "short-source", "boolean-id", "invalid-retired",
                    "invalid-source-display"):
        rows = json.loads(items.read_bytes())
        if damage == "non-object-item":
            rows[0] = None
        elif damage == "short-source":
            rows = rows[:10]
        elif damage == "duplicate-source-id":
            rows[0]["id"] = rows[1]["id"]
        else:
            key, value = {"boolean-id": ("id", False), "invalid-retired": ("retired", 1),
                          "invalid-source-display": ("display", "")}[damage]
            rows[0][key] = value
        items.write_bytes(encode(rows))
    elif damage == "invalid-source-topic":
        topics.write_bytes(encode({"counting": {"activity": True, "topic": "Counting"}}))
    extras = [("classes.dex", b"abc")] * 2 if damage == "duplicate-non-curriculum" else []
    apk = write_apk(tmp_path, expected, extras)
    if damage == "not-zip":
        apk.write_bytes(b"PRIVATE-VALUE")
    elif damage == "corrupt-member":
        with zipfile.ZipFile(apk) as archive:
            entry = archive.getinfo(ITEMS)
        raw = bytearray(apk.read_bytes())
        name_len, extra_len = struct.unpack_from("<HH", raw, entry.header_offset + 26)
        raw[entry.header_offset + 30 + name_len + extra_len + entry.compress_size // 2] ^= 0xFF
        apk.write_bytes(raw)
    rejected(apk, source)
