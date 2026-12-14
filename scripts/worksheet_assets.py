"""Build a single offline worksheet. Only the embedded script can run."""

import base64
import hashlib
import json
from html import escape
from pathlib import Path

ASSETS = Path(__file__).parent / "observer"
REVIEW_SCRIPTS = ("common.js", "review_fields.js", "review_rows.js", "review.js")


def _asset(name):
    return (ASSETS / name).read_text(encoding="utf-8")


def page(data, *, title, subtitle, guide, review=False):
    body = "review" if review else "worksheet"
    styles = _asset("worksheet.css") + (_asset("review.css") if review else "")
    scripts = REVIEW_SCRIPTS if review else ("common.js", "worksheet.js")
    # Insert JSON last so a prompt cannot be interpreted as a template or close the script tag.
    packet = json.dumps(data, allow_nan=False).replace("<", r"\u003c")
    script = "\n".join(map(_asset, scripts)).replace("/* PACKET */ null", packet)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode("ascii")
    return (_asset("layout.html").replace("{{MODE}}", "review" if review else "observer")
            .replace("<!-- TITLE -->", escape(title)).replace("<!-- SUBTITLE -->", escape(subtitle))
            .replace("<!-- GUIDE -->", escape(guide)).replace("<!-- CONTENT -->", _asset(body + ".html"))
            .replace("/* STYLES */", styles).replace("{{DIGEST}}", digest).replace("/* SCRIPT */", script))
