# roblox-multi-launch

A small local session manager for Windows 10/11 that lets me run multiple Roblox instances at the same time (Docker-style slots, without Docker).

Out of the box it comes with two slots:

- **slot-a**: Microsoft Store (UWP) Roblox app
- **slot-b**: Google Chrome / web-launched Win32 Roblox Player (with an isolated Chrome profile)

You can add more Win32 slots later as needed.

## Scope

This project stays strictly within OS process launch and singleton lock management:

- No anti-cheat bypass (does not touch Hyperion/Byfron)
- No DLL injection or shellcode
- No reading or writing Roblox process memory
- No patching or modifying Roblox files

## How it works (short version)

On Windows, the Win32 Roblox client creates a named kernel synchronization object (commonly `ROBLOX_singletonMutex` or `ROBLOX_singletonEvent`) inside the session's `BaseNamedObjects` namespace. When a second client starts and sees that object already exists, it exits instead of opening a second window.

This launcher works around that locally on your own machine in two ways:

1. **Pre-holding the mutex**: before launching Roblox, it calls `CreateMutexW` for `ROBLOX_singletonEvent` and `ROBLOX_singletonMutex` so Roblox skips the duplicate-instance shutdown check.
2. **Handle closer fallback**: if a Win32 Roblox client is already running before this tool starts, it can close only the singleton handle via `NtQuerySystemInformation` + `DuplicateHandle(..., DUPLICATE_CLOSE_SOURCE)`.

The Microsoft Store / UWP build runs in its own AppContainer and is launched separately via `shell:AppsFolder\<AUMID>`. Windows only allows one instance of the same UWP package per user account, so Slot A covers the Store app and Slot B (plus any extra Win32 slots) covers Win32 clients.

## Setup (coming as features land)

Target platform: Windows 10 / 11 with Python 3.10+.

Full setup, CLI, and GUI instructions will be filled in once the launcher modules are in place.

## ToS / risks (plain and honest)

- Roblox does not officially support running multiple clients at once on one PC.
- Future Roblox updates can change singleton object names or replace the UWP Store package with a wrapper around the main Win32 client.
- Keep it to normal personal/local use on your own machine; automating or botting multiple accounts carries much higher enforcement risk.
- Use at your own risk.