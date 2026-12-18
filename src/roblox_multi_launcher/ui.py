"""Tkinter desktop GUI (`rml-ui`) for managing Roblox sessions locally."""

from __future__ import annotations

import datetime
import tkinter as tk
from tkinter import messagebox, ttk

from .errors import LauncherError
from .manager import SessionManager
from .models import DEFAULT_ROBLOX_URL, SessionState, SlotConfig, SlotKind
from .tray import TrayController, is_tray_available

BG = "#0f172a"
PANEL = "#1e293b"
PANEL_ALT = "#263349"
FG = "#f8fafc"
MUTED = "#94a3b8"
ACCENT = "#38bdf8"
GREEN = "#22c55e"
AMBER = "#f59e0b"
RED = "#ef4444"


def format_uptime(seconds: float | None) -> str:
    """Format elapsed seconds into a short human-readable uptime string."""
    if seconds is None:
        return "-"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_slot_row(state: SessionState) -> tuple[str, str, str, str, str, str]:
    """Convert a SessionState into the 6 columns displayed in the GUI table."""
    return (
        state.slot.id,
        state.slot.name,
        state.slot.kind.value,
        state.status.value,
        str(state.roblox_pid or "-"),
        format_uptime(state.uptime_seconds),
    )


class AddSlotDialog(tk.Toplevel):
    """Modal dialog for creating an additional Roblox launch slot."""

    def __init__(self, parent: tk.Misc, on_create) -> None:
        super().__init__(parent)
        self._on_create = on_create
        self.title("Add Slot")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.id_var = tk.StringVar(value="slot-c")
        self.name_var = tk.StringVar(value="Chrome Alt (Win32)")
        self.kind_var = tk.StringVar(value=SlotKind.WIN32_WEB.value)
        self.url_var = tk.StringVar(value=DEFAULT_ROBLOX_URL)
        self.path_var = tk.StringVar(value="")
        self.isolate_var = tk.BooleanVar(value=True)

        body = tk.Frame(self, bg=BG, padx=16, pady=14)
        body.pack(fill="both", expand=True)

        fields = [
            ("Slot ID", tk.Entry(body, textvariable=self.id_var, bg=PANEL, fg=FG, insertbackground=FG, relief="flat")),
            ("Name", tk.Entry(body, textvariable=self.name_var, bg=PANEL, fg=FG, insertbackground=FG, relief="flat")),
            (
                "Source Type",
                ttk.Combobox(
                    body,
                    textvariable=self.kind_var,
                    values=[kind.value for kind in SlotKind],
                    state="readonly",
                ),
            ),
            ("Target URL / URI", tk.Entry(body, textvariable=self.url_var, bg=PANEL, fg=FG, insertbackground=FG, relief="flat")),
            ("Custom Path (opt)", tk.Entry(body, textvariable=self.path_var, bg=PANEL, fg=FG, insertbackground=FG, relief="flat")),
        ]
        for row, (label, widget) in enumerate(fields):
            tk.Label(body, text=label, bg=BG, fg=MUTED, anchor="w", font=("Segoe UI", 9, "bold")).grid(
                row=row, column=0, sticky="w", padx=(0, 12), pady=5
            )
            widget.grid(row=row, column=1, sticky="ew", pady=5, ipady=3)

        tk.Checkbutton(
            body,
            text="Isolate Chrome profile (--user-data-dir)",
            variable=self.isolate_var,
            bg=BG,
            fg=FG,
            selectcolor=PANEL,
            activebackground=BG,
            activeforeground=FG,
        ).grid(row=len(fields), column=0, columnspan=2, sticky="w", pady=(6, 8))

        btns = tk.Frame(body, bg=BG)
        btns.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="e", pady=(6, 0))
        tk.Button(
            btns,
            text="Cancel",
            command=self.destroy,
            bg=PANEL_ALT,
            fg=FG,
            relief="flat",
            padx=12,
            pady=5,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            btns,
            text="Add Slot",
            command=self._submit,
            bg=ACCENT,
            fg=BG,
            relief="flat",
            padx=12,
            pady=5,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        body.columnconfigure(1, minsize=240)

    def _submit(self) -> None:
        try:
            slot = SlotConfig(
                id=self.id_var.get(),
                name=self.name_var.get(),
                kind=SlotKind(self.kind_var.get()),
                target_url=self.url_var.get(),
                isolate_profile=bool(self.isolate_var.get()),
                custom_path=self.path_var.get().strip() or None,
            )
            self._on_create(slot)
        except LauncherError as exc:
            messagebox.showerror("Invalid Slot", exc.format_user_message(), parent=self)
            return
        self.destroy()


class MultiLauncherApp:
    """Main desktop dashboard window for roblox-multi-launch."""

    def __init__(self, root: tk.Tk, manager: SessionManager | None = None) -> None:
        self.root = root
        self.manager = manager or SessionManager()
        self._after_id: str | None = None
        self._tray: TrayController | None = None

        self.root.title("Roblox Multi-Launcher")
        self.root.geometry("820x540")
        self.root.minsize(720, 440)
        self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._configure_styles()
        self._build_layout()
        self._init_guard()
        self.refresh_sessions()
        self._schedule_poll()

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Treeview",
            background=PANEL,
            foreground=FG,
            fieldbackground=PANEL,
            rowheight=28,
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Treeview.Heading",
            background=PANEL_ALT,
            foreground=FG,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Treeview", background=[("selected", "#0369a1")], foreground=[("selected", FG)])

    def _build_button(
        self,
        parent: tk.Widget,
        text: str,
        command,
        bg: str = PANEL_ALT,
        fg: str = FG,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )

    def _build_layout(self) -> None:
        header = tk.Frame(self.root, bg=BG, padx=16, pady=12)
        header.pack(fill="x")

        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left")
        tk.Label(
            title_box,
            text="Roblox Multi-Launcher",
            bg=BG,
            fg=FG,
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="local session manager — process launch & singleton lock only",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        self.guard_pill = tk.Label(
            header,
            text="Guard Inactive",
            bg=AMBER,
            fg=BG,
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        )
        self.guard_pill.pack(side="right", pady=4)

        self.toolbar = tk.Frame(self.root, bg=BG, padx=16, pady=4)
        self.toolbar.pack(fill="x")
        self._build_button(self.toolbar, "Refresh", self.refresh_sessions).pack(side="left", padx=(0, 6))
        self._build_button(self.toolbar, "Unlock Existing", self.on_unlock).pack(side="left", padx=(0, 6))
        self._build_button(self.toolbar, "Doctor", self.on_doctor).pack(side="left", padx=(0, 6))
        self._build_button(self.toolbar, "+ Add Slot", self.on_add_slot, bg=ACCENT, fg=BG).pack(
            side="left", padx=(0, 6)
        )
        if is_tray_available():
            self._build_button(self.toolbar, "Minimize to Tray", self.on_minimize_to_tray).pack(
                side="right"
            )

        table_frame = tk.Frame(self.root, bg=BG, padx=16, pady=8)
        table_frame.pack(fill="both", expand=True)

        columns = ("slot", "name", "source", "status", "pid", "uptime")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        widths = {
            "slot": 95,
            "name": 225,
            "source": 100,
            "status": 90,
            "pid": 100,
            "uptime": 90,
        }
        labels = {
            "slot": "Slot",
            "name": "Name",
            "source": "Source",
            "status": "Status",
            "pid": "Roblox PID",
            "uptime": "Uptime",
        }
        for col in columns:
            self.tree.heading(col, text=labels[col])
            self.tree.column(col, width=widths[col], anchor="w")

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        actions = tk.Frame(self.root, bg=BG, padx=16, pady=6)
        actions.pack(fill="x")
        self._build_button(actions, "Launch Selected", self.on_launch_selected, bg=ACCENT, fg=BG).pack(
            side="left", padx=(0, 6)
        )
        self._build_button(actions, "Stop Selected", self.on_stop_selected).pack(side="left", padx=(0, 6))
        self._build_button(actions, "Remove Slot", self.on_remove_selected).pack(side="left", padx=(0, 14))
        self._build_button(actions, "Launch Both (A + B)", self.on_launch_both, bg=GREEN, fg=BG).pack(
            side="left", padx=(0, 6)
        )
        self._build_button(actions, "Stop All", self.on_stop_all, bg=RED, fg=FG).pack(side="left")

        log_frame = tk.Frame(self.root, bg=BG, padx=16, pady=(6, 14))
        log_frame.pack(fill="x")
        tk.Label(
            log_frame,
            text="Activity Log",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 4))
        self.log_text = tk.Text(
            log_frame,
            height=7,
            bg=PANEL,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            font=("Consolas", 9),
            state="disabled",
        )
        self.log_text.pack(fill="x")

    def log(self, message: str) -> None:
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _update_guard_pill(self) -> None:
        if not self.manager.backend.is_supported_platform():
            self.guard_pill.configure(text="Non-Windows Preview", bg="#64748b", fg=FG)
            return
        status = self.manager.guard.status()
        if status.active:
            self.guard_pill.configure(text="Guard Active", bg=GREEN, fg=BG)
        else:
            self.guard_pill.configure(text="Guard Inactive", bg=AMBER, fg=BG)

    def _init_guard(self) -> None:
        if not self.manager.backend.is_supported_platform():
            self.log("running outside windows — preview mode (launching disabled)")
            self._update_guard_pill()
            return
        status = self.manager.ensure_guard(auto_unlock_existing=False)
        if status.active:
            self.log(f"singleton guard active: {', '.join(status.held_names)}")
        elif status.error:
            self.log(f"guard inactive: {status.error}")
        self._update_guard_pill()

    def _selected_slot_id(self) -> str | None:
        selection = self.tree.selection()
        if not selection:
            return None
        return selection[0]

    def refresh_sessions(self) -> None:
        selected = self._selected_slot_id()
        try:
            sessions = self.manager.refresh()
        except LauncherError as exc:
            self.log(f"refresh failed: {exc.message}")
            return

        existing_items = set(self.tree.get_children())
        seen: set[str] = set()
        for state in sessions:
            iid = state.slot.id
            seen.add(iid)
            values = format_slot_row(state)
            if iid in existing_items:
                self.tree.item(iid, values=values)
            else:
                self.tree.insert("", "end", iid=iid, values=values)

        for obsolete in existing_items - seen:
            self.tree.delete(obsolete)

        if selected and selected in seen:
            self.tree.selection_set(selected)
        elif not selected and sessions:
            self.tree.selection_set(sessions[0].slot.id)

        self._update_guard_pill()

    def _schedule_poll(self) -> None:
        self._after_id = self.root.after(1500, self._poll_sessions)

    def _poll_sessions(self) -> None:
        self.refresh_sessions()
        self._schedule_poll()

    def _launch_one(self, slot_id: str) -> None:
        try:
            state = self.manager.launch_slot(slot_id)
            self.log(
                f"launched {slot_id} ({state.status.value}) "
                f"roblox_pid={state.roblox_pid or '-'} browser_pid={state.browser_pid or '-'}"
            )
        except LauncherError as exc:
            self.log(f"launch {slot_id} failed: {exc.message}")
            messagebox.showerror("Launch Failed", exc.format_user_message(), parent=self.root)
        finally:
            self.refresh_sessions()

    def on_launch_selected(self) -> None:
        slot_id = self._selected_slot_id()
        if not slot_id:
            messagebox.showinfo("Select Slot", "Pick a slot from the list first.", parent=self.root)
            return
        self._launch_one(slot_id)

    def on_launch_both(self) -> None:
        for slot_id in ("slot-a", "slot-b"):
            self._launch_one(slot_id)

    def on_stop_selected(self) -> None:
        slot_id = self._selected_slot_id()
        if not slot_id:
            return
        try:
            self.manager.stop_slot(slot_id)
            self.log(f"stopped {slot_id}")
        except LauncherError as exc:
            self.log(f"stop {slot_id} failed: {exc.message}")
            messagebox.showerror("Stop Failed", exc.format_user_message(), parent=self.root)
        finally:
            self.refresh_sessions()

    def on_stop_all(self) -> None:
        try:
            stopped = self.manager.stop_all()
            if stopped:
                self.log(f"stopped {len(stopped)} slot(s)")
            else:
                self.log("no running slots to stop")
        except LauncherError as exc:
            self.log(f"stop all failed: {exc.message}")
            messagebox.showerror("Stop Failed", exc.format_user_message(), parent=self.root)
        finally:
            self.refresh_sessions()

    def on_remove_selected(self) -> None:
        slot_id = self._selected_slot_id()
        if not slot_id:
            return
        if not messagebox.askyesno(
            "Remove Slot",
            f"Remove slot '{slot_id}' from config?",
            parent=self.root,
        ):
            return
        try:
            self.manager.remove_slot(slot_id)
            self.log(f"removed slot {slot_id}")
        except LauncherError as exc:
            self.log(f"remove {slot_id} failed: {exc.message}")
            messagebox.showerror("Remove Failed", exc.format_user_message(), parent=self.root)
        finally:
            self.refresh_sessions()

    def on_unlock(self) -> None:
        try:
            report, guard = self.manager.unlock_existing()
            self.log(
                f"unlock closed {report.closed_count} handle(s); "
                f"guard={'active' if guard.active else 'inactive'}"
            )
            if report.access_denied_pids:
                messagebox.showwarning(
                    "Access Denied",
                    f"Could not inspect PIDs {report.access_denied_pids}. Try running as Administrator.",
                    parent=self.root,
                )
        except LauncherError as exc:
            self.log(f"unlock failed: {exc.message}")
            messagebox.showerror("Unlock Failed", exc.format_user_message(), parent=self.root)
        finally:
            self._update_guard_pill()

    def on_add_slot(self) -> None:
        def _create(slot: SlotConfig) -> None:
            created = self.manager.add_slot(slot)
            self.log(f"added slot {created.id} ({created.kind.value})")
            self.refresh_sessions()

        AddSlotDialog(self.root, on_create=_create)

    def on_doctor(self) -> None:
        report, guard = self.manager.doctor()
        lines = [
            f"MS Store Roblox (UWP): {'OK' if report.uwp_available else 'Missing'}"
            + (f"\n  {report.uwp_aumid}" if report.uwp_aumid else ""),
            f"Win32 Roblox Player: {'OK' if report.win32_available else 'Missing'}"
            + (f"\n  {report.win32_exe}" if report.win32_exe else ""),
            f"Google Chrome: {'OK' if report.chrome_available else 'Missing'}"
            + (f"\n  {report.chrome_exe}" if report.chrome_exe else ""),
            f"Singleton Guard: {'Active' if guard.active else 'Inactive'}"
            + (f"\n  {guard.error}" if guard.error else ""),
        ]
        if report.warnings:
            lines.append("\nWarnings:")
            for warning in report.warnings:
                lines.append(f"- {warning}")
        messagebox.showinfo("System Check (Doctor)", "\n".join(lines), parent=self.root)

    def on_minimize_to_tray(self) -> None:
        if self._tray is None:
            self._tray = TrayController(
                on_show=lambda: self.root.after(0, self.show_from_tray),
                on_unlock=lambda: self.root.after(0, self.on_unlock),
                on_quit=lambda: self.root.after(0, self.on_close),
            )
        if self._tray.start():
            self.root.withdraw()
            self.log("minimized to system tray (singleton guard stays active)")
        else:
            messagebox.showinfo(
                "Tray Unavailable",
                "Install optional tray deps with: pip install pystray Pillow",
                parent=self.root,
            )

    def show_from_tray(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.refresh_sessions()

    def on_close(self) -> None:
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        if self._tray is not None:
            self._tray.stop()
            self._tray = None
        self.manager.shutdown()
        self.root.destroy()


def main(manager: SessionManager | None = None) -> int:
    root = tk.Tk()
    MultiLauncherApp(root, manager=manager)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
