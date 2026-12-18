"""Auto-discovery for Microsoft Store Roblox, Win32 Roblox Player, and Chrome."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .errors import InvalidPathError
from .models import InstallReport

KNOWN_UWP_AUMID = "ROBLOXCORPORATION.ROBLOX_55nm5eh3cm0pr!App"


def _win32_roblox_search_roots() -> list[Path]:
    roots: list[Path] = []
    for env_var in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(env_var)
        if base:
            roots.append(Path(base) / "Roblox" / "Versions")
    return roots


def find_win32_roblox_exe(
    custom_path: str | None = None,
    search_roots: list[Path] | None = None,
) -> str | None:
    """Locate the newest installed Win32 RobloxPlayerBeta.exe."""
    if custom_path:
        path = Path(custom_path).expanduser()
        if not path.is_file():
            raise InvalidPathError(
                f"custom roblox executable not found: {path}",
                hint="verify the path points to an existing RobloxPlayerBeta.exe",
            )
        return str(path)

    roots = search_roots if search_roots is not None else _win32_roblox_search_roots()
    candidates: list[tuple[float, Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            exe = entry / "RobloxPlayerBeta.exe"
            if exe.is_file():
                try:
                    mtime = exe.stat().st_mtime
                except OSError:
                    continue
                candidates.append((mtime, exe))

    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return str(candidates[0][1])


def parse_appx_json(raw: str) -> list[dict]:
    """Parse ConvertTo-Json output from Get-AppxPackage (handles single object or list)."""
    text = raw.strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    return []


def extract_app_id_from_manifest(xml_text: str) -> str:
    """Extract the first Application Id attribute from an AppxManifest.xml string."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return "App"
    for elem in root.iter():
        tag = elem.tag.split("}", 1)[-1]
        if tag == "Application":
            app_id = elem.attrib.get("Id")
            if app_id:
                return app_id
    return "App"


def find_uwp_roblox(custom_aumid: str | None = None) -> tuple[str | None, str | None]:
    """Return (aumid, install_dir) for Microsoft Store Roblox, if installed."""
    if custom_aumid:
        return custom_aumid.strip(), None
    if sys.platform != "win32":
        return None, None

    ps_cmd = (
        "Get-AppxPackage -Name '*ROBLOX*' "
        "| Select-Object Name, PackageFamilyName, InstallLocation, Version "
        "| ConvertTo-Json -Compress"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=creationflags,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None

    if result.returncode != 0:
        return None, None

    packages = parse_appx_json(result.stdout)
    if not packages:
        return None, None

    pkg = packages[0]
    family = pkg.get("PackageFamilyName")
    install_dir = pkg.get("InstallLocation") or None
    if not family:
        return None, install_dir

    app_id = "App"
    if install_dir:
        manifest_path = Path(install_dir) / "AppxManifest.xml"
        if manifest_path.is_file():
            try:
                app_id = extract_app_id_from_manifest(
                    manifest_path.read_text(encoding="utf-8", errors="ignore")
                )
            except OSError:
                pass

    return f"{family}!{app_id}", install_dir


def _chrome_registry_path() -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "")
                if value and Path(value).is_file():
                    return value
        except OSError:
            continue
    return None


def _default_chrome_candidates() -> list[Path]:
    paths: list[Path] = []
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env_var)
        if base:
            paths.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    return paths


def find_chrome_exe(
    custom_path: str | None = None,
    search_paths: list[Path] | None = None,
) -> str | None:
    """Locate Google Chrome executable."""
    if custom_path:
        path = Path(custom_path).expanduser()
        if not path.is_file():
            raise InvalidPathError(
                f"custom chrome executable not found: {path}",
                hint="verify the path points to an existing chrome.exe",
            )
        return str(path)

    if search_paths is None:
        reg_path = _chrome_registry_path()
        if reg_path:
            return reg_path
        candidates = _default_chrome_candidates()
    else:
        candidates = search_paths

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def run_install_report() -> InstallReport:
    """Inspect the local machine for Microsoft Store Roblox, Win32 Roblox, and Chrome."""
    warnings: list[str] = []
    if sys.platform != "win32":
        warnings.append(
            "running outside windows — discovery and launching require windows 10/11"
        )
        return InstallReport(warnings=warnings)

    uwp_aumid, uwp_dir = find_uwp_roblox()
    win32_exe = find_win32_roblox_exe()
    chrome_exe = find_chrome_exe()

    if not uwp_aumid:
        warnings.append(
            "microsoft store roblox (slot-a) not detected — install roblox from the microsoft store app"
        )
    if not win32_exe:
        warnings.append(
            "win32 roblox player not detected — install it by pressing play on roblox.com once"
        )
    if not chrome_exe:
        warnings.append(
            "google chrome (slot-b) not detected — install chrome or set a custom browser path"
        )

    return InstallReport(
        uwp_available=bool(uwp_aumid),
        uwp_aumid=uwp_aumid,
        uwp_install_dir=uwp_dir,
        win32_available=bool(win32_exe),
        win32_exe=win32_exe,
        chrome_available=bool(chrome_exe),
        chrome_exe=chrome_exe,
        warnings=warnings,
    )
