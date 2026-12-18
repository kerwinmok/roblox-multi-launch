"""Core session manager coordinating slots, processes, and the singleton guard."""

from __future__ import annotations

import time
from collections.abc import Callable

from .backends import ProcessBackend, WindowsProcessBackend, validate_roblox_uri
from .config import SlotStore
from .discovery import (
    find_chrome_exe,
    find_uwp_roblox,
    find_win32_roblox_exe,
    run_install_report,
)
from .errors import (
    LauncherError,
    NotInstalledError,
    PlatformUnsupportedError,
    SlotAlreadyRunningError,
    SlotNotFoundError,
)
from .models import (
    GuardStatus,
    InstallReport,
    ProcessInfo,
    SessionState,
    SessionStatus,
    SlotConfig,
    SlotKind,
)
from .win32_handles import HandleCloseReport, close_roblox_singleton_handles
from .win32_mutex import SingletonGuard

HandleCloser = Callable[[list[int]], HandleCloseReport]
UwpFinder = Callable[[str | None], tuple[str | None, str | None]]
PathFinder = Callable[[str | None], str | None]
InstallReporter = Callable[[], InstallReport]


class SessionManager:
    """Manages isolated Roblox launch slots alongside the Windows singleton guard."""

    def __init__(
        self,
        store: SlotStore | None = None,
        backend: ProcessBackend | None = None,
        guard: SingletonGuard | None = None,
        handle_closer: HandleCloser | None = None,
        find_uwp: UwpFinder | None = None,
        find_win32: PathFinder | None = None,
        find_chrome: PathFinder | None = None,
        install_reporter: InstallReporter | None = None,
    ) -> None:
        self.store = store or SlotStore()
        self.backend: ProcessBackend = backend or WindowsProcessBackend()
        self.guard = guard or SingletonGuard()
        self._handle_closer: HandleCloser = handle_closer or close_roblox_singleton_handles
        self._find_uwp: UwpFinder = find_uwp or find_uwp_roblox
        self._find_win32: PathFinder = find_win32 or find_win32_roblox_exe
        self._find_chrome: PathFinder = find_chrome or find_chrome_exe
        self._install_reporter: InstallReporter = install_reporter or run_install_report

        self._sessions: dict[str, SessionState] = {}
        self._seen_roblox_pids: set[int] = set()
        self._pending_win32_slots: list[str] = []
        self._pending_uwp_slots: list[str] = []
        self._sync_slots_from_store()

    def _sync_slots_from_store(self) -> list[SlotConfig]:
        slots = self.store.load()
        valid_ids = {slot.id for slot in slots}
        for slot in slots:
            if slot.id not in self._sessions:
                self._sessions[slot.id] = SessionState(slot=slot)
            else:
                self._sessions[slot.id].slot = slot
        for existing_id in list(self._sessions.keys()):
            if existing_id not in valid_ids:
                del self._sessions[existing_id]
        return slots

    def _managed_roblox_pids(self) -> set[int]:
        managed: set[int] = set()
        for state in self._sessions.values():
            if state.roblox_pid:
                managed.add(state.roblox_pid)
            managed.update(state.pids)
        return managed

    def ensure_guard(self, auto_unlock_existing: bool = True) -> GuardStatus:
        """Acquire the singleton mutex guard, optionally unlocking existing Win32 clients."""
        if not self.backend.is_supported_platform():
            return GuardStatus(
                active=False,
                held_names=[],
                already_held_by_other=[],
                error="singleton guard requires windows 10/11",
            )

        status = self.guard.acquire()
        if status.active or not status.already_held_by_other or not auto_unlock_existing:
            return status

        win32_pids = [
            proc.pid
            for proc in self.backend.list_roblox_processes()
            if proc.slot_hint == "win32"
        ]
        if not win32_pids:
            return status

        report = self._handle_closer(win32_pids)
        if report.closed_count > 0:
            retry_status = self.guard.acquire()
            return retry_status

        if report.access_denied_pids:
            return GuardStatus(
                active=False,
                held_names=status.held_names,
                already_held_by_other=status.already_held_by_other,
                error=(
                    f"access denied unlocking existing roblox pids {report.access_denied_pids} "
                    "(try running as administrator or close existing roblox first)"
                ),
            )
        return status

    def unlock_existing(self) -> tuple[HandleCloseReport, GuardStatus]:
        """Explicitly close singleton handles on already-running Win32 Roblox processes."""
        if not self.backend.is_supported_platform():
            raise PlatformUnsupportedError(
                "unlocking roblox singleton handles requires windows 10/11",
                hint="run this command on windows where roblox is running",
            )
        win32_pids = [
            proc.pid
            for proc in self.backend.list_roblox_processes()
            if proc.slot_hint == "win32"
        ]
        report = self._handle_closer(win32_pids)
        guard_status = self.guard.acquire()
        return report, guard_status

    def refresh(self) -> list[SessionState]:
        """Reconcile tracked session states with currently alive OS processes."""
        slots = self._sync_slots_from_store()
        live_roblox = self.backend.list_roblox_processes()
        live_by_pid = {proc.pid: proc for proc in live_roblox}

        for state in self._sessions.values():
            if state.status not in (SessionStatus.STARTING, SessionStatus.RUNNING):
                continue

            alive_pids = [pid for pid in state.pids if self.backend.is_pid_alive(pid)]
            if state.browser_pid and not self.backend.is_pid_alive(state.browser_pid):
                state.browser_pid = None
            if state.roblox_pid and not self.backend.is_pid_alive(state.roblox_pid):
                state.roblox_pid = None

            state.pids = alive_pids
            if not alive_pids and state.browser_pid is None and state.roblox_pid is None:
                # Keep a newly launched UWP slot briefly in STARTING while Store spins up.
                if (
                    state.slot.kind == SlotKind.UWP
                    and state.status == SessionStatus.STARTING
                    and state.started_at is not None
                    and (time.time() - state.started_at) < 10.0
                ):
                    continue
                state.status = SessionStatus.STOPPED
                state.started_at = None
                if state.slot.id in self._pending_win32_slots:
                    self._pending_win32_slots.remove(state.slot.id)
                if state.slot.id in self._pending_uwp_slots:
                    self._pending_uwp_slots.remove(state.slot.id)

        managed_pids = self._managed_roblox_pids()
        new_procs = [
            proc
            for proc in live_roblox
            if proc.pid not in managed_pids and proc.pid not in self._seen_roblox_pids
        ]

        for proc in new_procs:
            attached = False
            if proc.slot_hint == "uwp":
                attached = self._attach_pending(self._pending_uwp_slots, proc, live_by_pid)
            elif proc.slot_hint == "win32":
                attached = self._attach_pending(self._pending_win32_slots, proc, live_by_pid)
                if not attached:
                    attached = self._attach_to_web_slot_without_roblox(proc)
            if attached:
                self._seen_roblox_pids.add(proc.pid)

        return [self._sessions[slot.id] for slot in slots]

    def _attach_pending(
        self,
        pending_queue: list[str],
        proc: ProcessInfo,
        live_by_pid: dict[int, ProcessInfo],
    ) -> bool:
        while pending_queue:
            slot_id = pending_queue[0]
            state = self._sessions.get(slot_id)
            if state is None or state.status not in (SessionStatus.STARTING, SessionStatus.RUNNING):
                pending_queue.pop(0)
                continue
            if proc.pid not in state.pids:
                state.pids.append(proc.pid)
            state.roblox_pid = proc.pid
            state.status = SessionStatus.RUNNING
            state.started_at = state.started_at or (proc.started_at or time.time())
            pending_queue.pop(0)
            return True
        return False

    def _attach_to_web_slot_without_roblox(self, proc: ProcessInfo) -> bool:
        candidates = [
            state
            for state in self._sessions.values()
            if state.slot.kind == SlotKind.WIN32_WEB
            and state.status == SessionStatus.RUNNING
            and state.roblox_pid is None
        ]
        if not candidates:
            return False
        candidates.sort(key=lambda s: s.started_at or 0.0, reverse=True)
        chosen = candidates[0]
        if proc.pid not in chosen.pids:
            chosen.pids.append(proc.pid)
        chosen.roblox_pid = proc.pid
        return True

    def list_unmanaged_processes(self) -> list[ProcessInfo]:
        """Return running Roblox processes not currently attached to any slot."""
        managed = self._managed_roblox_pids()
        return [proc for proc in self.backend.list_roblox_processes() if proc.pid not in managed]

    def get_session(self, slot_id: str) -> SessionState:
        self.refresh()
        state = self._sessions.get(slot_id)
        if state is None:
            raise SlotNotFoundError(
                f"slot {slot_id!r} not found",
                hint="run 'rml slot list' to see configured slots",
            )
        return state

    def launch_slot(
        self,
        slot_id: str,
        url_override: str | None = None,
    ) -> SessionState:
        """Launch a configured slot while holding the singleton guard."""
        if not self.backend.is_supported_platform():
            raise PlatformUnsupportedError(
                "launching roblox requires windows 10/11",
                hint="run this command on windows where roblox is installed",
            )

        self.refresh()
        state = self._sessions.get(slot_id)
        if state is None:
            raise SlotNotFoundError(
                f"slot {slot_id!r} not found",
                hint="run 'rml slot list' to see configured slots",
            )

        if state.status in (SessionStatus.STARTING, SessionStatus.RUNNING):
            raise SlotAlreadyRunningError(
                f"slot {slot_id!r} is already running",
                hint=f"run 'rml stop {slot_id}' first if you want to restart it",
            )

        slot = state.slot
        state.last_error = None
        state.pids = []
        state.roblox_pid = None
        state.browser_pid = None

        # Pre-hold singleton mutex for every launch (protects Win32 and newer Store MSIX builds).
        guard_status = self.ensure_guard(auto_unlock_existing=True)
        if not guard_status.active and guard_status.error and slot.kind != SlotKind.UWP:
            state.status = SessionStatus.ERROR
            state.last_error = guard_status.error
            raise LauncherError(guard_status.error)

        # Snapshot existing Roblox PIDs so newly launched processes can be attributed cleanly.
        existing_pids = {proc.pid for proc in self.backend.list_roblox_processes()}
        self._seen_roblox_pids.update(existing_pids)

        try:
            if slot.kind == SlotKind.UWP:
                aumid, _ = self._find_uwp(slot.custom_path)
                if not aumid:
                    raise NotInstalledError(
                        "microsoft store roblox is not installed",
                        hint="install roblox from the microsoft store or pass a custom AUMID path",
                    )
                new_pids = self.backend.launch_uwp(aumid)
                state.started_at = time.time()
                if new_pids:
                    state.pids = list(new_pids)
                    state.roblox_pid = new_pids[0]
                    state.status = SessionStatus.RUNNING
                    self._seen_roblox_pids.update(new_pids)
                else:
                    state.status = SessionStatus.STARTING
                    self._pending_uwp_slots.append(slot.id)

            elif slot.kind == SlotKind.WIN32_WEB:
                chrome_exe = self._find_chrome(slot.custom_path)
                if not chrome_exe:
                    raise NotInstalledError(
                        "google chrome is not installed",
                        hint="install google chrome or set a custom browser path on this slot",
                    )
                target_url = (url_override or slot.target_url).strip()
                profile_dir = (
                    self.store.profile_dir_for(slot) if slot.isolate_profile else None
                )
                browser_pid = self.backend.launch_chrome_web(
                    chrome_exe,
                    target_url,
                    profile_dir,
                )
                state.browser_pid = browser_pid
                state.pids = [browser_pid]
                state.started_at = time.time()
                state.status = SessionStatus.RUNNING
                if slot.id in self._pending_win32_slots:
                    self._pending_win32_slots.remove(slot.id)
                self._pending_win32_slots.append(slot.id)

            elif slot.kind == SlotKind.WIN32_APP:
                roblox_exe = self._find_win32(slot.custom_path)
                if not roblox_exe:
                    raise NotInstalledError(
                        "win32 roblox player is not installed",
                        hint="install roblox player from roblox.com or set a custom exe path",
                    )
                roblox_pid = self.backend.launch_win32_app(roblox_exe)
                state.roblox_pid = roblox_pid
                state.pids = [roblox_pid]
                state.started_at = time.time()
                state.status = SessionStatus.RUNNING
                self._seen_roblox_pids.add(roblox_pid)

            elif slot.kind == SlotKind.WIN32_URI:
                target_uri = validate_roblox_uri(url_override or slot.target_url)
                self.backend.launch_win32_uri(target_uri)
                state.started_at = time.time()
                state.status = SessionStatus.STARTING
                if slot.id in self._pending_win32_slots:
                    self._pending_win32_slots.remove(slot.id)
                self._pending_win32_slots.append(slot.id)

        except LauncherError as exc:
            state.status = SessionStatus.ERROR
            state.last_error = exc.message
            state.started_at = None
            raise

        return state

    def stop_slot(self, slot_id: str, include_browser: bool = True) -> SessionState:
        """Stop all tracked processes for one slot."""
        self.refresh()
        state = self._sessions.get(slot_id)
        if state is None:
            raise SlotNotFoundError(f"slot {slot_id!r} not found")

        pids_to_stop: list[int] = []
        if state.roblox_pid:
            pids_to_stop.append(state.roblox_pid)
        for pid in state.pids:
            if pid == state.browser_pid and not include_browser:
                continue
            if pid not in pids_to_stop:
                pids_to_stop.append(pid)
        if include_browser and state.browser_pid and state.browser_pid not in pids_to_stop:
            pids_to_stop.append(state.browser_pid)

        for pid in pids_to_stop:
            self.backend.terminate_pid(pid)

        state.pids = []
        state.roblox_pid = None
        state.browser_pid = None
        state.started_at = None
        state.status = SessionStatus.STOPPED
        state.last_error = None
        if slot_id in self._pending_win32_slots:
            self._pending_win32_slots.remove(slot_id)
        if slot_id in self._pending_uwp_slots:
            self._pending_uwp_slots.remove(slot_id)
        return state

    def stop_all(self) -> list[SessionState]:
        """Stop all currently running or starting slots."""
        self.refresh()
        stopped: list[SessionState] = []
        for state in list(self._sessions.values()):
            if state.status in (SessionStatus.STARTING, SessionStatus.RUNNING):
                stopped.append(self.stop_slot(state.slot.id))
        return stopped

    def add_slot(self, slot: SlotConfig) -> SlotConfig:
        created = self.store.add(slot)
        self._sessions[created.id] = SessionState(slot=created)
        return created

    def remove_slot(self, slot_id: str) -> None:
        self.refresh()
        state = self._sessions.get(slot_id)
        if state is None:
            raise SlotNotFoundError(f"slot {slot_id!r} not found")
        if state.status in (SessionStatus.STARTING, SessionStatus.RUNNING):
            raise SlotAlreadyRunningError(
                f"cannot remove running slot {slot_id!r}",
                hint=f"stop slot {slot_id!r} before removing it",
            )
        self.store.remove(slot_id)
        self._sessions.pop(slot_id, None)

    def doctor(self) -> tuple[InstallReport, GuardStatus]:
        report = self._install_reporter()
        guard_status = self.guard.status()
        if not self.backend.is_supported_platform() and not guard_status.error:
            guard_status.error = "non-windows environment (guard inactive)"
        return report, guard_status

    def shutdown(self) -> None:
        """Release the singleton guard without killing running Roblox clients."""
        self.guard.release()
