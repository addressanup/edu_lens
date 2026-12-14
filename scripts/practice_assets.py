"""Compare Android report assets with the display fields from the checkout’s curriculum."""

import json
import math
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRACTICE = ROOT / "data/curriculum/practice"
_ITEMS, _TOPICS = "fraction_checks.json", "school_practice.json"
_REVIEW = ("proposed_checks.json", "review_forms.json")
_SCORE_FIXTURE = "score_events_v1.json"
_PRACTICE_ERROR = "The APK practice assets must match the report fields in the curriculum."
_JSON_LIMIT = 4 * 1024 * 1024


def _practice_json(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(_PRACTICE_ERROR)
        return result

    def number(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError(_PRACTICE_ERROR)
        return result

    return json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_float=number, parse_constant=number)


def _read_practice_source(path):
    with path.open("rb") as stream:
        data = stream.read(_JSON_LIMIT + 1)
    if len(data) > _JSON_LIMIT:
        raise ValueError(_PRACTICE_ERROR)
    return _practice_json(data)


def _report_catalog(curriculum):
    def text(value):
        return isinstance(value, str) and value.strip()

    items = _read_practice_source(curriculum / _ITEMS)
    topics = _read_practice_source(curriculum / _TOPICS)
    if not isinstance(items, list) or len(items) < 15 or not isinstance(topics, dict) or not topics:
        raise ValueError(_PRACTICE_ERROR)
    reports = []
    for item in items:
        if (not isinstance(item, dict) or type(item.get("id")) is not int
                or not all(text(item.get(key)) for key in ("display", "skill"))
                or ("retired" in item and type(item["retired"]) is not bool)):
            raise ValueError(_PRACTICE_ERROR)
        reports.append({key: item[key] for key in ("id", "display", "skill", "retired") if key in item})
    # Android 1.4.0 used IDs 0 through 14. Keep every ID, including retired items, in source order.
    if {item["id"] for item in reports} != set(range(len(reports))):
        raise ValueError(_PRACTICE_ERROR)
    activities = {}
    for key, topic in topics.items():
        if (not text(key) or not isinstance(topic, dict)
                or not all(text(topic.get(field)) for field in ("topic", "activity"))):
            raise ValueError(_PRACTICE_ERROR)
        activities[key] = {field: topic[field] for field in ("topic", "activity")}
    return {_ITEMS: reports, _TOPICS: activities}


def _counts(catalog):
    return {"reportItems": len(catalog[_ITEMS]), "practiceTopics": len(catalog[_TOPICS])}


def practice_asset_counts(curriculum=PRACTICE):
    try:
        return _counts(_report_catalog(curriculum))
    except (OSError, RecursionError, ValueError):
        raise ValueError(_PRACTICE_ERROR) from None


def _contains_curriculum(value, review_forms, displays, activities):
    if isinstance(value, list):
        children = value
    elif isinstance(value, dict):
        display = value.get("display")
        if isinstance(display, str) and display in displays and ("skill" in value or "answer" in value):
            return True
        if isinstance(value.get("activity"), str) and value["activity"] in activities and "topic" in value:
            return True
        if any((key, child) in review_forms for key, child in value.items()):
            return True
        children = value.values()
    else:
        return False
    return any(_contains_curriculum(child, review_forms, displays, activities) for child in children)


def verify_practice_assets(apk, curriculum=PRACTICE, *, instrumentation=False):
    """Read the APK itself and compare its report catalog to an independent projection of the source."""
    try:
        catalog = _report_catalog(curriculum)
        proposals, forms = (_read_practice_source(curriculum / name) for name in _REVIEW)
        if (not isinstance(proposals, list)
                or any(not isinstance(item, dict) or not isinstance(item.get("display"), str) for item in proposals)
                or not isinstance(forms, dict) or any(not isinstance(group, dict) for group in forms.values())):
            raise ValueError(_PRACTICE_ERROR)
        review_forms = [entry for group in forms.values() for entry in group.items()]
        displays = {item["display"] for item in [*catalog[_ITEMS], *proposals]}
        activities = {topic["activity"] for topic in catalog[_TOPICS].values()}
        approved = {"assets/" + name: value for name, value in catalog.items()}
        with zipfile.ZipFile(apk) as archive:
            names = archive.namelist()
            if len(set(names)) != len(names) or not approved.keys() <= set(names):
                raise ValueError(_PRACTICE_ERROR)
            fixture = "assets/" + _SCORE_FIXTURE
            if instrumentation is True and fixture in names:
                approved[fixture] = _read_practice_source(ROOT / "tests/fixtures/lesson_events" / _SCORE_FIXTURE)
            for entry in archive.infolist():
                name = entry.filename
                parts = name.rstrip("/").split("/")
                if (entry.orig_filename != name or "\\" in name or any(part in ("", ".", "..") for part in parts)):
                    raise ValueError(_PRACTICE_ERROR)
                is_json = name.casefold().endswith(".json")
                if name not in approved and parts[-1].casefold() in (*catalog, *_REVIEW, _SCORE_FIXTURE):
                    raise ValueError(_PRACTICE_ERROR)
                if parts[0].casefold() != "assets" or entry.is_dir():
                    continue
                if name not in approved and len(parts) == 2 and is_json:
                    raise ValueError(_PRACTICE_ERROR)
                if not is_json and (Path(name).suffix.lower() not in (".txt", ".config") or entry.file_size > _JSON_LIMIT):
                    continue
                if entry.file_size > _JSON_LIMIT:
                    raise ValueError(_PRACTICE_ERROR)
                with archive.open(entry) as stream:
                    data = stream.read(_JSON_LIMIT + 1)
                try:
                    value = _practice_json(data)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    if not is_json:
                        continue  # A text asset can begin with a brace without containing JSON.
                    raise
                if name in approved:
                    # JSON serialization keeps integers, floating-point numbers and booleans distinct.
                    if json.dumps(value, sort_keys=True) != json.dumps(approved[name], sort_keys=True):
                        raise ValueError(_PRACTICE_ERROR)
                elif _contains_curriculum(value, review_forms, displays, activities):
                    raise ValueError(_PRACTICE_ERROR)
        return _counts(catalog)
    except (OSError, EOFError, RuntimeError, ValueError, zipfile.BadZipFile, zlib.error):
        raise ValueError(_PRACTICE_ERROR) from None
