"""Exercise the packaged Android phone lesson on a fresh, explicitly selected emulator."""

import argparse
import json
import re
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

if __package__:
    from .android_checks import Emulator
    from .android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        packaged_version,
        verify_build_contents,
    )
    from .local_server import local_server
else:
    from android_checks import Emulator
    from android_package import (
        PACKAGE,
        PHONE_PACKAGE,
        packaged_version,
        verify_build_contents,
    )
    from local_server import local_server

MICROPHONE = "android.permission.RECORD_AUDIO"
CAMERA = "android.permission.CAMERA"
PERMISSION_DIALOGS = {"com.google.android.permissioncontroller", "com.android.permissioncontroller"}


def verify_apk(apk, *, phone_only=False):
    package = PHONE_PACKAGE if phone_only else PACKAGE
    packaged_version(apk, package=package)
    verify_build_contents(apk)
    return package


@contextmanager
def fresh_install(emulator, apk, package=PACKAGE):
    # Include uninstalled packages with retained data and packages installed for other users.
    users = emulator.run("shell", "pm", "list", "users")
    ids = re.findall(r"UserInfo\{(\d+):", users)
    if not ids:
        raise RuntimeError("Could not verify which emulator users exist.")
    for user in ids:
        packages = emulator.run("shell", "pm", "list", "packages", "-u", "--user", user, package)
        if f"package:{package}" in packages.splitlines():
            raise RuntimeError("EduLens is already installed or has retained data. Select a fresh disposable emulator.")
        if any(not line.startswith("package:") for line in packages.splitlines()):
            raise RuntimeError("Could not establish a fresh emulator package state.")
    if emulator.run("install", str(apk), timeout=180).splitlines()[-1:] != ["Success"]:
        raise RuntimeError("The fresh APK installation failed.")
    try:
        yield
    finally:
        if emulator.run("uninstall", package) != "Success":
            raise RuntimeError("Could not remove the temporary smoke-test installation.")


def verify_microphone_denied(emulator, package=PACKAGE):
    details = emulator.run("shell", "dumpsys", "package", package)
    if not re.search(rf"^\s*{re.escape(MICROPHONE)}\s*$", details, re.MULTILINE):
        raise RuntimeError("The package does not declare the expected microphone permission.")
    # Fresh installs can omit a never-granted permission from the per-user grants section.
    if re.search(rf"^\s*{re.escape(MICROPHONE)}:\s*granted=true\b", details, re.MULTILINE):
        raise RuntimeError("The typed phone lesson acquired microphone permission.")


def bounds(node):
    match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if match:
        x1, y1, x2, y2 = map(int, match.groups())
        if x2 > x1 and y2 > y1:
            return x1, y1, x2, y2
    return None


def find_node(root, text, *, exact=False, widget=None, packages=(PACKAGE,)):
    target = text.casefold()
    for node in root.iter("node"):
        if node.get("package") not in packages or node.get("enabled") != "true" or not bounds(node):
            continue
        if widget and node.get("class") != widget:
            continue
        labels = [node.get(field, "").casefold() for field in ("text", "content-desc", "hint")]
        if not target or any(label == target if exact else target in label for label in labels):
            return node
    return None


class Screen:
    def __init__(self, emulator, package=PACKAGE):
        self.package = package
        self.emulator = emulator
        self.dump_path = f"/data/local/tmp/edulens-smoke-{uuid.uuid4().hex}.xml"

    def snapshot(self):
        result = self.emulator.run("shell", "uiautomator", "dump", self.dump_path, timeout=30)
        if "dumped to" not in result.lower():
            return None
        return ET.fromstring(self.emulator.run("exec-out", "cat", self.dump_path))

    def wait_for(self, description, locate, *, timeout=30, scroll=False):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            root = self.snapshot()
            if root is not None:
                node = locate(root)
                if node is not None:
                    return node
                if scroll:
                    for view in root.iter("node"):
                        rect = bounds(view)
                        if view.get("package") == self.package and view.get("scrollable") == "true" and rect:
                            x1, y1, x2, y2 = rect
                            x, step = (x1 + x2) // 2, (y2 - y1) // 5
                            start, end = (y1 + step, y2 - step) if scroll == "up" else (y2 - step, y1 + step)
                            self.emulator.run("shell", "input", "swipe", str(x), str(start), str(x), str(end), "380")
                            break
            time.sleep(0.15)
        raise RuntimeError(f"Timed out waiting for the packaged app control '{description}'.")

    def wait(self, text, *, exact=False, widget=None, scroll=False, timeout=30, packages=None):
        return self.wait_for(text or widget, lambda root: find_node(
            root, text, exact=exact, widget=widget, packages=packages if packages is not None else (self.package,)), timeout=timeout, scroll=scroll)

    def permission(self, button, *alternatives):
        self.tap(self.wait_for(button, lambda root: permission_control(root, button, *alternatives)))

    def tap(self, node):
        x1, y1, x2, y2 = bounds(node)
        self.emulator.run("shell", "input", "tap", str((x1 + x2) // 2), str((y1 + y2) // 2))

    def fill_learner_key(self, key):
        def field():
            return self.wait("Learner key", widget="android.widget.EditText", scroll=True)

        # Android can repeat or drop injected keystrokes under load. Only inspect
        # the masked length, and never retry a submitted record operation.
        node = field()
        for attempt in range(2):
            self.tap(node)
            if attempt:
                self.emulator.run("shell", "input", "keyevent", "KEYCODE_MOVE_END",
                                  *(["KEYCODE_DEL"] * len(node.get("text", ""))))
            step = 8 if attempt else len(key)
            for start in range(0, len(key), step):
                self.emulator.run("shell", "input", "text", key[start:start + step])
            self.hide_keyboard()
            node = field()
            if len(node.get("text", "")) == len(key):
                return
        raise RuntimeError("The emulator did not enter the expected number of learner key characters.")

    def hide_keyboard(self):
        # Filter on-device. The full dump also includes unrelated keyboard diagnostics.
        ime = self.emulator.run("shell", "dumpsys input_method | grep -oE "
                                "'(mInputShown|mIsInputViewShown|isInputViewShown)=(true|false)'")
        # An inactive input service can still report a visible view. Prefer the manager.
        state = re.search(r"\bmInputShown=(true|false)\b", ime) or re.search(r"\b(?:mIsInputViewShown|isInputViewShown)=(true|false)\b", ime)
        if state and state[1] == "true":
            self.emulator.run("shell", "input", "keyevent", "KEYCODE_BACK")

    def launch(self):
        self.emulator.run("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        self.emulator.run("shell", "wm", "dismiss-keyguard")
        self.emulator.run("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                          "-c", "android.intent.category.LAUNCHER", "-n", f"{self.package}/.MainActivity")

    def close(self):
        self.emulator.run("shell", "rm", "-f", self.dump_path)


def permission_control(root, *buttons):
    # Google ships the system controller with Android's resource namespace on API 35.
    ids = {f"{package}:id/{button}" for package in PERMISSION_DIALOGS for button in buttons}
    for node in root.iter("node"):
        if node.get("package") in PERMISSION_DIALOGS and node.get("resource-id") in ids and (
            node.get("enabled") == "true" and node.get("clickable") == "true" and bounds(node)
        ):
            return node
    return None


@contextmanager
def presentation(emulator):
    """Restore the selected emulator's font scale and rotation even if a check fails."""
    scale = emulator.run("shell", "settings", "get", "system", "font_scale")
    rotation = emulator.run("shell", "wm", "user-rotation")
    if not re.fullmatch(r"(?:free|lock [0-3])", rotation) or not re.fullmatch(r"(?:null|[0-9]+(?:\.[0-9]+)?)", scale):
        raise RuntimeError("Could not read the emulator's current display settings.")
    try:
        emulator.run("shell", "wm", "user-rotation", "lock", "0")
        emulator.run("shell", "settings", "put", "system", "font_scale", "1.4")
        yield
    finally:
        try:
            if scale == "null":
                emulator.run("shell", "settings", "delete", "system", "font_scale")
            else:
                emulator.run("shell", "settings", "put", "system", "font_scale", scale)
        finally:
            emulator.run("shell", "wm", "user-rotation", *rotation.split())


def rotated_draft(root, package=PACKAGE):
    if root.get("rotation") != "1" or find_node(root, "Live worksheet camera preview", packages=(package,)) is None:
        return None
    return find_node(root, "my turn", exact=True, widget="android.widget.EditText", packages=(package,))


def speech_control(root, package=PACKAGE):
    speak = find_node(root, "Speak", exact=True, packages=(package,))
    return speak if speak is not None else find_node(root, "On-device speech is unavailable", packages=(package,))


def require_new_frames(host, *, timeout=15):
    def count():
        with urlopen(f"http://{host}/health", timeout=3) as response:
            return json.load(response)["frames"]

    # The first frame could already be in flight as the display changes.
    initial = count()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.25)
        if count() >= initial + 2:
            return
    raise RuntimeError("The server stopped decoding camera frames after rotation.")


class NoticeFailure(RuntimeError):
    """Report a fixed checkpoint without exposing a device identifier, UI dump or raw ADB error."""

    def __init__(self, step):
        self.stage = step if step in ("notice-disclosure", "notice-open", "notice-guidance", "notice-close") else "lesson"
        super().__init__(f"Could not verify the rehearsal instructions at {self.stage}.")


def check_notice(screen, package):
    """Read the launch disclosure and expanded instructions before the first permission request."""
    step = "notice-disclosure"
    try:
        if package == PHONE_PACKAGE:
            screen.wait("Phone-stand rehearsal", exact=True, timeout=60)
            disclosure = screen.wait("This phone streams worksheet video", scroll=True)
        else:
            disclosure = screen.wait("both lesson modes stream video", timeout=60)
        notice = " ".join(disclosure.get(k, "") for k in ("text", "content-desc")).casefold()
        if any(phrase not in notice for phrase in ("for adult rehearsal only", "local edulens server",
                                                    "guided questions and selected page images go to openai",
                                                    "independent practice locally")):
            raise RuntimeError("The pre-launch rehearsal and data-use disclosure was incomplete.")

        step = "notice-open"
        screen.tap(screen.wait("Lesson controls and privacy", exact=True, scroll=True))
        # Confirm the single tap changed the control before scrolling away from it.
        screen.wait("Hide lesson controls and privacy", exact=True)
        step = "notice-guidance"
        for text in ("Stopping a lesson", "What gets saved", "Export creates a separate file", "If something looks wrong"):
            screen.wait(text, scroll=True)
        step = "notice-close"
        screen.tap(screen.wait("Hide lesson controls and privacy", exact=True, scroll="up"))
        screen.wait("Lesson controls and privacy", exact=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, ET.ParseError):
        raise NoticeFailure(step) from None


def exercise(emulator, host, package=PACKAGE):
    screen = Screen(emulator, package)
    try:
        with presentation(emulator):
            verify_microphone_denied(emulator, package)
            screen.launch()
            check_notice(screen, package)
            screen.tap(screen.wait("Start phone-stand lesson", exact=True, scroll=True))
            screen.permission("permission_deny_button")
            screen.wait("Camera access was declined", scroll=True)
            screen.tap(screen.wait("Start phone-stand lesson", exact=True, scroll="up"))
            screen.permission("permission_allow_foreground_only_button")
            screen.wait("Camera on. Built-in practice only.")
            option = screen.wait_for("speech or typing alternative", lambda root: speech_control(root, package), scroll=True)
            if option.get("text", "").casefold() == "speak":
                for attempt in range(2):
                    screen.tap(screen.wait("Speak", exact=True, scroll=True))
                    if attempt:
                        screen.permission("permission_deny_button", "permission_deny_and_dont_ask_again_button")
                    else:
                        screen.permission("permission_deny_button")
                    screen.wait("You can type your question", scroll="up")
                speech = "denied-and-retried"
                print("Microphone denial and retry passed.", flush=True)
            else:
                speech = "unavailable-typed"
                print("On-device speech unavailable. Verified the typing alternative.", flush=True)
            screen.tap(screen.wait("", widget="android.widget.EditText", scroll="up"))
            emulator.run("shell", "input", "text", "my%sturn")
            screen.wait("my turn", exact=True, widget="android.widget.EditText")
            screen.hide_keyboard()
            emulator.run("shell", "wm", "user-rotation", "lock", "1")
            screen.wait_for("landscape preview and unsent question", lambda root: rotated_draft(root, package))
            require_new_frames(host)
            screen.tap(screen.wait("Send", exact=True, scroll=True))
            screen.wait("Three quarters is how many eighths?", scroll="up")
            emulator.run("shell", "wm", "user-rotation", "lock", "0")
            screen.wait_for("portrait reply", lambda root: find_node(root, "Three quarters is how many eighths?", packages=(package,))
                            if root.get("rotation") == "0" else None, scroll="up")
            require_new_frames(host)
            screen.tap(screen.wait("End lesson", exact=True, scroll=True))
            screen.wait("Last lesson", exact=True, scroll=True)
            screen.wait("Phone stand", scroll=True)
            screen.wait("1 learner turn · 1 tutor reply · 1 shown", scroll=True)
            verify_microphone_denied(emulator, package)
            # A second session must reacquire the camera. Backgrounding it must replace the
            # first guest report, not revive the old viewfinder or keep listening.
            screen.tap(screen.wait("Start phone-stand lesson", exact=True, scroll="up"))
            screen.wait("Camera on. Built-in practice only.")
            emulator.run("shell", "input", "keyevent", "KEYCODE_HOME")
            screen.wait_for("home screen", lambda root: next((node for node in root.iter("node")
                            if node.get("package") in {"com.android.launcher3", "com.google.android.apps.nexuslauncher"}), None))
            screen.launch()
            screen.wait("Last lesson", exact=True, scroll=True)
            screen.wait("Phone stand", scroll=True)
            screen.wait("0 learner turns · 0 tutor replies", scroll=True)
            verify_microphone_denied(emulator, package)
            return speech
    finally:
        screen.close()


def rehearse(emulator, package):
    with (
        local_server(application="scripts.phone_fixture:app", OPENAI_API_KEY="", EDULENS_REALTIME_MODEL="", PYTHON_DOTENV_DISABLED="1",
                     EDULENS_RECORD_DB="", EDULENS_RECORD_KEY_HASHES="") as host,
        emulator.reverse(8000, host),
    ):
        speech = exercise(emulator, host, package)
    print("Packaged app passed the typed phone lesson and report rehearsal with microphone permission denied.")
    return speech


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path, help="packaged EduLens APK built for the emulator ABI")
    parser.add_argument("--phone-only", action="store_true", help="require the local phone rehearsal build")
    options = parser.parse_args()
    apk = options.apk.resolve()
    package = verify_apk(apk, phone_only=options.phone_only)
    device = Emulator()
    with fresh_install(device, apk, package):
        rehearse(device, package)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError, ET.ParseError) as error:
        # adb and XML failures can contain a hierarchy or package dump. Only print known, local diagnostics.
        safe = str(error) if isinstance(error, (ValueError, RuntimeError)) and not str(error).startswith("adb failed") else ""
        sys.exit(safe or "The packaged app rehearsal could not complete an Android SDK or UI operation.")
