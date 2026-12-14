"""Check APK native libraries for local paths retained by a compiler or generated source."""

import os
import re
import zipfile
import zlib
from pathlib import Path

_BLOCK = 128 * 1024
_LOOKBACK = 4096
_ERROR = "Could not verify that packaged native libraries are free of private build paths."
# Match the start of a path in an embedded string. A slash inside a relative path or an HTTPS URL is ordinary data.
_START = rb"(?<![a-zA-Z0-9_./:~$%\x80-\xff-])(?:file://)?"
_ACCOUNT = rb"[a-zA-Z0-9_\x80-\xff][a-zA-Z0-9_.@+ \x80-\xff-]{0,254}/"
_HOME = re.compile(_START + rb"(?:(?i:[a-z]:/users/)|/Users/|/home/)(?!(?i:runner/work/))" + _ACCOUNT)
# Standard GitHub-hosted runner checkouts also appear in third-party prebuilts.
# Recognize our own project there, and identify Gradle cache layouts even when GRADLE_USER_HOME is customized.
_BUILD_MARKER = re.compile(rb"/(?:\.gradle/caches/|caches/(?:[0-9]+(?:\.[0-9]+){1,3}/transforms/|"
                           rb"transforms-[0-9]+/|modules-2/files-2\.1/)|edu[_-]?lens/mobile/|mobile/modules/edulens-glasses/)",
                           re.IGNORECASE)
_ABSOLUTE = re.compile(_START + rb"(?:[A-Za-z]:)?/[^:\x00-\x1f\"<>|?#]*\Z")


def _local_roots():
    paths = {Path(__file__).resolve().parents[1]}
    home = Path.home()
    if home.name.lower() not in ("root", "runner"):
        paths.add(home)
    prefixes = set()
    for path in paths:
        if path == path.parent:
            continue
        value = os.fsencode(path.as_posix())
        prefixes.add(value)
        if value.startswith(b"/private/var/"):  # macOS exposes /var as a symlink to /private/var.
            prefixes.add(value.removeprefix(b"/private"))
    return prefixes, re.compile(_START + rb"(?:" + b"|".join(re.escape(prefix) for prefix in prefixes) + rb")(?=/|\x00)")


def _has_private_path(stream, roots, library):
    prefixes, exact_root = roots
    tail = b""
    while block := stream.read(_BLOCK):
        # Bound both the read and the retained prefix. Compiled C/C++ source locations are normally UTF-8.
        raw = tail + block
        data = raw.replace(b"\\\\", b"/").replace(b"\\", b"/")
        if any(prefix in data for prefix in prefixes) and exact_root.search(data):
            return True
        lower = data.lower()
        if (b"/home/" in lower or b"/users/" in lower) and _HOME.search(data):
            return True
        for marker in _BUILD_MARKER.finditer(data):
            start = max(0, marker.start() - _LOOKBACK)
            prefix = (b"x" if start else b"") + data[start:marker.start() + 1]
            absolute = _ABSOLUTE.search(prefix)
            if absolute:
                # React Native's published debug AAR contains this generic Linux builder location on all four ABIs.
                if (library in ("libreactnative.so", "libhermestooling.so") and absolute[0] == b"/root/"
                        and marker[0] == b"/.gradle/caches/"):
                    continue
                return True
        # A non-delimiter sentinel keeps a sliced relative path from appearing absolute at the next block boundary.
        tail = b"x" + raw[-(_LOOKBACK + 256):]
    return False


def verify_native_paths(apk):
    """Inspect every ABI's packaged shared libraries and keep raw strings out of verification failures."""
    try:
        roots = _local_roots()
        with zipfile.ZipFile(apk) as archive:
            for entry in archive.infolist():
                if re.fullmatch(r"lib/[^/]+/[^/]+\.so", entry.filename):
                    with archive.open(entry) as stream:
                        if _has_private_path(stream, roots, entry.filename.rsplit("/", 1)[-1]):
                            raise ValueError(_ERROR)
    except (OSError, EOFError, RuntimeError, ValueError, zipfile.BadZipFile, zlib.error):
        raise ValueError(_ERROR) from None
