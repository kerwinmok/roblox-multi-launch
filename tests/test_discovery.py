"""Unit tests for Roblox and Chrome install discovery helpers."""

import os
from pathlib import Path

import pytest

from roblox_multi_launcher.discovery import (
    extract_app_id_from_manifest,
    find_chrome_exe,
    find_win32_roblox_exe,
    parse_appx_json,
)
from roblox_multi_launcher.errors import InvalidPathError


def test_find_win32_roblox_exe_picks_newest_non_empty_version(tmp_path: Path) -> None:
    versions = tmp_path / "Versions"
    old_dir = versions / "version-old"
    new_dir = versions / "version-new"
    empty_dir = versions / "version-empty"
    old_dir.mkdir(parents=True)
    new_dir.mkdir(parents=True)
    empty_dir.mkdir(parents=True)

    old_exe = old_dir / "RobloxPlayerBeta.exe"
    new_exe = new_dir / "RobloxPlayerBeta.exe"
    old_exe.write_bytes(b"old")
    new_exe.write_bytes(b"new")
    os.utime(old_exe, (1000, 1000))
    os.utime(new_exe, (2000, 2000))

    found = find_win32_roblox_exe(search_roots=[versions])
    assert found == str(new_exe)


def test_find_win32_roblox_exe_custom_path_and_error(tmp_path: Path) -> None:
    custom = tmp_path / "RobloxPlayerBeta.exe"
    custom.write_bytes(b"exe")
    assert find_win32_roblox_exe(custom_path=str(custom)) == str(custom)

    with pytest.raises(InvalidPathError):
        find_win32_roblox_exe(custom_path=str(tmp_path / "missing.exe"))


def test_parse_appx_json_handles_object_list_and_empty() -> None:
    assert parse_appx_json("") == []
    assert parse_appx_json("not json") == []

    single = '{"Name":"ROBLOXCORPORATION.ROBLOX","PackageFamilyName":"ROBLOXCORPORATION.ROBLOX_abc"}'
    assert len(parse_appx_json(single)) == 1

    multiple = '[{"Name":"One"},{"Name":"Two"}]'
    assert [item["Name"] for item in parse_appx_json(multiple)] == ["One", "Two"]


def test_extract_app_id_from_manifest() -> None:
    manifest = """<?xml version="1.0" encoding="utf-8"?>
    <Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">
      <Applications>
        <Application Id="RobloxApp" Executable="Windows10Universal.exe" />
      </Applications>
    </Package>
    """
    assert extract_app_id_from_manifest(manifest) == "RobloxApp"
    assert extract_app_id_from_manifest("<broken") == "App"
    assert extract_app_id_from_manifest("<Package />") == "App"


def test_find_chrome_exe_candidates_and_custom_path(tmp_path: Path) -> None:
    missing = tmp_path / "none" / "chrome.exe"
    real = tmp_path / "chrome.exe"
    real.write_bytes(b"chrome")

    assert find_chrome_exe(search_paths=[missing, real]) == str(real)
    assert find_chrome_exe(search_paths=[missing]) is None
    assert find_chrome_exe(custom_path=str(real)) == str(real)

    with pytest.raises(InvalidPathError):
        find_chrome_exe(custom_path=str(missing))
