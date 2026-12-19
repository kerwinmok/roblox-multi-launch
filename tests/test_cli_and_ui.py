"""Unit tests for CLI commands, backend process classifiers, tray, and UI helpers."""

import json
from pathlib import Path

from roblox_multi_launcher import cli, tray, ui
from roblox_multi_launcher.backends import is_roblox_process
from roblox_multi_launcher.config import SlotStore
from roblox_multi_launcher.manager import SessionManager
from roblox_multi_launcher.models import (
    InstallReport,
    ProcessInfo,
    SessionState,
    SessionStatus,
    SlotConfig,
    SlotKind,
)
from roblox_multi_launcher.win32_handles import HandleCloseReport
from roblox_multi_launcher.win32_mutex import SingletonGuard


class _StubMutexAPI:
    def __init__(self) -> None:
        self._h = 1

    def create_mutex(self, name: str, initial_owner: bool) -> tuple[int | None, int]:
        val = self._h
        self._h += 1
        return val, 0

    def close_handle(self, handle: int) -> bool:
        return True


class _StubBackend:
    def __init__(self) -> None:
        self.alive: dict[int, ProcessInfo] = {}

    def is_supported_platform(self) -> bool:
        return True

    def list_roblox_processes(self) -> list[ProcessInfo]:
        return [p for p in self.alive.values() if p.slot_hint in ("uwp", "win32")]

    def is_pid_alive(self, pid: int) -> bool:
        return pid in self.alive

    def terminate_pid(self, pid: int, timeout: float = 3.0) -> bool:
        self.alive.pop(pid, None)
        return True

    def launch_uwp(self, aumid: str) -> list[int]:
        self.alive[101] = ProcessInfo(pid=101, name="Windows10Universal.exe", slot_hint="uwp")
        return [101]

    def launch_chrome_web(self, chrome_exe: str, url: str, profile_dir: Path | None) -> int:
        self.alive[202] = ProcessInfo(pid=202, name="chrome.exe")
        return 202

    def launch_win32_app(self, roblox_exe: str) -> int:
        self.alive[303] = ProcessInfo(pid=303, name="RobloxPlayerBeta.exe", slot_hint="win32")
        return 303

    def launch_win32_uri(self, uri: str) -> None:
        return None


def _stub_manager(tmp_path: Path) -> SessionManager:
    store = SlotStore(config_path=tmp_path / "slots.json", data_dir=tmp_path / "data")
    guard = SingletonGuard(api=_StubMutexAPI(), register_atexit=False)
    return SessionManager(
        store=store,
        backend=_StubBackend(),
        guard=guard,
        handle_closer=lambda pids: HandleCloseReport(closed_count=len(pids)),
        find_uwp=lambda custom: ("ROBLOXCORPORATION.ROBLOX!App", None),
        find_chrome=lambda custom: r"C:\Chrome\chrome.exe",
        find_win32=lambda custom: r"C:\Roblox\RobloxPlayerBeta.exe",
        install_reporter=lambda: InstallReport(
            uwp_available=True,
            uwp_aumid="ROBLOXCORPORATION.ROBLOX!App",
            win32_available=True,
            win32_exe=r"C:\Roblox\RobloxPlayerBeta.exe",
            chrome_available=True,
            chrome_exe=r"C:\Chrome\chrome.exe",
        ),
    )


def test_cli_ps_and_json(tmp_path: Path, capsys) -> None:
    mgr = _stub_manager(tmp_path)
    assert cli.main(["ps"], manager=mgr) == 0
    out = capsys.readouterr().out
    assert "slot-a" in out and "slot-b" in out

    assert cli.main(["ps", "--json"], manager=mgr) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [s["id"] for s in payload["slots"]] == ["slot-a", "slot-b"]


def test_cli_slot_lifecycle_and_launch_stop(tmp_path: Path, capsys) -> None:
    mgr = _stub_manager(tmp_path)

    assert cli.main(["slot", "list"], manager=mgr) == 0
    assert "slot-a" in capsys.readouterr().out

    assert (
        cli.main(
            ["slot", "add", "slot-c", "--kind", "win32_app", "--name", "Alt Player"],
            manager=mgr,
        )
        == 0
    )
    capsys.readouterr()

    assert cli.main(["launch", "slot-a"], manager=mgr) == 0
    assert cli.main(["launch", "slot-b"], manager=mgr) == 0
    assert cli.main(["stop", "slot-a"], manager=mgr) == 0
    assert cli.main(["stop", "--all"], manager=mgr) == 0
    assert cli.main(["unlock"], manager=mgr) == 0
    assert cli.main(["doctor"], manager=mgr) == 0
    assert cli.main(["slot", "remove", "slot-c"], manager=mgr) == 0
    capsys.readouterr()


def test_cli_returns_nonzero_for_missing_slot(tmp_path: Path, capsys) -> None:
    mgr = _stub_manager(tmp_path)
    assert cli.main(["launch", "nope"], manager=mgr) == 1
    err = capsys.readouterr().err
    assert "not found" in err


def test_is_roblox_process_classifiers() -> None:
    assert is_roblox_process("RobloxPlayerBeta.exe", r"C:\Roblox\RobloxPlayerBeta.exe") is True
    assert is_roblox_process("Windows10Universal.exe", r"C:\WindowsApps\ROBLOX\Windows10Universal.exe") is True
    # Empty exe path fallback when AppContainer hides path.
    assert is_roblox_process("Windows10Universal.exe", "") is True
    assert is_roblox_process("Windows10Universal.exe", r"C:\WindowsApps\Microsoft.Other\app.exe") is False
    assert is_roblox_process("notepad.exe", r"C:\Windows\System32\notepad.exe") is False


def test_ui_formatting_and_tray_availability() -> None:
    assert ui.format_uptime(None) == "-"
    assert ui.format_uptime(45) == "45s"
    assert ui.format_uptime(125) == "2m 05s"
    assert ui.format_uptime(3720) == "1h 02m"

    state = SessionState(
        slot=SlotConfig(id="slot-a", name="Microsoft Store (UWP)", kind=SlotKind.UWP),
        status=SessionStatus.RUNNING,
        roblox_pid=999,
    )
    row = ui.format_slot_row(state)
    assert row[:5] == ("slot-a", "Microsoft Store (UWP)", "uwp", "running", "999")
    assert isinstance(tray.is_tray_available(), bool)
