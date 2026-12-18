"""Docker-style CLI entrypoint (`rml`) for managing Roblox sessions."""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Sequence

from .errors import LauncherError
from .manager import SessionManager
from .models import DEFAULT_ROBLOX_URL, SessionState, SlotConfig, SlotKind


def _format_uptime(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _session_to_dict(state: SessionState) -> dict:
    return {
        "id": state.slot.id,
        "name": state.slot.name,
        "kind": state.slot.kind.value,
        "status": state.status.value,
        "roblox_pid": state.roblox_pid,
        "browser_pid": state.browser_pid,
        "pids": state.pids,
        "uptime_seconds": state.uptime_seconds,
        "last_error": state.last_error,
        "notes": state.slot.notes,
    }


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    for row in rows:
        print(fmt.format(*row))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rml",
        description="Local Windows session manager for running multiple Roblox instances.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="show full tracebacks on unexpected errors",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ps_parser = sub.add_parser("ps", aliases=["status"], help="list slots and running sessions")
    ps_parser.add_argument("--json", action="store_true", help="output JSON instead of a table")

    launch_parser = sub.add_parser("launch", help="launch a configured slot")
    launch_parser.add_argument("slot_id", help="slot id to launch (e.g. slot-a or slot-b)")
    launch_parser.add_argument("--url", dest="url_override", help="override target URL or URI")
    launch_parser.add_argument(
        "--keep-alive",
        action="store_true",
        help="keep holding the singleton mutex after launching until Ctrl+C",
    )

    stop_parser = sub.add_parser("stop", help="stop one slot or all running slots")
    stop_parser.add_argument("slot_id", nargs="?", help="slot id to stop")
    stop_parser.add_argument("--all", action="store_true", help="stop all running slots")

    guard_parser = sub.add_parser(
        "guard",
        help="hold the roblox singleton mutex in the foreground until Ctrl+C",
    )
    guard_parser.add_argument(
        "--launch",
        nargs="+",
        metavar="SLOT",
        default=[],
        help="optional slot ids to launch immediately after acquiring the guard",
    )

    sub.add_parser(
        "unlock",
        help="close singleton handles on already-running win32 roblox clients",
    )

    slot_parser = sub.add_parser("slot", help="manage configured launch slots")
    slot_sub = slot_parser.add_subparsers(dest="slot_command", required=True)

    slot_sub.add_parser("list", help="list configured slots")

    slot_add = slot_sub.add_parser("add", help="add a new launch slot")
    slot_add.add_argument("id", help="slot id (e.g. slot-c)")
    slot_add.add_argument(
        "--kind",
        required=True,
        choices=[kind.value for kind in SlotKind],
        help="launch source type",
    )
    slot_add.add_argument("--name", help="display label for the slot")
    slot_add.add_argument(
        "--url",
        default=DEFAULT_ROBLOX_URL,
        help="target URL or roblox-player URI (for win32_web / win32_uri)",
    )
    slot_add.add_argument(
        "--path",
        dest="custom_path",
        help="optional override path for chrome.exe, RobloxPlayerBeta.exe, or Store AUMID",
    )
    slot_add.add_argument(
        "--no-isolate",
        action="store_true",
        help="do not create a dedicated chrome --user-data-dir for this slot",
    )
    slot_add.add_argument("--notes", default="", help="optional notes")

    slot_rm = slot_sub.add_parser("remove", help="remove a configured slot")
    slot_rm.add_argument("id", help="slot id to remove")

    sub.add_parser("doctor", help="check installed roblox clients, chrome, and guard status")
    sub.add_parser("ui", help="open the desktop session manager gui")

    return parser


def _cmd_ps(manager: SessionManager, as_json: bool) -> int:
    sessions = manager.refresh()
    guard = manager.guard.status()
    unmanaged = manager.list_unmanaged_processes()

    if as_json:
        payload = {
            "guard": {
                "active": guard.active,
                "held_names": guard.held_names,
                "already_held_by_other": guard.already_held_by_other,
                "error": guard.error,
            },
            "slots": [_session_to_dict(state) for state in sessions],
            "unmanaged": [
                {"pid": proc.pid, "name": proc.name, "exe": proc.exe, "hint": proc.slot_hint}
                for proc in unmanaged
            ],
        }
        print(json.dumps(payload, indent=2))
        return 0

    print(f"guard: {'active' if guard.active else 'inactive'}", end="")
    if guard.held_names:
        print(f" ({', '.join(guard.held_names)})")
    else:
        print()

    rows = [
        [
            state.slot.id,
            state.slot.kind.value,
            state.status.value,
            str(state.roblox_pid or "-"),
            str(state.browser_pid or "-"),
            _format_uptime(state.uptime_seconds),
            state.last_error or state.slot.notes or state.slot.name,
        ]
        for state in sessions
    ]
    _print_table(
        ["SLOT", "TYPE", "STATUS", "ROBLOX PID", "BROWSER PID", "UPTIME", "NOTES"],
        rows,
    )

    if unmanaged:
        print("\nunmanaged roblox processes:")
        for proc in unmanaged:
            print(f"  pid {proc.pid}  {proc.name}  ({proc.slot_hint or 'unknown'})")
    return 0


def _cmd_launch(
    manager: SessionManager,
    slot_id: str,
    url_override: str | None,
    keep_alive: bool,
) -> int:
    state = manager.launch_slot(slot_id, url_override=url_override)
    pid_info = f"roblox_pid={state.roblox_pid or '-'} browser_pid={state.browser_pid or '-'}"
    print(f"launched {state.slot.id} ({state.slot.kind.value}) [{state.status.value}] {pid_info}")
    if keep_alive:
        print("holding singleton guard — press Ctrl+C to release and exit")
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            print("\nreleasing singleton guard")
            manager.shutdown()
    elif state.slot.kind in (SlotKind.WIN32_WEB, SlotKind.WIN32_APP, SlotKind.WIN32_URI):
        print(
            "note: if you want to launch a second win32 client, run 'rml guard' or 'rml ui' "
            "so the singleton mutex stays held"
        )
    return 0


def _cmd_stop(manager: SessionManager, slot_id: str | None, stop_all: bool) -> int:
    if stop_all:
        stopped = manager.stop_all()
        if not stopped:
            print("no running slots to stop")
        else:
            for state in stopped:
                print(f"stopped {state.slot.id}")
        return 0
    if not slot_id:
        print("error: specify a slot id or pass --all", file=sys.stderr)
        return 2
    state = manager.stop_slot(slot_id)
    print(f"stopped {state.slot.id}")
    return 0


def _cmd_guard(manager: SessionManager, launch_ids: list[str]) -> int:
    status = manager.ensure_guard(auto_unlock_existing=True)
    if not status.active:
        print(f"guard could not activate: {status.error or 'unknown error'}", file=sys.stderr)
        return 1
    print(f"guard active: holding {', '.join(status.held_names)}")

    for slot_id in launch_ids:
        state = manager.launch_slot(slot_id)
        print(
            f"launched {state.slot.id} ({state.slot.kind.value}) "
            f"[{state.status.value}] roblox_pid={state.roblox_pid or '-'} "
            f"browser_pid={state.browser_pid or '-'}"
        )

    print("press Ctrl+C to release the singleton guard (running roblox clients stay open)")
    try:
        while True:
            time.sleep(1.5)
            manager.refresh()
    except KeyboardInterrupt:
        print("\nreleasing singleton guard")
        manager.shutdown()
    return 0


def _cmd_unlock(manager: SessionManager) -> int:
    report, guard_status = manager.unlock_existing()
    print(f"closed {report.closed_count} singleton handle(s)")
    for detail in report.closed_details:
        print(f"  {detail}")
    if report.access_denied_pids:
        print(
            f"access denied on pids {report.access_denied_pids} "
            "(try running as administrator)"
        )
    for err in report.errors:
        print(f"warning: {err}")
    print(f"guard: {'active' if guard_status.active else 'inactive'}")
    return 0 if (guard_status.active or not report.access_denied_pids) else 1


def _cmd_slot(manager: SessionManager, args: argparse.Namespace) -> int:
    if args.slot_command == "list":
        slots = manager.store.load()
        rows = [
            [
                slot.id,
                slot.kind.value,
                slot.name,
                "yes" if slot.isolate_profile and slot.kind == SlotKind.WIN32_WEB else "-",
                slot.custom_path or "-",
            ]
            for slot in slots
        ]
        _print_table(["ID", "KIND", "NAME", "ISOLATED", "CUSTOM PATH"], rows)
        return 0

    if args.slot_command == "add":
        kind = SlotKind(args.kind)
        slot = SlotConfig(
            id=args.id,
            name=args.name or args.id,
            kind=kind,
            target_url=args.url,
            isolate_profile=not args.no_isolate,
            custom_path=args.custom_path,
            notes=args.notes,
        )
        created = manager.add_slot(slot)
        print(f"added slot {created.id} ({created.kind.value})")
        return 0

    if args.slot_command == "remove":
        manager.remove_slot(args.id)
        print(f"removed slot {args.id}")
        return 0

    return 2


def _cmd_doctor(manager: SessionManager) -> int:
    report, guard = manager.doctor()
    print(f"platform: {sys.platform}")
    print(f"ms store roblox (uwp): {'found' if report.uwp_available else 'missing'}"
          + (f" ({report.uwp_aumid})" if report.uwp_aumid else ""))
    print(f"win32 roblox player:   {'found' if report.win32_available else 'missing'}"
          + (f" ({report.win32_exe})" if report.win32_exe else ""))
    print(f"google chrome:         {'found' if report.chrome_available else 'missing'}"
          + (f" ({report.chrome_exe})" if report.chrome_exe else ""))
    print(f"singleton guard:       {'active' if guard.active else 'inactive'}"
          + (f" ({guard.error})" if guard.error else ""))
    for warning in report.warnings:
        print(f"warning: {warning}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    manager: SessionManager | None = None,
) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    mgr = manager or SessionManager()

    try:
        if args.command in ("ps", "status"):
            return _cmd_ps(mgr, args.json)
        if args.command == "launch":
            return _cmd_launch(mgr, args.slot_id, args.url_override, args.keep_alive)
        if args.command == "stop":
            return _cmd_stop(mgr, args.slot_id, args.all)
        if args.command == "guard":
            return _cmd_guard(mgr, args.launch)
        if args.command == "unlock":
            return _cmd_unlock(mgr)
        if args.command == "slot":
            return _cmd_slot(mgr, args)
        if args.command == "doctor":
            return _cmd_doctor(mgr)
        if args.command == "ui":
            from .ui import main as ui_main

            return ui_main(manager=mgr)
        return 2
    except LauncherError as exc:
        print(f"error: {exc.format_user_message()}", file=sys.stderr)
        return 1
    except Exception as exc:
        if args.debug:
            raise
        print(f"unexpected error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
