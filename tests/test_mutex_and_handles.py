"""Unit tests for SingletonGuard and Win32 NT handle parsing helpers."""

import ctypes
import sys

import pytest

from roblox_multi_launcher.errors import PlatformUnsupportedError
from roblox_multi_launcher.win32_handles import (
    SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX,
    _SYSTEM_HANDLE_INFORMATION_EX_HEADER,
    is_roblox_singleton_name,
    parse_handle_table_entries,
)
from roblox_multi_launcher.win32_mutex import (
    ERROR_ACCESS_DENIED,
    ERROR_ALREADY_EXISTS,
    ERROR_INVALID_HANDLE,
    SINGLETON_NAMES,
    SingletonGuard,
)


class FakeMutexAPI:
    def __init__(self, responses: dict[str, tuple[int | None, int]] | None = None) -> None:
        self.responses = responses or {}
        self.created: list[tuple[str, bool]] = []
        self.closed: list[int] = []
        self._next_handle = 100

    def create_mutex(self, name: str, initial_owner: bool) -> tuple[int | None, int]:
        self.created.append((name, initial_owner))
        if name in self.responses:
            return self.responses[name]
        handle = self._next_handle
        self._next_handle += 1
        return handle, 0

    def close_handle(self, handle: int) -> bool:
        self.closed.append(handle)
        return True


def test_guard_acquires_and_releases_both_singletons() -> None:
    api = FakeMutexAPI()
    guard = SingletonGuard(api=api, register_atexit=False)

    status = guard.acquire()
    assert status.active is True
    assert status.held_names == list(SINGLETON_NAMES)
    assert status.already_held_by_other == []
    assert api.created == [
        ("ROBLOX_singletonEvent", False),
        ("ROBLOX_singletonMutex", True),
    ]

    # Second acquire is idempotent.
    status2 = guard.acquire()
    assert status2.active is True
    assert len(api.created) == 2

    guard.release()
    assert sorted(api.closed) == [100, 101]
    assert guard.status().active is False


def test_guard_handles_already_exists() -> None:
    api = FakeMutexAPI(
        responses={
            "ROBLOX_singletonEvent": (200, ERROR_ALREADY_EXISTS),
            "ROBLOX_singletonMutex": (201, 0),
        }
    )
    guard = SingletonGuard(api=api, register_atexit=False)
    status = guard.acquire()
    assert status.active is True
    assert status.held_names == list(SINGLETON_NAMES)
    assert status.already_held_by_other == []


def test_guard_reports_event_owned_by_existing_roblox() -> None:
    api = FakeMutexAPI(
        responses={
            "ROBLOX_singletonEvent": (None, ERROR_INVALID_HANDLE),
            "ROBLOX_singletonMutex": (300, 0),
        }
    )
    guard = SingletonGuard(api=api, register_atexit=False)
    status = guard.acquire()
    assert status.active is False
    assert status.already_held_by_other == ["ROBLOX_singletonEvent"]
    assert "ROBLOX_singletonMutex" in status.held_names
    assert status.error is not None


def test_guard_reports_access_denied() -> None:
    api = FakeMutexAPI(
        responses={
            "ROBLOX_singletonEvent": (None, ERROR_ACCESS_DENIED),
            "ROBLOX_singletonMutex": (None, ERROR_ACCESS_DENIED),
        }
    )
    guard = SingletonGuard(api=api, register_atexit=False)
    status = guard.acquire()
    assert status.active is False
    assert status.already_held_by_other == list(SINGLETON_NAMES)
    assert "access denied" in (status.error or "").lower()


@pytest.mark.skipif(sys.platform == "win32", reason="non-Windows check only")
def test_guard_rejects_non_windows_without_mock() -> None:
    guard = SingletonGuard(register_atexit=False)
    with pytest.raises(PlatformUnsupportedError):
        guard.acquire()


def test_system_handle_entry_struct_size_on_64bit() -> None:
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX) == 40
    else:
        assert ctypes.sizeof(SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX) > 0


def test_parse_handle_table_entries_filters_target_pids() -> None:
    header = _SYSTEM_HANDLE_INFORMATION_EX_HEADER(NumberOfHandles=3, Reserved=0)
    entries = [
        SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX(UniqueProcessId=111, HandleValue=0x10),
        SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX(UniqueProcessId=222, HandleValue=0x24),
        SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX(UniqueProcessId=222, HandleValue=0x48),
    ]
    raw = bytes(header) + b"".join(bytes(e) for e in entries)

    assert parse_handle_table_entries(raw, {222}) == [(222, 0x24), (222, 0x48)]
    assert parse_handle_table_entries(raw, {999}) == []
    assert parse_handle_table_entries(b"", {222}) == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (r"\Sessions\1\BaseNamedObjects\ROBLOX_singletonEvent", True),
        (r"\Sessions\2\BaseNamedObjects\roblox_singletonmutex", True),
        (r"\Sessions\1\BaseNamedObjects\ROBLOX_somethingElse", False),
        (r"\Device\NamedPipe\foo", False),
        ("", False),
    ],
)
def test_is_roblox_singleton_name(name: str, expected: bool) -> None:
    assert is_roblox_singleton_name(name) is expected
