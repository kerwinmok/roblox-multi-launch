# roblox-multi-launch

A tiny, one-step Windows 10/11 Go app (~1.1 MB) that lets you run multiple Roblox instances at the same time — no install, no tray icon, single OS thread, ~0% CPU when active.

## One-step usage (`RobloxMultiInstance.exe`)

1. Download **`RobloxMultiInstance.exe`** (~1.1 MB) from Releases:
   `https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe`
2. Double-click it. A minimal frameless dark card opens showing **`Multiple Instances · ACTIVE`** with quick launch instructions:
   - Launch from a new browser window or profile, or open Microsoft Store + a browser account.
   - If you already had a Roblox window open, it shows **`Close Roblox First · WAITING`** and turns green automatically once you close that window.
3. Drag anywhere on the card to move it, or tuck it onto another virtual desktop (it stays visible in your taskbar and never hides to the tray).
4. When you're done, click the **`×`** button in the top-right corner (or press `Alt+F4`). It releases its mutex handles and exits immediately.

You can also run **`start.bat`** if you cloned the repo (runs the `.exe`, or builds it if Go is installed).

### Quick PowerShell install + Downloads shortcut

Stops any running copy, updates `RobloxMultiInstance.exe` to the latest release, replaces **`Roblox Multi-Instance.lnk`** in your **Downloads** folder, and launches it:

```powershell
Stop-Process -Name RobloxMultiInstance -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 300; $dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $dl = (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path; $lnk = "$dl\Roblox Multi-Instance.lnk"; Remove-Item $lnk -Force -ErrorAction SilentlyContinue; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

Desktop shortcut version:

```powershell
Stop-Process -Name RobloxMultiInstance -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 300; $dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Roblox Multi-Instance.lnk"); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

## Scope

This project stays strictly limited to OS singleton mutex management:

- Does **not** bypass anti-cheat (does not touch Hyperion/Byfron)
- Does **not** inject DLLs or shellcode into Roblox
- Does **not** read or write Roblox process memory
- Does **not** patch or modify Roblox files

## How it works

On Windows, the Win32 Roblox client creates named kernel synchronization objects (`ROBLOX_singletonEvent` and `ROBLOX_singletonMutex`) inside the current session's `BaseNamedObjects` namespace. When a second client sees them already present, it exits instead of opening another window.

`RobloxMultiInstance.exe` configures Go with `runtime.GOMAXPROCS(1)`, `debug.SetGCPercent(20)`, and `runtime.LockOSThread()`, holding those two mutex names directly on the same locked OS thread as the Win32 message loop (`GetMessageW`) — no extra worker thread, no polling timer once active (**~0% idle CPU**), and minimal memory footprint. Clicking **`×`** calls `ReleaseMutex` + `CloseHandle` and exits cleanly.

## Building `RobloxMultiInstance.exe` from source

Requires Go 1.24+:

```powershell
cd app
go test -v ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go vet ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -ldflags="-H=windowsgui -s -w" -o ..\dist\RobloxMultiInstance.exe ./cmd/multi-instance
```

## ToS / risks (plain and honest)

- Roblox does not officially support running multiple client instances at once on one PC.
- Future Roblox updates can rename the singleton objects or change how the Microsoft Store package behaves.
- Keep usage to normal personal/local play on your own machine. Pairing multi-instance play with macros, bots, or automated farming carries a much higher risk of account enforcement.
- No warranties — use at your own risk.