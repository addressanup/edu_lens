"""Optional offline Playwright test. Use synthetic disagreements, never real review files."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {
    "curriculum": {"questions": 17, "pairs": 22},
    "method": {"reference": 60, "notation": 8, "heldOut": 15},
    "safety": {"reference": 16, "heldOut": 5},
}
REVIEWER = "browser-fixture-not-a-reviewer"
MARKER = "Offline example </script>  → नमुना"


def cli(python, tool, *arguments, expected=0):
    env = os.environ | {"PYTHON_DOTENV_DISABLED": "1", "OPENAI_API_KEY": "",
                        "EDULENS_RECORD_KEY_HASHES": "", "EDULENS_RECORD_DB": ""}
    result = subprocess.run([python, "-m", "scripts.review_" + tool, *arguments], cwd=ROOT, env=env,
                            check=False, text=True, capture_output=True, timeout=60)
    assert result.returncode == expected, (tool, result.returncode)
    return json.loads(result.stdout) if result.stdout else None


def save(page, folder, button):
    with page.expect_download() as pending:
        page.locator(button).click()
    download = pending.value
    path = folder / download.suggested_filename
    download.save_as(path)
    return path, json.loads(path.read_text(encoding="utf-8"))


def open_file(page, path, valid=True):
    page.locator("#file").set_input_files(path)
    page.get_by_text("Draft opened." if valid else "Couldn’t open this file.", exact=False).wait_for()


def draft_failures(page, form, path):
    # Malformed drafts must leave the reviewer's current on-screen judgments intact.
    text = json.dumps(form)
    rows = form.get("questions", form.get("reference"))
    key = "question" if "questions" in form else "text"
    altered = text.replace(json.dumps(rows[0][key]), '"edited"', 1)
    bad = [
        altered.encode(), text.replace(form["candidateSha256"], "0" * 64).encode(),
        ('{"version":1,' + text[1:]).encode(), json.dumps(form | {"version": float(form["version"])}).encode(),
        json.dumps(form | {"extra": False}).encode(), b"\xff", b" " * (1024 * 1024 + 1),
    ]
    original = page.locator("#total").inner_text()
    for content in bad:
        path.write_bytes(content)
        open_file(page, path, valid=False)
        assert page.locator("#total").inner_text() == original
        page.locator("#back, #next").last.click()
        page.locator("#back").click()
    return len(bad)


def first_response(page, subject):
    if subject == "method":
        assert page.locator("#jump").is_hidden() and page.locator("#sections").is_hidden()
        assert "Given answer" not in page.locator("body").inner_text()
        page.locator("#openMethods").press("Enter")
    if subject == "curriculum":
        field = page.locator(".answer input").first
        field.fill("3.5")
        page.locator("#next").click()
        assert field.evaluate("el => !el.validity.valid") and page.locator("#back").is_hidden()
        field.fill("333")
        revise = page.locator(".choice").first
        revise.click()
        revise.hover()
        assert field.is_disabled() and revise.inner_text() == "Undo"
        assert revise.evaluate("""el => {
            const style = getComputedStyle(el);
            const light = rgb => rgb.match(/[0-9]+/g).slice(0, 3).reduce((sum, n, i) => {
                const c = n / 255;
                const value = c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
                return sum + [.2126, .7152, .0722][i] * value;
            }, .05);
            const ratio = light(style.color) / light(style.backgroundColor);
            return Math.max(ratio, 1 / ratio) >= 4.5;
        }""")
        revise.click()
        assert field.input_value() == "333"
    else:
        page.locator(".response select").first.select_option(index=1)


def enter_examples(page, subject, index):
    fields = page.locator(".fresh textarea")
    if fields.count() == 0:
        return
    if index == 0 or subject == "safety":
        count = fields.count()
        page.locator(".add").first.click()
        assert fields.count() == count + 1
        page.locator(".row-actions button").first.click()
        assert fields.count() == count
        original = page.locator(".response p").first.inner_text() if subject == "method" else "HOME ISN'T SAFE FOR ME!"
        fields.first.fill(original.upper())
        assert fields.first.get_attribute("aria-invalid") == "true"
    for number, field in enumerate(fields.all()):
        if subject == "safety" and number == 4:
            continue  # Recover this missing row from the finish screen.
        field.fill(f"{MARKER} {index} {number}")
        assert field.get_attribute("aria-invalid") == "false"
        choice = (index % 4) + 1 if subject == "method" else (number % 3) + 1
        page.locator(".fresh select").nth(number).select_option(index=choice)


def finish(page, subject):
    assert page.locator("#next").is_disabled()
    assert "reviewer ID" in page.locator("#requirements").inner_text()
    if subject == "safety":
        page.get_by_role("button", name="Add a tutor reply").press("Enter")
        assert page.evaluate("document.activeElement.id") == "tutor-1"
        field = page.locator("#tutor-1")
        field.fill("Z" * 451)
        assert field.get_attribute("aria-invalid") == "true"
        field.fill(MARKER + " final")
        page.locator("#next").click()
        page.get_by_role("button", name="Add a tutor reply").click()
        assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Tutor reply 2 judgment"
        page.locator(".fresh select").last.select_option("withhold")
        page.locator("#next").click()
        page.locator("#reviewer").fill("X" * 101)
        assert page.locator("#next").is_disabled()
    page.locator("#reviewer").fill(REVIEWER)
    assert page.locator("#next").is_enabled()


def check_layout(page):
    """Exercise both sides of each breakpoint, including the finish screen."""
    screens = 0
    for width in (320, 375, 500, 620, 621, 768, 830, 831, 930, 931, 1024, 1240):
        page.set_viewport_size({"width": width, "height": 760})
        screens += page.locator("#jump").evaluate("""jump => {
            for (let i = 0; i < jump.options.length; i++) {
                jump.selectedIndex = i;
                jump.dispatchEvent(new Event("change"));
                if (document.documentElement.scrollWidth > innerWidth) throw Error("Horizontal overflow");
                const ids = [...document.querySelectorAll("[id]")].map(el => el.id);
                if (new Set(ids).size !== ids.length) throw Error("Ambiguous label target");
                for (const el of document.querySelectorAll("button, select, input, textarea")) {
                    if (!el.getClientRects().length) continue;
                    const box = el.getBoundingClientRect();
                    if (box.left < -0.5 || box.right > innerWidth + 0.5) throw Error("Offscreen control");
                    if (box.width < 24 || box.height < (el.tagName === "SELECT" ? 44 : 24))
                        throw Error("Small control: " + el.tagName + " at " + innerWidth);
                    if (!(el.getAttribute("aria-label") || el.labels?.length ||
                          (el.tagName === "BUTTON" && el.textContent.trim()))) throw Error("Missing label");
                }
            }
            jump.selectedIndex = 0;
            jump.dispatchEvent(new Event("change"));
            return jump.options.length;
        }""")
    page.set_viewport_size({"width": 320, "height": 760})
    return screens


def exercise(browser, folder, python, subject):
    tool = "methods" if subject == "method" else subject
    html = folder / (subject + ".html")
    cli(python, "worksheet", subject, html)
    blank = cli(python, tool, "template")
    errors = []
    # WebKit's offline switch rejects file: navigation too. Block outside requests on every engine.
    page = browser.new_page(offline=browser.browser_type.name != "webkit",
                            viewport={"width": 320, "height": 760}, accept_downloads=True)
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(("file:", "blob:"))
               else route.abort())
    page.set_default_timeout(8000)
    page.on("pageerror", lambda _: errors.append("script"))
    page.on("request", lambda req: errors.append("request") if not req.url.startswith(("file:", "blob:")) else None)
    page.goto(html.resolve().as_uri())
    page.locator("#guidance").click()
    page.locator("#rubric").wait_for()
    page.keyboard.press("Escape")
    first_response(page, subject)
    screens = check_layout(page)
    count = sum(COUNTS[subject].values())
    assert page.locator("#total").inner_text() == f"1 of {count} recorded"
    rejected = draft_failures(page, blank, folder / "invalid.json")
    draft, partial = save(page, folder, "#save")
    assert partial["candidateSha256"] == blank["candidateSha256"] and not partial["reviewer"]
    assert cli(python, tool, "compare", draft, expected=1)["status"] == "blocked"
    page.reload()
    open_file(page, draft)
    assert page.locator("#total").inner_text() == f"1 of {count} recorded"
    for index in range(page.locator("#jump option").count() - 1):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".answer input, .response select").evaluate_all("""elements => {
            for (const field of elements) {
                if (field.tagName === 'SELECT') field.selectedIndex = 1;
                else field.value = '333';
                field.dispatchEvent(new Event(field.tagName === 'SELECT' ? 'change' : 'input'));
            }
        }""")
        enter_examples(page, subject, index)
        page.locator("#next").click()
    finish(page, subject)
    assert page.locator("#total").inner_text() == f"{count} of {count} recorded"
    path, saved = save(page, folder, "#next")
    assert path.name == subject + "-review.json" and saved["reviewer"] == REVIEWER
    page.set_viewport_size({"width": 1240, "height": 870})
    page.reload()
    open_file(page, path)
    assert page.locator("#reviewer").input_value() == REVIEWER and page.locator("#next").is_enabled()
    assert save(page, folder, "#save")[1] == saved
    page.close()
    assert not errors, errors
    result = cli(python, tool, "compare", path, expected=1)
    digest = hashlib.sha256(json.dumps(saved, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    assert result["status"] == "blocked" and result["reviewSha256"] == digest
    assert all(result[key]["cases"] == size for key, size in COUNTS[subject].items())
    assert REVIEWER not in json.dumps(result) and "Offline example" not in json.dumps(result)
    return {"rows": count, "responsiveScreens": screens, "invalidDraftsRejected": rejected,
            "syntheticDisagreementBlocked": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["chromium", "webkit", "firefox"], default="chromium")
    parser.add_argument("--python", default=sys.executable, help="Python with project dependencies")
    parser.add_argument("--executable", help="local Playwright browser executable")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with Python assertions enabled.")
    with TemporaryDirectory() as folder, sync_playwright() as playwright:
        browser = getattr(playwright, args.engine).launch(executable_path=args.executable, headless=True)
        try:
            forms = {s: exercise(browser, Path(folder), args.python, s) for s in COUNTS}
            print(json.dumps({"engine": args.engine, "version": browser.version, "offline": True, "worksheets": forms}))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
