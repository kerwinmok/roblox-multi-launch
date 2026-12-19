# roblox-multi-launch

A small local session manager for Windows 10/11 that lets me run multiple Roblox instances at the same time (Docker-style slots, without Docker).

Out of the box it comes with two slots:

- **slot-a** (`uwp`): Microsoft Store (UWP) Roblox app
- **slot-b** (`win32_web`): Google Chrome (isolated profile) launching the Win32 Roblox Player

You can add more Win32 slots (`slot-c`, etc.) from the GUI or CLI whenever you want.

## Scope

This project stays strictly limited to process launch and Windows singleton handle management:

- Does **not** bypass anti-cheat (does not touch Hyperion/Byfron)
- Does **not** inject DLLs or shellcode into Roblox
- Does **not** read or write Roblox process memory
- Does **not** patch or modify Roblox files

## Quick start (Windows 10/11)

Requirements: Python 3.10+ on Windows 10 or 11 (Tkinter ships with the standard Windows Python installer).

One command to install dependencies (including optional system tray support):

```powershell
pip install -r requirements.txt && pip install -e .
```

Or just the core app without tray support:

```powershell
pip install -e .
```

One command to run the desktop UI:

```powershell
rml-ui
```

(You can also run `python -m roblox_multi_launcher ui` if the Scripts folder isn't on `PATH`.)

## Launching Microsoft Store (slot-a) + Chrome/Web (slot-b) together

1. Make sure both **Roblox from the Microsoft Store** and **Google Chrome + Win32 Roblox Player** (installed by pressing Play on roblox.com once) are installed. You can verify anytime with `rml doctor` or the **Doctor** button in the GUI.
2. Start the launcher (`rml-ui`). Wait until the badge in the top-right says **Guard Active** (green).
   - If you already had a Win32 Roblox window open before starting the launcher, click **Unlock Existing** to release its singleton handle.
3. **Launch Slot A (Microsoft Store / UWP)**:
   - Select `slot-a` and click **Launch Selected** (or just click **Launch Both (A + B)**).
   - Sign into **Account 1** inside the Microsoft Store Roblox app.
4. **Launch Slot B (Chrome / Web -> Win32 Player)**:
   - Select `slot-b` and click **Launch Selected**.
   - This opens a separate Chrome window with its own `--user-data-dir` profile under `~/.roblox-multi-launch/profiles/slot-b`, so logins stay separate from your main browser.
   - Sign into **Account 2** on roblox.com and click Play on a game. The Win32 `RobloxPlayerBeta.exe` spawns and attaches to `slot-b` while `slot-a` stays open.
5. Keep the GUI open (or click **Minimize to Tray** if `pystray` + `Pillow` are installed) while launching additional Win32 clients so the singleton mutex stays held. Closing the GUI releases the mutex cleanly without killing your running games.

### Doing the same thing from the CLI

```powershell
rml guard --launch slot-a slot-b
```

Leave that terminal running while both clients are up (`Ctrl+C` releases the guard without killing Roblox).

### Adding more slots later

Via GUI: click **+ Add Slot**, pick a `kind` (`win32_web`, `win32_app`, `win32_uri`, or `uwp`), and give it an id like `slot-c`.

Via CLI:

```powershell
rml slot add slot-c --kind win32_web --name "Chrome Alt 2"
rml slot add slot-d --kind win32_app --name "Direct Win32 App"
```

## How it works

On Windows, the Win32 Roblox client creates a named kernel synchronization object (commonly `ROBLOX_singletonMutex` or `ROBLOX_singletonEvent`) inside the current user session's `BaseNamedObjects` namespace. When a second Win32 client starts and sees that object already exists, it exits instead of opening a second window.

This tool handles that locally on your machine using only standard Windows APIs:

1. **Pre-holding the singleton names (`win32_mutex.py`)**: before Roblox starts, the launcher calls `CreateMutexW` for `ROBLOX_singletonEvent` (`bInitialOwner=False`) and `ROBLOX_singletonMutex` (`bInitialOwner=True`). Because Events and Mutexes share the `BaseNamedObjects` namespace on Windows, holding those mutexes prevents subsequent Win32 clients from tripping the single-instance shutdown check.
2. **Handle closer fallback (`win32_handles.py`)**: if a Win32 Roblox client was already running before the launcher started, the launcher queries `NtQuerySystemInformation(SystemExtendedHandleInformation)` using `PROCESS_DUP_HANDLE` only (no memory reads/writes), checks object type is `Event` or `Mutant` before querying the name (to avoid hanging on pipes/files), and closes only the matching singleton handle with `DuplicateHandle(..., DUPLICATE_CLOSE_SOURCE)`.
3. **Microsoft Store / UWP slot (`backends.py`, `discovery.py`)**: discovers the installed Store package via `Get-AppxPackage -Name '*ROBLOX*'` + `AppxManifest.xml` and launches it through `explorer.exe shell:AppsFolder\<AUMID>`. Because Windows isolates UWP apps in an AppContainer, it runs independently from Win32 — though Windows only allows **one instance of the same UWP package per user account**.

Slot configs live in `~/.roblox-multi-launch/slots.json` (override with `RML_HOME` or `RML_CONFIG`).

## CLI reference

| Command | What it does |
| --- | --- |
| `rml ps` (or `rml status`) | Show slots, live PIDs, uptime, guard state, and unmanaged Roblox processes (`--json` supported) |
| `rml launch <slot>` | Launch a slot (`--url` overrides target URL/URI, `--keep-alive` holds the mutex until Ctrl+C) |
| `rml stop <slot>` / `rml stop --all` | Stop one slot or all managed slots |
| `rml guard [--launch slot-a slot-b]` | Hold the singleton mutex in the foreground (optionally launching slots right away) |
| `rml unlock` | Close singleton handles on already-running Win32 Roblox clients |
| `rml slot list` / `add` / `remove` | Manage configured slots |
| `rml doctor` | Check Windows platform, MS Store Roblox, Win32 Roblox Player, Chrome, and guard status |
| `rml ui` | Launch the desktop GUI |

## Troubleshooting

- **Store Roblox not detected**: install Roblox from the Microsoft Store app once, or pass `--path "<PackageFamilyName>!<AppId>"` on `slot-a`.
- **Win32 Roblox Player not detected**: open roblox.com in Chrome, press Play on any game to let the official installer run, then rerun `rml doctor`.
- **Chrome not detected**: install Google Chrome or set a custom path to `chrome.exe` on the slot.
- **Access denied when unlocking an existing client**: close the existing Roblox window first (so the launcher can grab the mutex before launch), or run the launcher terminal as Administrator.
- **Store app opens the main Win32 client instead of UWP**: Roblox occasionally changes how the Microsoft Store package is bundled. Even if both slots launch Win32 processes, keeping the guard active still lets both run side by side.
- **Running on Linux/macOS**: the GUI opens in preview mode and tests run fine, but launching and singleton mutex management require Windows 10/11.

## Running tests

```powershell
pip install -e ".[dev]"
pytest -v
```

## ToS / risks (plain and honest)

- Roblox does not officially support running multiple client instances at once on one PC.
- Future Roblox updates can rename the singleton objects or change how the Microsoft Store package behaves.
- Keep usage to normal personal/local play on your own machine. Pairing multi-instance play with macros, bots, or automated farming carries a much higher risk of account enforcement.
- No warranties — use at your own risk.