"""Process inspection, termination, and launch backends for Windows."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Protocol

import psutil

from .errors import LaunchFailedError, PlatformUnsupportedError, PrivilegeError
from .models import ProcessInfo

WIN32_ROBLOX_EXES = frozenset({"robloxplayerbeta.exe", "robloxplayerlauncher.exe"})
UWP_HOST_EXE = "windows10universal.exe"
ALLOWED_URI_PREFIXES = (
    "roblox-player:",
    "roblox:",
    "https://www.roblox.com/",
    "http://www.roblox.com/",
)


class ProcessBackend(Protocol):
    """Abstraction over OS process inspection, launching, and stopping."""

    def is_supported_platform(self) -> bool: ...

    def list_roblox_processes(self) -> list[ProcessInfo]: ...

    def is_pid_alive(self, pid: int) -> bool: ...

    def terminate_pid(self, pid: int, timeout: float = 3.0) -> bool: ...

    def launch_uwp(self, aumid: str) -> list[int]: ...

    def launch_chrome_web(
        self,
        chrome_exe: str,
        url: str,
        profile_dir: Path | None,
    ) -> int: ...

    def launch_win32_app(self, roblox_exe: str) -> int: ...

    def launch_win32_uri(self, uri: str) -> None: ...


def is_roblox_process(name: str, exe: str) -> bool:
    """Return True if process name/path belongs to Roblox Win32 or Store app."""
    lower_name = (name or "").lower()
    lower_exe = (exe or "").lower()
    if lower_name in WIN32_ROBLOX_EXES:
        return True
    if lower_name == UWP_HOST_EXE and (not lower_exe or "roblox" in lower_exe):
        return True
    return False


def classify_slot_hint(name: str, exe: str) -> str | None:
    lower_name = (name or "").lower()
    lower_exe = (exe or "").lower()
    if lower_name == UWP_HOST_EXE or "windowsapps\\roblox" in lower_exe:
        return "uwp"
    if lower_name in WIN32_ROBLOX_EXES:
        return "win32"
    return None


def validate_roblox_uri(uri: str) -> str:
    cleaned = uri.strip()
    if not cleaned:
        raise LaunchFailedError("target url/uri is empty")
    lower = cleaned.lower()
    if not any(lower.startswith(prefix) for prefix in ALLOWED_URI_PREFIXES):
        raise LaunchFailedError(
            f"unsupported url/uri scheme: {cleaned!r}",
            hint="use roblox-player:, roblox:, or https://www.roblox.com/...",
        )
    return cleaned


class WindowsProcessBackend:
    """Windows 10/11 implementation backed by psutil and subprocess."""

    def __init__(self, uwp_poll_timeout: float = 5.0, poll_interval: float = 0.25) -> None:
        self._uwp_poll_timeout = uwp_poll_timeout
        self._poll_interval = poll_interval

    def is_supported_platform(self) -> bool:
        return sys.platform == "win32"

    def _require_windows(self) -> None:
        if not self.is_supported_platform():
            raise PlatformUnsupportedError(
                "launching roblox requires windows 10/11",
                hint="run this command on windows where roblox is installed",
            )

    def list_roblox_processes(self) -> list[ProcessInfo]:
        results: list[ProcessInfo] = []
        for proc in psutil.process_iter(["pid", "name", "exe", "create_time"]):
            try:
                info = proc.info
                name = info.get("name") or ""
                exe = info.get("exe") or ""
                if not is_roblox_process(name, exe):
                    continue
                results.append(
                    ProcessInfo(
                        pid=int(info["pid"]),
                        name=name,
                        exe=exe,
                        started_at=float(info.get("create_time") or 0.0),
                        slot_hint=classify_slot_hint(name, exe),
                    )
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return results

    def is_pid_alive(self, pid: int) -> bool:
        if pid <= 0 or not psutil.pid_exists(pid):
            return False
        try:
            proc = psutil.Process(pid)
            return proc.status() != psutil.STATUS_ZOMBIE
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return False
        except psutil.AccessDenied:
            return True

    def terminate_pid(self, pid: int, timeout: float = 3.0) -> bool:
        if pid <= 0:
            return True
        try:
            proc = psutil.Process(pid)
        except psutil.NoSuchProcess:
            return True
        except psutil.AccessDenied as exc:
            raise PrivilegeError(
                f"access denied opening pid {pid}",
                hint="try running the launcher as administrator or close the window manually",
            ) from exc

        try:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except psutil.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=timeout)
            return True
        except psutil.NoSuchProcess:
            return True
        except psutil.AccessDenied as exc:
            raise PrivilegeError(
                f"access denied terminating pid {pid}",
                hint="try running the launcher as administrator or close the window manually",
            ) from exc

    def launch_uwp(self, aumid: str) -> list[int]:
        self._require_windows()
        before = {
            proc.pid
            for proc in self.list_roblox_processes()
            if proc.slot_hint == "uwp"
        }
        try:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{aumid}"],
                close_fds=True,
            )
        except OSError as exc:
            raise LaunchFailedError(
                f"failed to launch store roblox ({aumid}): {exc}",
                hint="verify microsoft store roblox is installed and try launching it once manually",
            ) from exc

        deadline = time.monotonic() + self._uwp_poll_timeout
        while time.monotonic() < deadline:
            time.sleep(self._poll_interval)
            current = [
                proc.pid
                for proc in self.list_roblox_processes()
                if proc.slot_hint == "uwp" and proc.pid not in before
            ]
            if current:
                return current
        return []

    def launch_chrome_web(
        self,
        chrome_exe: str,
        url: str,
        profile_dir: Path | None,
    ) -> int:
        self._require_windows()
        if profile_dir is not None:
            try:
                profile_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise LaunchFailedError(
                    f"failed to create chrome profile dir {profile_dir}: {exc}"
                ) from exc

        args = [chrome_exe]
        if profile_dir is not None:
            args.append(f"--user-data-dir={profile_dir}")
        args.extend(["--no-first-run", "--new-window", url])

        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        try:
            proc = subprocess.Popen(
                args,
                close_fds=True,
                creationflags=creationflags,
            )
            return int(proc.pid)
        except OSError as exc:
            raise LaunchFailedError(
                f"failed to launch chrome ({chrome_exe}): {exc}",
                hint="check your chrome path or reinstall google chrome",
            ) from exc

    def launch_win32_app(self, roblox_exe: str) -> int:
        self._require_windows()
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        try:
            proc = subprocess.Popen(
                [roblox_exe, "--app"],
                cwd=str(Path(roblox_exe).parent),
                close_fds=True,
                creationflags=creationflags,
            )
            return int(proc.pid)
        except OSError as exc:
            raise LaunchFailedError(
                f"failed to launch roblox player ({roblox_exe}): {exc}",
                hint="reinstall roblox player from roblox.com or verify the path",
            ) from exc

    def launch_win32_uri(self, uri: str) -> None:
        self._require_windows()
        safe_uri = validate_roblox_uri(uri)
        try:
            os.startfile(safe_uri)  # type: ignore[attr-defined]
        except OSError as exc:
            raise LaunchFailedError(
                f"failed to open uri {safe_uri!r}: {exc}",
                hint="make sure roblox player is registered as the handler for roblox-player://",
            ) from exc
