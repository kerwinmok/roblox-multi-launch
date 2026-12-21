# Roblox Multi-Launch

A tiny, one-step Windows 10/11 app (~1.1 MB) that lets you run multiple Roblox accounts at the same time — no installer, no tray clutter, and ~0% idle CPU.

## Highlights

- **Single lightweight executable (~1.1 MB):** Pure Go Win32 app with zero runtime dependencies or installation required.
- **Minimal frameless status card:** Clearly shows `Multiple Instances · ACTIVE` (or `Close Roblox First · WAITING` if a client is already open), stays visible in the taskbar/Alt-Tab, and closes cleanly with `×` or `Alt+F4`.
- **~0% idle CPU:** Runs on a single locked OS thread with no background polling loop or tray daemon once active.
- **Strictly mutex-only scope:** Does not touch Roblox memory, files, DLLs, or anti-cheat.

## Screenshots

Windows GUI and live Roblox client windows cannot be captured in a headless build environment. Drop real captures into `docs/images/` (see `docs/images/PLACE-SCREENSHOTS-HERE.txt`) and uncomment the tags below:

| File | What to capture | Display width |
| --- | --- | --- |
| `docs/images/status-card-active.png` | Tight crop of the `380×178` dark card showing `Multiple Instances · ACTIVE` | `420 px` |
| `docs/images/multi-instance-demo.png` | Two Roblox windows running side by side with the status card visible | `760 px` |

### Status Card
<!-- <img src="docs/images/status-card-active.png" alt="Roblox Multi-Launch active status card" width="420" /> -->
*(Placeholder — add `docs/images/status-card-active.png` and uncomment the line above.)*

### Two Instances Running Side by Side
<!-- <img src="docs/images/multi-instance-demo.png" alt="Two Roblox instances running side by side" width="760" /> -->
*(Placeholder — add `docs/images/multi-instance-demo.png` and uncomment the line above.)*

## Easy Download & Run (Windows 10/11)

1. [**Download `RobloxMultiInstance.exe` (Latest Release — v1.2.0)**](https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe) — or browse all versions on the [Releases page](https://github.com/kerwinmok/roblox-multi-launch/releases).
2. Double-click **`RobloxMultiInstance.exe`**. A compact dark card appears showing **`Multiple Instances · ACTIVE`**.
   - Close any already-open Roblox windows first if the card reads **`Close Roblox First · WAITING`**; it turns green automatically as soon as they close.
3. Launch additional Roblox accounts from a **separate browser window/profile**, or run the **Microsoft Store** client alongside a **browser** account. When finished, click **`×`** in the top-right corner (or press `Alt+F4`).

You can also drag anywhere on the card to reposition it or move it to another virtual desktop. If you cloned the repository, double-clicking **`start.bat`** runs the `.exe` (or builds it automatically if Go is installed).

<details>
<summary>Optional: One-line PowerShell install + Downloads or Desktop shortcut</summary>

Downloads the latest `RobloxMultiInstance.exe` into `%LOCALAPPDATA%\RobloxMultiInstance`, updates any running copy, creates **`Roblox Multi-Instance.lnk`**, and launches it.

**Downloads folder shortcut:**

```powershell
Stop-Process -Name RobloxMultiInstance -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 300; $dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $dl = (New-Object -ComObject Shell.Application).NameSpace('shell:Downloads').Self.Path; $lnk = "$dl\Roblox Multi-Instance.lnk"; Remove-Item $lnk -Force -ErrorAction SilentlyContinue; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

**Desktop shortcut:**

```powershell
Stop-Process -Name RobloxMultiInstance -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 300; $dir = "$env:LOCALAPPDATA\RobloxMultiInstance"; $exe = "$dir\RobloxMultiInstance.exe"; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Invoke-WebRequest "https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe" -OutFile $exe; $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Roblox Multi-Instance.lnk"); $s.TargetPath = $exe; $s.WorkingDirectory = $dir; $s.Save(); Start-Process $exe
```

</details>

## Troubleshooting

- **Stuck on `Close Roblox First · WAITING`:** An existing Roblox window or background process is still holding the singleton lock. Close all Roblox windows (check Task Manager for `RobloxPlayerBeta.exe` if needed) and the card flips to **`ACTIVE`** automatically.
- **Windows SmartScreen warning on first launch:** The release binary is unsigned, so Windows may show *"Windows protected your PC"*. Click **More info -> Run anyway**, or build locally from source below.
- **Launching a second account signs out or focuses the first window:** Make sure each account uses a **separate browser profile** (or pair the Microsoft Store app with a browser session) and that `RobloxMultiInstance.exe` was started **before** the first Roblox client.

## Safety & Scope

This project stays strictly limited to OS singleton mutex management:

- Does **not** bypass anti-cheat (does not touch Hyperion/Byfron)
- Does **not** inject DLLs or shellcode into Roblox
- Does **not** read or write Roblox process memory
- Does **not** patch or modify Roblox files

## How It Works

On Windows, the Win32 Roblox client creates named kernel synchronization objects (`ROBLOX_singletonEvent` and `ROBLOX_singletonMutex`) inside the current session's `BaseNamedObjects` namespace. When a second client sees them already present, it exits instead of opening another window.

`RobloxMultiInstance.exe` configures Go with `runtime.GOMAXPROCS(1)`, `debug.SetGCPercent(20)`, and `runtime.LockOSThread()`, holding those two mutex names directly on the same locked OS thread as the Win32 message loop (`GetMessageW`) — no extra worker thread, no polling timer once active (**~0% idle CPU**), and minimal memory footprint. Clicking **`×`** calls `ReleaseMutex` + `CloseHandle` and exits cleanly.

## Building from Source

Requires Go 1.24+:

```powershell
cd app
go test -v ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go vet ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -ldflags="-H=windowsgui -s -w" -o ..\dist\RobloxMultiInstance.exe ./cmd/multi-instance
```

## ToS / Risks (Plain and Honest)

- Roblox does not officially support running multiple client instances at once on one PC.
- Future Roblox updates can rename the singleton objects or change how the Microsoft Store package behaves.
- Keep usage to normal personal/local play on your own machine. Pairing multi-instance play with macros, bots, or automated farming carries a much higher risk of account enforcement.
- No warranties — use at your own risk.