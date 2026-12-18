"""Windows named-mutex guard for Roblox's singleton check."""

from __future__ import annotations

import atexit
import ctypes
import sys
from typing import Protocol

from .errors import PlatformUnsupportedError
from .models import GuardStatus

SINGLETON_NAMES: tuple[str, ...] = ("ROBLOX_singletonEvent", "ROBLOX_singletonMutex")
SINGLETON_INITIAL_OWNER: dict[str, bool] = {
    "ROBLOX_singletonEvent": False,
    "ROBLOX_singletonMutex": True,
}

ERROR_ACCESS_DENIED = 5
ERROR_INVALID_HANDLE = 6
ERROR_ALREADY_EXISTS = 183


class Win32MutexAPI(Protocol):
    """Minimal subset of kernel32 mutex APIs needed by SingletonGuard."""

    def create_mutex(self, name: str, initial_owner: bool) -> tuple[int | None, int]:
        """Call CreateMutexW and return (handle_or_none, last_error)."""

    def close_handle(self, handle: int) -> bool:
        """Call CloseHandle and return True on success."""


class _Kernel32MutexAPI:
    """Real Windows kernel32 implementation via ctypes."""

    def __init__(self) -> None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        self._kernel32 = kernel32

    def create_mutex(self, name: str, initial_owner: bool) -> tuple[int | None, int]:
        ctypes.set_last_error(0)
        handle = self._kernel32.CreateMutexW(None, int(initial_owner), name)
        err = ctypes.get_last_error()
        if not handle:
            return None, err
        return int(handle), err

    def close_handle(self, handle: int) -> bool:
        return bool(self._kernel32.CloseHandle(ctypes.c_void_p(handle)))


class SingletonGuard:
    """Holds Windows named mutexes matching Roblox's singleton object names.

    In Windows' session BaseNamedObjects namespace, Mutex and Event objects share
    the same name space. Pre-creating ROBLOX_singletonEvent (without initial
    ownership) and ROBLOX_singletonMutex (with ownership) prevents additional
    Win32 Roblox clients from tripping the single-instance exit check without
    injecting into or modifying Roblox.
    """

    def __init__(
        self,
        api: Win32MutexAPI | None = None,
        names: tuple[str, ...] = SINGLETON_NAMES,
        register_atexit: bool = True,
    ) -> None:
        self._api = api
        self._names = names
        self._handles: dict[str, int] = {}
        self._preexisting_mutexes: set[str] = set()
        if register_atexit:
            atexit.register(self.release)

    def _get_api(self) -> Win32MutexAPI:
        if self._api is not None:
            return self._api
        if sys.platform != "win32":
            raise PlatformUnsupportedError(
                "singleton mutex guard only runs on windows 10/11",
                hint="run this launcher on windows to hold roblox singleton handles",
            )
        self._api = _Kernel32MutexAPI()
        return self._api

    def acquire(self) -> GuardStatus:
        api = self._get_api()
        already_held_by_other: list[str] = []
        errors: list[str] = []

        for name in self._names:
            if name in self._handles:
                continue
            initial_owner = SINGLETON_INITIAL_OWNER.get(name, False)
            handle, last_error = api.create_mutex(name, initial_owner)

            if handle is not None:
                self._handles[name] = handle
                if last_error == ERROR_ALREADY_EXISTS:
                    self._preexisting_mutexes.add(name)
                continue

            if last_error == ERROR_INVALID_HANDLE:
                already_held_by_other.append(name)
                errors.append(
                    f"{name} already exists as a different kernel object (roblox is likely already running)"
                )
            elif last_error == ERROR_ACCESS_DENIED:
                already_held_by_other.append(name)
                errors.append(
                    f"access denied creating {name} (try closing existing roblox or running elevated)"
                )
            else:
                errors.append(f"CreateMutexW({name}) failed with win32 error {last_error}")

        return GuardStatus(
            active=bool(self._handles) and not already_held_by_other and not errors,
            held_names=list(self._handles.keys()),
            already_held_by_other=already_held_by_other,
            error="; ".join(errors) if errors else None,
        )

    def status(self) -> GuardStatus:
        return GuardStatus(
            active=len(self._handles) == len(self._names) and bool(self._names),
            held_names=list(self._handles.keys()),
            already_held_by_other=[],
            error=None,
        )

    def release(self) -> None:
        if not self._handles:
            return
        api = self._api
        handles = list(self._handles.items())
        self._handles.clear()
        self._preexisting_mutexes.clear()
        if api is None:
            return
        for _, handle in handles:
            try:
                api.close_handle(handle)
            except Exception:
                pass

    def __enter__(self) -> SingletonGuard:
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
