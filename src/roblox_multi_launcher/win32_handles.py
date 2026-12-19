"""OS-level handle closer fallback for already-running Win32 Roblox clients.

Uses only PROCESS_DUP_HANDLE + NtQuerySystemInformation + NtQueryObject +
DuplicateHandle(DUPLICATE_CLOSE_SOURCE) — no memory reads/writes and no injection.
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass, field

from .errors import PlatformUnsupportedError

SystemExtendedHandleInformation = 64
ObjectNameInformation = 1
ObjectTypeInformation = 2

STATUS_INFO_LENGTH_MISMATCH = 0xC0000004
STATUS_BUFFER_OVERFLOW = 0x80000005
STATUS_BUFFER_TOO_SMALL = 0xC0000023
_RETRY_BUFFER_STATUSES = (
    STATUS_INFO_LENGTH_MISMATCH,
    STATUS_BUFFER_OVERFLOW,
    STATUS_BUFFER_TOO_SMALL,
)
PROCESS_DUP_HANDLE = 0x0040
DUPLICATE_CLOSE_SOURCE = 0x00000001
DUPLICATE_SAME_ACCESS = 0x00000002

TARGET_OBJECT_TYPES: frozenset[str] = frozenset({"Event", "Mutant"})
TARGET_OBJECT_SUFFIXES: tuple[str, ...] = (
    "\\roblox_singletonevent",
    "\\roblox_singletonmutex",
)


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [
        ("Length", ctypes.c_ushort),
        ("MaximumLength", ctypes.c_ushort),
        ("Buffer", ctypes.c_void_p),
    ]


class OBJECT_NAME_INFORMATION(ctypes.Structure):
    _fields_ = [("Name", UNICODE_STRING)]


class OBJECT_TYPE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TypeName", UNICODE_STRING),
        ("Reserved", ctypes.c_uint32 * 22),
    ]


class SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX(ctypes.Structure):
    _fields_ = [
        ("Object", ctypes.c_void_p),
        ("UniqueProcessId", ctypes.c_size_t),
        ("HandleValue", ctypes.c_size_t),
        ("GrantedAccess", ctypes.c_uint32),
        ("CreatorBackTraceIndex", ctypes.c_uint16),
        ("ObjectTypeIndex", ctypes.c_uint16),
        ("HandleAttributes", ctypes.c_uint32),
        ("Reserved", ctypes.c_uint32),
    ]


class _SYSTEM_HANDLE_INFORMATION_EX_HEADER(ctypes.Structure):
    _fields_ = [
        ("NumberOfHandles", ctypes.c_size_t),
        ("Reserved", ctypes.c_size_t),
    ]


@dataclass
class HandleCloseReport:
    """Summary of an attempt to close Roblox singleton handles."""

    closed_count: int = 0
    closed_details: list[str] = field(default_factory=list)
    access_denied_pids: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def is_roblox_singleton_name(object_name: str) -> bool:
    """Return True if an NT object name refers to Roblox's singleton lock."""
    normalized = object_name.strip().lower()
    if not normalized:
        return False
    return any(normalized.endswith(suffix) for suffix in TARGET_OBJECT_SUFFIXES)


def parse_handle_table_entries(
    raw_buffer: bytes,
    target_pids: set[int],
) -> list[tuple[int, int]]:
    """Parse SystemExtendedHandleInformation bytes and filter to target PIDs."""
    if not target_pids:
        return []
    header_size = ctypes.sizeof(_SYSTEM_HANDLE_INFORMATION_EX_HEADER)
    entry_size = ctypes.sizeof(SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX)
    if len(raw_buffer) < header_size:
        return []

    header = _SYSTEM_HANDLE_INFORMATION_EX_HEADER.from_buffer_copy(raw_buffer[:header_size])
    max_entries = (len(raw_buffer) - header_size) // entry_size
    count = min(int(header.NumberOfHandles), max_entries)

    matches: list[tuple[int, int]] = []
    for idx in range(count):
        offset = header_size + idx * entry_size
        entry = SYSTEM_HANDLE_TABLE_ENTRY_INFO_EX.from_buffer_copy(
            raw_buffer[offset : offset + entry_size]
        )
        pid = int(entry.UniqueProcessId)
        if pid in target_pids:
            matches.append((pid, int(entry.HandleValue)))
    return matches


def _query_unicode_string(ntdll, handle_value: int, info_class: int) -> str | None:
    size = 1024
    for _ in range(4):
        buf = ctypes.create_string_buffer(size)
        needed = ctypes.c_ulong(0)
        status = ntdll.NtQueryObject(
            ctypes.c_void_p(handle_value),
            info_class,
            buf,
            size,
            ctypes.byref(needed),
        )
        unsigned_status = status & 0xFFFFFFFF
        if unsigned_status in _RETRY_BUFFER_STATUSES:
            size = max(size * 2, needed.value + 64)
            continue
        if status < 0:
            return None
        info = OBJECT_NAME_INFORMATION.from_buffer_copy(buf.raw[: ctypes.sizeof(OBJECT_NAME_INFORMATION)])
        if not info.Name.Buffer or info.Name.Length == 0:
            return ""
        return ctypes.wstring_at(info.Name.Buffer, info.Name.Length // 2)
    return None


def _query_system_handles(ntdll) -> bytes:
    size = 1 * 1024 * 1024
    max_size = 64 * 1024 * 1024
    while size <= max_size:
        buf = ctypes.create_string_buffer(size)
        needed = ctypes.c_ulong(0)
        status = ntdll.NtQuerySystemInformation(
            SystemExtendedHandleInformation,
            buf,
            size,
            ctypes.byref(needed),
        )
        unsigned_status = status & 0xFFFFFFFF
        if unsigned_status == STATUS_INFO_LENGTH_MISMATCH:
            size = max(size * 2, needed.value + 65536)
            continue
        if status < 0:
            raise OSError(f"NtQuerySystemInformation failed with NTSTATUS 0x{unsigned_status:08X}")
        return buf.raw
    raise OSError("NtQuerySystemInformation buffer exceeded 64 MB limit")


def close_roblox_singleton_handles(target_pids: list[int]) -> HandleCloseReport:
    """Close ROBLOX_singletonEvent / ROBLOX_singletonMutex handles inside target PIDs."""
    if sys.platform != "win32":
        raise PlatformUnsupportedError(
            "closing win32 singleton handles only works on windows 10/11",
            hint="run this command on windows where RobloxPlayerBeta.exe is running",
        )

    report = HandleCloseReport()
    pid_set = {int(pid) for pid in target_pids if int(pid) > 0}
    if not pid_set:
        return report

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")

    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.DuplicateHandle.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_ulong,
    ]
    kernel32.DuplicateHandle.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    ntdll.NtQuerySystemInformation.argtypes = [
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    ntdll.NtQuerySystemInformation.restype = ctypes.c_long
    ntdll.NtQueryObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    ntdll.NtQueryObject.restype = ctypes.c_long

    try:
        raw_handles = _query_system_handles(ntdll)
    except OSError as exc:
        report.errors.append(str(exc))
        return report

    by_pid: dict[int, list[int]] = {}
    for pid, handle_value in parse_handle_table_entries(raw_handles, pid_set):
        by_pid.setdefault(pid, []).append(handle_value)

    current_proc = kernel32.GetCurrentProcess()

    for pid, handle_values in by_pid.items():
        h_proc = kernel32.OpenProcess(PROCESS_DUP_HANDLE, False, pid)
        if not h_proc:
            report.access_denied_pids.append(pid)
            continue
        try:
            for handle_value in handle_values:
                dup = ctypes.c_void_p()
                ok = kernel32.DuplicateHandle(
                    h_proc,
                    ctypes.c_void_p(handle_value),
                    current_proc,
                    ctypes.byref(dup),
                    0,
                    False,
                    DUPLICATE_SAME_ACCESS,
                )
                if not ok or not dup.value:
                    continue
                try:
                    # Check object type first so we never call ObjectNameInformation on pipes/files.
                    type_name = _query_unicode_string(ntdll, dup.value, ObjectTypeInformation)
                    if type_name not in TARGET_OBJECT_TYPES:
                        continue
                    obj_name = _query_unicode_string(ntdll, dup.value, ObjectNameInformation)
                    if not obj_name or not is_roblox_singleton_name(obj_name):
                        continue
                finally:
                    kernel32.CloseHandle(dup)

                closed_dummy = ctypes.c_void_p()
                if kernel32.DuplicateHandle(
                    h_proc,
                    ctypes.c_void_p(handle_value),
                    current_proc,
                    ctypes.byref(closed_dummy),
                    0,
                    False,
                    DUPLICATE_CLOSE_SOURCE,
                ):
                    if closed_dummy.value:
                        kernel32.CloseHandle(closed_dummy)
                    report.closed_count += 1
                    report.closed_details.append(f"pid {pid}: closed {obj_name}")
        finally:
            kernel32.CloseHandle(h_proc)

    return report
