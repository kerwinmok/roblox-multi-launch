# roblox-multi-launch

A tiny, one-step Windows 10/11 app that lets you run multiple Roblox instances at the same time — no install, no hidden tray icon, ~0% CPU when active.

## One-step usage (`RobloxMultiInstance.exe`)

1. Download **`RobloxMultiInstance.exe`** (~1.1 MB) from Releases:
   `https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe`
2. Double-click it. A minimal frameless status card opens (no title bar or `X` button) showing **`Multiple Instances · ACTIVE`** with quick launch instructions:
   - Launch from a new browser window or profile, or open Microsoft Store + a browser account.
   - If you already had a Roblox window open, it shows **`Close Roblox First · WAITING`** and turns green automatically once you close that window.
3. Drag anywhere on the card to move it, or tuck it onto another virtual desktop (it stays visible in your taskbar and never hides to the tray).
4. When you're done, close it from the Windows taskbar (right-click -> Close window) or press `Alt+F4`. It releases its mutex handles and exits completely.

You can also run **`start.bat`** if you cloned the repo (runs the `.exe`, or builds it if Go is installed).

### Quick PowerShell install + shortcut

Desktop shortcut (downloads, saves shortcut on Desktop, and launches):

```powershell
$dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Roblox Multi-Instance.lnk"); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

Downloads folder shortcut (downloads, saves shortcut in Downloads, and launches):

```powershell
$dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $dl = (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path; $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$dl\Roblox Multi-Instance.lnk"); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

## Scope

This project stays strictly limited to OS singleton mutex management and launching:

- Does **not** bypass anti-cheat (does not touch Hyperion/Byfron)
- Does **not** inject DLLs or shellcode into Roblox
- Does **not** read or write Roblox process memory
- Does **not** patch or modify Roblox files

## How it works

On Windows, the Win32 Roblox client creates named kernel synchronization objects (`ROBLOX_singletonEvent` and `ROBLOX_singletonMutex`) inside the current session's `BaseNamedObjects` namespace. When a second client sees them already present, it exits instead of opening another window.

`RobloxMultiInstance.exe` calls standard Windows `kernel32.CreateMutexW` on a dedicated pinned OS thread (`runtime.LockOSThread`) to hold those two names while its small window stays open, then sleeps inside `GetMessageW` (**0% idle CPU**, no polling timer once active). Closing the window calls `ReleaseMutex` + `CloseHandle` and exits immediately.

## Building `RobloxMultiInstance.exe` from source

Requires Go 1.24+:

```powershell
cd app
go test -v ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -ldflags="-H=windowsgui -s -w" -o ..\dist\RobloxMultiInstance.exe ./cmd/multi-instance
```

## Optional Python session manager (CLI + Tkinter GUI)

The repo also still includes the Python `rml` / `rml-ui` session manager under `src/roblox_multi_launcher/` if you want named slots (`slot-a` Microsoft Store, `slot-b` Chrome with an isolated profile) and CLI controls:

```powershell
pip install -e .
rml-ui                # desktop manager UI
rml guard --launch slot-a slot-b
```

Run Python tests:

```powershell
pip install -e ".[dev]"
pytest -v
```

## ToS / risks (plain and honest)

- Roblox does not officially support running multiple client instances at once on one PC.
- Future Roblox updates can rename the singleton objects or change how the Microsoft Store package behaves.
- Keep usage to normal personal/local play on your own machine. Pairing multi-instance play with macros, bots, or automated farming carries a much higher risk of account enforcement.
- No warranties — use at your own risk.