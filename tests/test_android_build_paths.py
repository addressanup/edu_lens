"""Inspect embedded native build locations using synthetic APKs and private test-only account names."""

import os
import zipfile
from pathlib import Path

import pytest

from scripts import android_build_paths as paths


def apk(tmp_path, entries):
    target = tmp_path / "PRIVATE-VALUE.apk"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, contents in entries.items():
            archive.writestr(name, contents)
    return target


def rejected(archive):
    with pytest.raises(ValueError) as error:
        paths.verify_native_paths(archive)
    assert str(error.value) == "Could not verify that packaged native libraries are free of private build paths."
    assert error.value.__suppress_context__


@pytest.mark.parametrize("location", [
    b"/Users/PRIVATE-VALUE/.gradle/caches/9.0.0/transforms/abcdef/transformed/react/header.h",
    b"/home/PRIVATE-VALUE/work/app/native/source.cpp",
    b"/Users/PRIVATE-VALUE/One Project/engine.cpp",
    b"C:\\Users\\PRIVATE-VALUE\\.gradle\\caches\\8.13\\transforms\\hash\\header.h",
    rb"C:\\Users\\PRIVATE-VALUE\\Source\\main.cpp",
    b"d:/uSeRs/PRIVATE-VALUE/work/lib.c",
    b"file:///home/PRIVATE-VALUE/Source/test.cpp",
    b"/opt/build farm/PRIVATE-VALUE/gradle/caches/8.12/transforms/hash/include/file.h",
    b"/root/.gradle/caches/modules-2/files-2.1/dependency/x.cc",
    b"/srv/buildenv/PRIVATE-VALUE/gradle/caches/transforms-4/transformed/header.h",
    b"E:\\Build\\PRIVATE-VALUE\\.gradle\\caches\\modules-2\\files-2.1\\artifact",
    b"/home/runner/work/example/edu_lens/mobile/android/src.cpp",
    b"/tmp/build/source/mobile/modules/edulens-glasses/android/example.cpp",
])
def test_private_compiler_locations_are_rejected(tmp_path, location):
    rejected(apk(tmp_path, {"lib/arm64-v8a/libone.so": b"ELF\x00__FILE__ = " + location + b"\x00"}))


@pytest.mark.parametrize("location", [
    b"gradle-cache/caches/9.0.0/transforms/blah/transformed/header.h",
    b"mobile/modules/edulens-glasses/android/Main.cpp",
    b"./edu_lens/mobile/modules/edulens-glasses/android/Main.cpp",
    b"path/.gradle/caches/modules-2/files-2.1/header",
    b"../mobile/.gradle/caches/8.4/transforms/hash",
    b"~/src/.gradle/caches/x.h",
    b"https://example.invalid/Users/profile/photo",
    b"https://cdn.invalid/deps/.gradle/caches/file",
    b"/usr/include/android/log.h",
    b"/system/lib64/libc.so",
    b"/home/runner/work/react-native/react-native/ReactCommon/runtime/foo.cpp",
    b"/Users/<account>/build/foo.cpp",
    b"assets/home/example/settings",
    "dépôt/home/example/settings".encode(),
])
def test_relative_paths_android_paths_and_upstream_runner_locations_are_allowed(tmp_path, location):
    assert paths.verify_native_paths(apk(tmp_path, {"lib/x86_64/libdep.so": location})) is None


def test_exact_checkout_and_nonstandard_home_roots(tmp_path, monkeypatch):
    checkout, home = tmp_path / "checkout", tmp_path / "operator-home"
    monkeypatch.setattr(paths, "__file__", str(checkout / "scripts/android_build_paths.py"))
    monkeypatch.setattr(paths.Path, "home", lambda: home)
    for root in (checkout, home):
        location = os.fsencode(root / "source" / "native.cpp")
        rejected(apk(tmp_path, {"lib/x86/libsample.so": b"\x00" + location + b"\x00"}))
    other = os.fsencode(home.with_name(home.name + "-other") / "normal.cpp")
    assert paths.verify_native_paths(apk(tmp_path, {"lib/x86/libsample.so": other})) is None


def test_checks_each_abi_and_ignores_non_native_assets(tmp_path):
    location = b"\x00/home/PRIVATE-VALUE/build/header.h"
    entries = {"assets/notice.txt": location, "classes.dex": location, "assets/fixture.so": location}
    assert paths.verify_native_paths(apk(tmp_path, entries)) is None
    entries.update({"lib/arm64-v8a/liba.so": b"safe", "lib/armeabi-v7a/libb.so": location})
    rejected(apk(tmp_path, entries))


@pytest.mark.parametrize("library", ["libhermestooling.so", "libreactnative.so"])
def test_stock_debug_library_allows_only_its_generic_upstream_builder_location(tmp_path, library):
    member = "lib/x86_64/" + library
    upstream = b"/root/.gradle/caches/8.12/transforms/hash/prefab/include/file.h"
    assert paths.verify_native_paths(apk(tmp_path, {member: upstream})) is None
    for leak in (b"/home/PRIVATE-VALUE/.gradle/caches/8.12/transforms/hash/header.h",
                 b"/srv/private/.gradle/caches/8.12/transforms/hash/header.h",
                 b"/work/edu_lens/mobile/source/file.cpp"):
        rejected(apk(tmp_path, {member: upstream + b"\x00" + leak}))
    rejected(apk(tmp_path, {"lib/x86_64/libother.so": upstream}))


@pytest.mark.parametrize("location,split", [
    (b"/Users/PRIVATE-VALUE/src/file.cpp", 3),
    (rb"C:\Users\PRIVATE-VALUE\src\foo.cpp", 2),
    (b"/opt/PRIVATE-VALUE/build/.gradle/caches/8.13/transforms/hash", 32),
])
def test_matches_starting_in_the_previous_block(tmp_path, location, split):
    contents = b"\x00" * (paths._BLOCK - split) + location + b"\x00"
    rejected(apk(tmp_path, {"lib/arm64-v8a/libexample.so": contents}))


def test_large_members_use_bounded_reads_without_matching_relative_fragments(tmp_path, monkeypatch):
    # Place a relative prefix across the beginning of the retained bytes.
    tail = b"/home/test/ordinary/value"
    contents = b"A" * (paths._BLOCK - paths._LOOKBACK - 256) + tail + b"A" * (3 * paths._BLOCK)
    file = apk(tmp_path, {"lib/arm64-v8a/libmatching.so": contents, "assets/unrelated.bin": b"A" * paths._BLOCK})
    original = zipfile.ZipExtFile.read
    reads = []

    def read(stream, size=-1):
        assert Path(stream.name).suffix == ".so" and 0 < size <= paths._BLOCK
        reads.append(size)
        return original(stream, size)

    monkeypatch.setattr(zipfile.ZipExtFile, "read", read)
    assert paths.verify_native_paths(file) is None
    assert len(reads) >= 3


def test_unreadable_apks_do_not_expose_input_names(tmp_path):
    missing = tmp_path / "PRIVATE-VALUE.apk"
    rejected(missing)
    missing.write_bytes(b"PRIVATE-VALUE")
    rejected(missing)


def test_unreadable_native_member_fails_the_check(tmp_path):
    broken = tmp_path / "PRIVATE-VALUE.apk"
    with zipfile.ZipFile(broken, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("lib/x86/libsample.so", b"synthetic-library-data")
    broken.write_bytes(broken.read_bytes().replace(b"synthetic-library-data", b"corrupted-library-data"))
    rejected(broken)
