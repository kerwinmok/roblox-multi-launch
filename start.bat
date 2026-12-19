@echo off
setlocal
cd /d "%~dp0"

if exist "RobloxMultiInstance.exe" (
    start "" "RobloxMultiInstance.exe"
    exit /b 0
)

if exist "dist\RobloxMultiInstance.exe" (
    start "" "dist\RobloxMultiInstance.exe"
    exit /b 0
)

where go >nul 2>&1
if %errorlevel%==0 (
    echo Building RobloxMultiInstance.exe...
    pushd app
    set "GOOS=windows"
    set "GOARCH=amd64"
    set "CGO_ENABLED=0"
    if not exist "..\dist" mkdir "..\dist"
    go build -ldflags="-H=windowsgui -s -w" -o "..\dist\RobloxMultiInstance.exe" ./cmd/multi-instance || (
        popd
        goto :fail
    )
    popd
    start "" "dist\RobloxMultiInstance.exe"
    exit /b 0
)

echo RobloxMultiInstance.exe not found yet.
echo Download it from:
echo https://github.com/kerwinmok/roblox-multi-launch/releases/latest/download/RobloxMultiInstance.exe
pause
exit /b 1

:fail
echo Build failed.
pause
exit /b 1
