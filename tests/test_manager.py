"""Unit tests for SessionManager lifecycle, correlation, and error handling."""

from pathlib import Path

import pytest

from roblox_multi_launcher.config import SlotStore
from roblox_multi_launcher.errors import NotInstalledError, SlotAlreadyRunningError
from roblox_multi_launcher.manager import SessionManager
from roblox_multi_launcher.models import ProcessInfo, SessionStatus
from roblox_multi_launcher.win32_handles import HandleCloseReport
from roblox_multi_launcher.win32_mutex import ERROR_INVALID_HANDLE, SingletonGuard


class FakeMutexAPI:
    def __init__(self, fail_event_once: bool = False) -> None:
        self.fail_event_once = fail_event_once
        self._next = 10

    def create_mutex(self, name: str, initial_owner: bool) -> tuple[int | None, int]:
        if name == "ROBLOX_singletonEvent" and self.fail_event_once:
            self.fail_event_once = False
            return None, ERROR_INVALID_HANDLE
        handle = self._next
        self._next += 1
        return handle, 0

    def close_handle(self, handle: int) -> bool:
        return True


class FakeBackend:
    def __init__(self) -> None:
        self.alive: dict[int, ProcessInfo] = {}
        self.terminated: list[int] = []
        self.chrome_launches: list[tuple[str, str, Path | None]] = []
        self.uwp_launches: list[str] = []

    def is_supported_platform(self) -> bool:
        return True

    def list_roblox_processes(self) -> list[ProcessInfo]:
        return [
            proc
            for proc in self.alive.values()
            if proc.slot_hint in ("uwp", "win32")
        ]

    def is_pid_alive(self, pid: int) -> bool:
        return pid in self.alive

    def terminate_pid(self, pid: int, timeout: float = 3.0) -> bool:
        self.terminated.append(pid)
        self.alive.pop(pid, None)
        return True

    def launch_uwp(self, aumid: str) -> list[int]:
        self.uwp_launches.append(aumid)
        pid = 1001
        self.alive[pid] = ProcessInfo(
            pid=pid,
            name="Windows10Universal.exe",
            exe=r"C:\Program Files\WindowsApps\ROBLOXCORPORATION.ROBLOX\Windows10Universal.exe",
            started_at=100.0,
            slot_hint="uwp",
        )
        return [pid]

    def launch_chrome_web(
        self,
        chrome_exe: str,
        url: str,
        profile_dir: Path | None,
    ) -> int:
        self.chrome_launches.append((chrome_exe, url, profile_dir))
        pid = 2001
        self.alive[pid] = ProcessInfo(
            pid=pid,
            name="chrome.exe",
            exe=chrome_exe,
            started_at=110.0,
            slot_hint=None,
        )
        return pid

    def launch_win32_app(self, roblox_exe: str) -> int:
        pid = 3001
        self.alive[pid] = ProcessInfo(
            pid=pid,
            name="RobloxPlayerBeta.exe",
            exe=roblox_exe,
            started_at=120.0,
            slot_hint="win32",
        )
        return pid

    def launch_win32_uri(self, uri: str) -> None:
        return None


def _make_manager(
    tmp_path: Path,
    *,
    fail_event_once: bool = False,
    uwp_aumid: str | None = "ROBLOXCORPORATION.ROBLOX_test!App",
    chrome_exe: str | None = r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    win32_exe: str | None = r"C:\Roblox\RobloxPlayerBeta.exe",
    closer_calls: list[list[int]] | None = None,
) -> tuple[SessionManager, FakeBackend]:
    store = SlotStore(config_path=tmp_path / "slots.json", data_dir=tmp_path / "data")
    backend = FakeBackend()
    guard = SingletonGuard(api=FakeMutexAPI(fail_event_once=fail_event_once), register_atexit=False)

    def closer(pids: list[int]) -> HandleCloseReport:
        if closer_calls is not None:
            closer_calls.append(list(pids))
        return HandleCloseReport(closed_count=len(pids), closed_details=[f"closed {p}" for p in pids])

    manager = SessionManager(
        store=store,
        backend=backend,
        guard=guard,
        handle_closer=closer,
        find_uwp=lambda custom: (custom or uwp_aumid, None),
        find_chrome=lambda custom: custom or chrome_exe,
        find_win32=lambda custom: custom or win32_exe,
    )
    return manager, backend


def test_launch_slot_a_and_slot_b_simultaneously(tmp_path: Path) -> None:
    mgr, backend = _make_manager(tmp_path)

    state_a = mgr.launch_slot("slot-a")
    state_b = mgr.launch_slot("slot-b")

    assert state_a.status == SessionStatus.RUNNING
    assert state_a.roblox_pid == 1001
    assert state_b.status == SessionStatus.RUNNING
    assert state_b.browser_pid == 2001
    assert mgr.guard.status().active is True
    assert backend.chrome_launches[0][2] == tmp_path / "data" / "profiles" / "slot-b"

    # Launching the same running slot again raises cleanly.
    with pytest.raises(SlotAlreadyRunningError):
        mgr.launch_slot("slot-a")


def test_auto_unlock_retries_guard_when_existing_roblox_holds_event(tmp_path: Path) -> None:
    closer_calls: list[list[int]] = []
    mgr, backend = _make_manager(tmp_path, fail_event_once=True, closer_calls=closer_calls)
    backend.alive[555] = ProcessInfo(
        pid=555,
        name="RobloxPlayerBeta.exe",
        exe=r"C:\Roblox\RobloxPlayerBeta.exe",
        slot_hint="win32",
    )

    state = mgr.launch_slot("slot-b")
    assert state.status == SessionStatus.RUNNING
    assert closer_calls == [[555]]
    assert mgr.guard.status().active is True


def test_refresh_attaches_newly_spawned_win32_player_to_chrome_slot(tmp_path: Path) -> None:
    mgr, backend = _make_manager(tmp_path)
    mgr.launch_slot("slot-b")

    backend.alive[4444] = ProcessInfo(
        pid=4444,
        name="RobloxPlayerBeta.exe",
        exe=r"C:\Roblox\RobloxPlayerBeta.exe",
        started_at=130.0,
        slot_hint="win32",
    )
    sessions = {s.slot.id: s for s in mgr.refresh()}
    assert sessions["slot-b"].roblox_pid == 4444
    assert 4444 in sessions["slot-b"].pids


def test_stop_one_slot_keeps_other_alive_and_stop_all(tmp_path: Path) -> None:
    mgr, backend = _make_manager(tmp_path)
    mgr.launch_slot("slot-a")
    mgr.launch_slot("slot-b")

    stopped_a = mgr.stop_slot("slot-a")
    assert stopped_a.status == SessionStatus.STOPPED
    assert mgr.get_session("slot-b").status == SessionStatus.RUNNING

    stopped = mgr.stop_all()
    assert [s.slot.id for s in stopped] == ["slot-b"]
    assert mgr.get_session("slot-b").status == SessionStatus.STOPPED
    assert 1001 in backend.terminated and 2001 in backend.terminated


def test_external_exit_marks_slot_stopped(tmp_path: Path) -> None:
    mgr, backend = _make_manager(tmp_path)
    mgr.launch_slot("slot-a")
    backend.alive.pop(1001)

    assert mgr.get_session("slot-a").status == SessionStatus.STOPPED


def test_missing_install_sets_error_state(tmp_path: Path) -> None:
    mgr, _ = _make_manager(tmp_path, uwp_aumid=None, chrome_exe=None)

    with pytest.raises(NotInstalledError):
        mgr.launch_slot("slot-a")
    assert mgr.get_session("slot-a").status == SessionStatus.ERROR

    with pytest.raises(NotInstalledError):
        mgr.launch_slot("slot-b")
    assert mgr.get_session("slot-b").status == SessionStatus.ERROR
