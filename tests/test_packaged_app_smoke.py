from contextlib import contextmanager
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from scripts import android_package
from scripts import packaged_app_smoke as smoke


class Device:
    def __init__(self, existing_user=None):
        self.existing_user = existing_user
        self.calls = []

    def run(self, *args, **_kwargs):
        self.calls.append(args)
        if args[:4] == ("shell", "pm", "list", "users"):
            return "Users:\n\tUserInfo{0:Owner:13} running\n\tUserInfo{10:Other:10}"
        if args[:4] == ("shell", "pm", "list", "packages"):
            assert "-u" in args
            return "package:" + smoke.PACKAGE if args[-2] == self.existing_user else ""
        return "Success"


@pytest.mark.parametrize("lengths", [(48,), (49, 48), (47, 48), (49, 47)])
def test_masked_key_length_is_checked_before_submission(monkeypatch, lengths):
    device = Device()
    screen = smoke.Screen(device)
    key = "12345678" * 6
    values = iter([0, *lengths])

    def wait(label, **options):
        assert label == "Learner key" and options["widget"] == "android.widget.EditText"
        return {"text": "•" * next(values), "bounds": "[0,0][100,80]"}

    monkeypatch.setattr(screen, "wait", wait)
    monkeypatch.setattr(screen, "hide_keyboard", lambda: None)
    if lengths[-1] != len(key):
        with pytest.raises(RuntimeError, match="number of learner key characters") as error:
            screen.fill_learner_key(key)
        assert key not in str(error.value)
    else:
        screen.fill_learner_key(key)
    entered = [args[-1] for args in device.calls if args[:3] == ("shell", "input", "text")]
    assert "".join(entered) == key * len(lengths)
    assert sum(args.count("KEYCODE_DEL") for args in device.calls) == (lengths[0] if len(lengths) > 1 else 0)


@pytest.mark.parametrize("serial", ["", "usb-device", "192.0.2.1:5555"])
def test_refuses_non_emulator_without_running_adb(monkeypatch, serial):
    monkeypatch.setenv("ANDROID_SERIAL", serial)
    monkeypatch.setattr(smoke.Emulator, "run", lambda *_: pytest.fail("Unexpected adb command"))
    with pytest.raises(RuntimeError, match="ANDROID_SERIAL"):
        smoke.Emulator()


@pytest.mark.parametrize("qemu,booted", [("0", "1"), ("1", "0")])
def test_requires_emulator_and_finished_boot(monkeypatch, qemu, booted):
    monkeypatch.setenv("ANDROID_SERIAL", "emulator-5554")
    monkeypatch.setenv("ANDROID_HOME", "/test/sdk")
    monkeypatch.setattr(smoke.Emulator, "run", lambda _self, *args: booted if args[-1] == "sys.boot_completed" else qemu)
    with pytest.raises(RuntimeError, match="finish booting"):
        smoke.Emulator()


@pytest.mark.parametrize("user", ["0", "10"])
def test_refuses_existing_package_and_retained_data_in_any_profile(user):
    device = Device(existing_user=user)
    with pytest.raises(RuntimeError, match="fresh disposable"), smoke.fresh_install(device, "test.apk"):
        pytest.fail("Existing package was accepted")
    assert not any(call[0] in {"install", "uninstall"} for call in device.calls)


def test_removes_its_own_installation_after_failure():
    device = Device()
    with pytest.raises(AssertionError, match="fixture failed"), smoke.fresh_install(device, "test.apk"):
        raise AssertionError("fixture failed")
    assert ("install", "test.apk") in device.calls
    assert device.calls[-1] == ("uninstall", smoke.PACKAGE)


def test_rejects_wrong_application_id(tmp_path, monkeypatch):
    apk = tmp_path / "wrong.apk"
    apk.touch()
    monkeypatch.setattr(android_package, "sdk_tool", lambda _: "aapt2")
    monkeypatch.setattr(smoke.subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="package: name='another.app'"))
    with pytest.raises(ValueError, match="application ID"):
        smoke.verify_apk(apk)


def test_ui_targets_only_usable_controls_in_the_companion():
    root = ET.Element("hierarchy")
    options = {"enabled": "true", "bounds": "[0,1][100,90]", "content-desc": "SEND", "package": smoke.PACKAGE}
    for change in [{"package": "other.app"}, {"enabled": "false"}, {"bounds": "[0,0][0,0]"}, {"content-desc": "Resend"}]:
        ET.SubElement(root, "node", options | change)
    assert smoke.find_node(root, "Send", exact=True) is None
    button = ET.SubElement(root, "node", options)
    assert smoke.find_node(root, "Send", exact=True) is button
    assert smoke.bounds(button) == (0, 1, 100, 90)


@pytest.mark.parametrize("state,hide", [("mInputShown=false\nmIsInputViewShown=true", False),
                                        ("mInputShown=true", True), ("isInputViewShown=true", True)])
def test_keyboard_back_action_uses_current_manager_state(state, hide):
    calls = []

    def run(*args):
        calls.append(args)
        return state

    smoke.Screen(SimpleNamespace(run=run)).hide_keyboard()
    assert "| grep" in calls[0][1]
    assert (("shell", "input", "keyevent", "KEYCODE_BACK") in calls) == hide


@pytest.mark.parametrize("declares,grant,valid", [(True, "", True), (True, "false", True), (True, "true", False), (False, "", False)])
def test_microphone_must_be_declared_and_denied(declares, grant, valid):
    details = f"    {smoke.MICROPHONE}\n" if declares else ""
    if grant:
        details += f"    {smoke.MICROPHONE}: granted={grant}, flags=[]"
    emulator = SimpleNamespace(run=lambda *_: details)
    if valid:
        smoke.verify_microphone_denied(emulator)
    else:
        with pytest.raises(RuntimeError, match="microphone"):
            smoke.verify_microphone_denied(emulator)


@pytest.mark.parametrize("expected", [smoke.PACKAGE, smoke.PHONE_PACKAGE])
def test_smoke_uses_an_isolated_server(tmp_path, monkeypatch, expected):
    @contextmanager
    def server(**env):
        assert env == {"application": "scripts.phone_fixture:app", "OPENAI_API_KEY": "",
                       "EDULENS_REALTIME_MODEL": "", "PYTHON_DOTENV_DISABLED": "1",
                       "EDULENS_RECORD_DB": "", "EDULENS_RECORD_KEY_HASHES": ""}
        yield "127.0.0.1:44444"

    @contextmanager
    def reverse(port, address):
        assert port == 8000 and address == "127.0.0.1:44444"
        yield

    device = Device()
    device.reverse = reverse
    apk = tmp_path / "companion.apk"
    flags = ["--phone-only"] if expected == smoke.PHONE_PACKAGE else []
    monkeypatch.setattr(smoke.sys, "argv", ["smoke", "--apk", str(apk), *flags])
    monkeypatch.setattr(smoke, "local_server", server)
    monkeypatch.setattr(smoke, "Emulator", lambda: device)
    monkeypatch.setattr(smoke, "packaged_version", lambda path, package: inspected.append((path, package)))
    monkeypatch.setattr(smoke, "verify_build_contents", lambda path: inspected.append(("catalog", path)))
    monkeypatch.setattr(smoke, "exercise", lambda _emulator, _host, package: exercised.append(package))
    inspected, exercised = [], []
    smoke.main()
    assert inspected == [(apk, expected), ("catalog", apk)]
    assert exercised == [expected]
    assert device.calls[-1] == ("uninstall", expected)


def test_phone_launch_and_ui_ignore_the_companion(monkeypatch):
    device = Device()
    screen = smoke.Screen(device, smoke.PHONE_PACKAGE)
    screen.launch()
    assert device.calls[-1][-1] == f"{smoke.PHONE_PACKAGE}/.MainActivity"
    root = ET.Element("hierarchy")
    attrs = {"text": "Open", "bounds": "[1,5][80,120]", "enabled": "true"}
    ET.SubElement(root, "node", attrs | {"package": smoke.PACKAGE})
    phone = ET.SubElement(root, "node", attrs | {"package": smoke.PHONE_PACKAGE})
    monkeypatch.setattr(screen, "snapshot", lambda: root)
    assert screen.wait("Open", timeout=1) is phone


def test_only_the_expected_same_time_export_passes():
    from scripts.packaged_history import check_export, pair
    latest, selected = pair()
    assert latest["started"] == selected["started"]
    assert latest["lessonId"] < selected["lessonId"]
    check_export(selected | {"flagged": True}, selected)
    for wrong in (latest | {"flagged": True}, selected | {"flagged": False}, selected | {"seconds": 9, "flagged": True}):
        with pytest.raises(RuntimeError, match="exported report"):
            check_export(wrong, selected)


def test_server_comparison_checks_both_ids_and_flags(monkeypatch):
    from scripts import packaged_history as history

    latest, selected = history.pair()
    state = {"entries": [latest, selected], "flagged": [selected["lessonId"]], "removed": []}
    monkeypatch.setattr(history, "sync", lambda _: (state, {}))
    history.check_server(None, [latest, selected], flagged=[selected["lessonId"]])
    with pytest.raises(RuntimeError, match="marked"):
        history.check_server(None, [latest, selected], flagged=[latest["lessonId"]])
    with pytest.raises(RuntimeError, match="wrong lesson"):
        history.check_server(None, [latest], removed=[selected["lessonId"]])


@pytest.mark.parametrize("namespace", ["com.android.permissioncontroller", "com.google.android.permissioncontroller"])
def test_permission_prompt_must_be_a_real_android_dialog(namespace):
    root = ET.Element("hierarchy")
    button = "permission_deny_button"
    package = "com.google.android.permissioncontroller"
    attrs = {"resource-id": f"{namespace}:id/{button}", "package": package, "enabled": "true", "clickable": "true",
             "bounds": "[2,4][52,64]"}
    for override in ({"package": smoke.PACKAGE}, {"clickable": "false"}, {"enabled": "false"},
                     {"resource-id": f"{package}:id/unrelated_button"}, {"resource-id": f"{smoke.PACKAGE}:id/{button}"}):
        ET.SubElement(root, "node", attrs | override)
    assert smoke.permission_control(root, button) is None
    allow = ET.SubElement(root, "node", attrs)
    assert smoke.permission_control(root, button) == allow
    repeated = "permission_deny_and_dont_ask_again_button"
    allow.set("resource-id", f"{namespace}:id/{repeated}")
    assert smoke.permission_control(root, button) is None
    assert smoke.permission_control(root, button, repeated) is allow


@pytest.mark.parametrize("old_scale,old_rotation", [("null", "free"), ("1.15", "lock 3")])
def test_restores_font_and_orientation_even_when_a_check_fails(old_scale, old_rotation):
    calls = []

    def run(*args):
        calls.append(args)
        return old_scale if args[-1] == "font_scale" else old_rotation

    with pytest.raises(ValueError, match="fixture"), smoke.presentation(SimpleNamespace(run=run)):
        raise ValueError("fixture")
    assert calls[-1] == ("shell", "wm", "user-rotation", *old_rotation.split())
    if old_scale == "null":
        assert calls[-2] == ("shell", "settings", "delete", "system", "font_scale")
    else:
        assert calls[-2] == ("shell", "settings", "put", "system", "font_scale", old_scale)


def test_unknown_rotation_does_not_change_device_settings():
    calls = []

    def run(*args):
        calls.append(args)
        return "unknown"

    with pytest.raises(RuntimeError, match="display settings"), smoke.presentation(SimpleNamespace(run=run)):
        pytest.fail("Unexpected display change")
    assert len(calls) == 2


def test_landscape_check_requires_draft_and_camera_in_the_same_window():
    root = ET.Element("hierarchy", rotation="0")
    attrs = {"package": smoke.PACKAGE, "enabled": "true", "bounds": "[1,2][200,100]"}
    draft = ET.SubElement(root, "node", attrs | {"text": "my turn", "class": "android.widget.EditText"})
    assert smoke.rotated_draft(root) is None
    root.set("rotation", "1")
    assert smoke.rotated_draft(root) is None
    ET.SubElement(root, "node", attrs | {"content-desc": "Live worksheet camera preview"})
    assert smoke.rotated_draft(root) is draft


@pytest.mark.parametrize("counts,stalled", [([4, 4, 4], True), ([4, 5, 5], True), ([4, 5, 6], False)])
def test_rotation_requires_two_new_decoded_images(monkeypatch, counts, stalled):
    from io import BytesIO

    def health(url, **kwargs):
        assert url == "http://127.0.0.1:1234/health"
        return BytesIO(b'{"frames":%d}' % counts.pop(0))

    clock = iter([0, 0.1, 0.7, 1.5])
    monkeypatch.setattr(smoke, "urlopen", health)
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(clock))
    if stalled:
        with pytest.raises(RuntimeError, match="camera frames"):
            smoke.require_new_frames("127.0.0.1:1234", timeout=1)
    else:
        smoke.require_new_frames("127.0.0.1:1234", timeout=1)


def test_phone_fixture_only_counts_valid_images_and_restores_the_decoder():
    from io import BytesIO

    from fastapi.testclient import TestClient
    from PIL import Image

    from scripts.phone_fixture import app, glasses

    original = glasses.LiveView
    image = BytesIO()
    Image.new("RGB", (64, 48)).save(image, format="JPEG")
    with TestClient(app) as client:
        view = glasses.LiveView("phone_stand")
        with pytest.raises(ValueError):
            view.ingest(b"truncated")
        assert client.get("/health").json() == {"frames": 0}
        view.ingest(image.getvalue())
        assert client.get("/health").json() == {"frames": 1}
    assert glasses.LiveView is original


def test_missing_native_bridge_cannot_pass_the_initial_screen_check(monkeypatch):
    root = ET.Element("hierarchy")
    ET.SubElement(root, "node", {"package": smoke.PACKAGE, "enabled": "true", "bounds": "[1,2][200,100]",
                                "text": "Open the Android companion build on the paired phone"})
    screen = smoke.Screen(SimpleNamespace())
    monkeypatch.setattr(screen, "snapshot", lambda: root)
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    clock = iter([0, 0.5, 1.5])
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(clock))
    with pytest.raises(RuntimeError, match="both lesson modes"):
        screen.wait("both lesson modes stream video", timeout=1)


@pytest.mark.parametrize("package", [smoke.PACKAGE, smoke.PHONE_PACKAGE])
@pytest.mark.parametrize("omit", [None, "For adult rehearsal only", "local EduLens server",
                                  "selected page images", "independent practice locally", "What gets saved",
                                  "Export creates a separate file", "If something looks wrong"])
def test_both_apps_explain_scope_data_use_and_controls_before_launch(package, omit):
    notice = ("For adult rehearsal only. Both lesson modes stream video to the local EduLens server. "
              "Guided questions and selected page images go to OpenAI. EduLens checks independent practice locally.")
    opened = []
    seen = []

    def wait(text, **options):
        seen.append(text)
        if omit == text:
            raise RuntimeError("Missing guidance")
        if text in ("both lesson modes stream video", "This phone streams worksheet video"):
            return {"content-desc": notice.replace(omit, "") if omit else notice}
        return text

    screen = SimpleNamespace(wait=wait, tap=opened.append)
    if omit:
        with pytest.raises(RuntimeError):
            smoke.check_notice(screen, package)
    else:
        smoke.check_notice(screen, package)
        assert opened == ["Lesson controls and privacy", "Hide lesson controls and privacy"]
        assert seen[-1] == "Lesson controls and privacy"
        assert "Stopping a lesson" in seen
        assert seen.index("Hide lesson controls and privacy") < seen.index("Stopping a lesson")
    assert "Start phone-stand lesson" not in opened


@pytest.mark.parametrize(("failure", "checkpoint"), [
    ("This phone streams worksheet video", "notice-disclosure"),
    ("Lesson controls and privacy", "notice-open"),
    ("Hide lesson controls and privacy", "notice-open"),
    ("Stopping a lesson", "notice-guidance"),
    ("If something looks wrong", "notice-guidance"),
    ("close", "notice-close"),
    ("closed", "notice-close"),
])
def test_unconfirmed_privacy_controls_stop_before_camera_with_fixed_diagnostics(failure, checkpoint):
    disclosure = ("For adult rehearsal only. This phone streams worksheet video to the local EduLens server. "
                  "Guided questions and selected page images go to OpenAI. EduLens checks independent practice locally.")
    taps, requests = [], []

    def wait(text, **options):
        if text == "Hide lesson controls and privacy":
            if "Stopping a lesson" not in requests:
                # No retry tap or swipe while the control might still be collapsed.
                assert options == {"exact": True} and taps == ["Lesson controls and privacy"]
            else:
                assert options == {"exact": True, "scroll": "up"}
                text = "close"
        if text == "Lesson controls and privacy" and taps:
            text = "closed"
        requests.append(text)
        if text == failure:
            raise RuntimeError("adb failed with private screen details")
        if text == "This phone streams worksheet video":
            return {"text": disclosure}
        return text

    with pytest.raises(smoke.NoticeFailure) as caught:
        smoke.check_notice(SimpleNamespace(wait=wait, tap=taps.append), smoke.PHONE_PACKAGE)
    assert caught.value.stage == checkpoint and "private" not in str(caught.value)
    assert requests[-1] == failure
    if checkpoint == "notice-open":
        assert len(taps) <= 1 and "Stopping a lesson" not in requests
    assert "Start phone-stand lesson" not in requests
