//go:build windows

package main

import (
	"runtime"
	"syscall"
	"unsafe"

	"roblox-multi-launch/internal/lock"
)

const (
	windowClassName = "RobloxMultiInstanceWindow"
	windowTitle     = "Roblox Multi-Instance"
	appMutexName    = `Local\RobloxMultiInstance_Window`

	clientWidth  int32 = 380
	clientHeight int32 = 145

	timerRetryID uintptr = 1
	retryMs      uintptr = 2000

	wsOverlapped  = 0x00000000
	wsCaption     = 0x00C00000
	wsSysMenu     = 0x00080000
	wsMinimizeBox = 0x00020000
	wsVisible     = 0x10000000
	windowStyle   = wsOverlapped | wsCaption | wsSysMenu | wsMinimizeBox | wsVisible

	wmDestroy = 0x0002
	wmPaint   = 0x000F
	wmClose   = 0x0010
	wmTimer   = 0x0113

	swRestore = 9
	swShow    = 5

	smCxScreen = 0
	smCyScreen = 1

	logPixelsX = 88

	idcArrow = 32512

	dtLeft      = 0x00000000
	dtWordBreak = 0x00000010

	transparentBk = 1
	fwRegular     = 400
	fwBold        = 700
	defaultCharSet = 1
	cleartypeQual = 5
)

var (
	user32   = syscall.NewLazyDLL("user32.dll")
	gdi32    = syscall.NewLazyDLL("gdi32.dll")
	kernel32 = syscall.NewLazyDLL("kernel32.dll")

	procGetModuleHandleW  = kernel32.NewProc("GetModuleHandleW")
	procSetProcessDPIAware = user32.NewProc("SetProcessDPIAware")
	procGetDC             = user32.NewProc("GetDC")
	procReleaseDC         = user32.NewProc("ReleaseDC")
	procGetSystemMetrics  = user32.NewProc("GetSystemMetrics")
	procLoadCursorW       = user32.NewProc("LoadCursorW")
	procRegisterClassExW  = user32.NewProc("RegisterClassExW")
	procAdjustWindowRectEx = user32.NewProc("AdjustWindowRectEx")
	procCreateWindowExW   = user32.NewProc("CreateWindowExW")
	procShowWindow        = user32.NewProc("ShowWindow")
	procUpdateWindow      = user32.NewProc("UpdateWindow")
	procFindWindowW       = user32.NewProc("FindWindowW")
	procSetForegroundWindow = user32.NewProc("SetForegroundWindow")
	procGetMessageW       = user32.NewProc("GetMessageW")
	procTranslateMessage  = user32.NewProc("TranslateMessage")
	procDispatchMessageW  = user32.NewProc("DispatchMessageW")
	procDefWindowProcW    = user32.NewProc("DefWindowProcW")
	procBeginPaint        = user32.NewProc("BeginPaint")
	procEndPaint          = user32.NewProc("EndPaint")
	procFillRect          = user32.NewProc("FillRect")
	procDrawTextW         = user32.NewProc("DrawTextW")
	procSetTimer          = user32.NewProc("SetTimer")
	procKillTimer         = user32.NewProc("KillTimer")
	procInvalidateRect    = user32.NewProc("InvalidateRect")
	procDestroyWindow     = user32.NewProc("DestroyWindow")
	procPostQuitMessage   = user32.NewProc("PostQuitMessage")

	procGetDeviceCaps     = gdi32.NewProc("GetDeviceCaps")
	procCreateSolidBrush  = gdi32.NewProc("CreateSolidBrush")
	procCreateFontW       = gdi32.NewProc("CreateFontW")
	procSelectObject      = gdi32.NewProc("SelectObject")
	procSetTextColor      = gdi32.NewProc("SetTextColor")
	procSetBkMode         = gdi32.NewProc("SetBkMode")
	procDeleteObject      = gdi32.NewProc("DeleteObject")
)

type point struct {
	X int32
	Y int32
}

type rect struct {
	Left   int32
	Top    int32
	Right  int32
	Bottom int32
}

type wndClassExW struct {
	Size       uint32
	Style      uint32
	WndProc    uintptr
	ClsExtra   int32
	WndExtra   int32
	Instance   uintptr
	Icon       uintptr
	Cursor     uintptr
	Background uintptr
	MenuName   *uint16
	ClassName  *uint16
	IconSm     uintptr
}

type msg struct {
	Hwnd    uintptr
	Message uint32
	WParam  uintptr
	LParam  uintptr
	Time    uint32
	Pt      point
}

type paintStruct struct {
	HDC       uintptr
	Erase     int32
	RcPaint   rect
	Restore   int32
	IncUpdate int32
	Reserved  [32]byte
}

var (
	appDPI       int32 = 96
	guard        *lock.PinnedGuard
	currentState lock.State
	timerActive  bool

	bgBrush      uintptr
	greenBrush   uintptr
	amberBrush   uintptr
	titleFont    uintptr
	subtitleFont uintptr
)

func rgb(r, g, b byte) uintptr {
	return uintptr(uint32(r) | uint32(g)<<8 | uint32(b)<<16)
}

func sc(v int32) int32 {
	return (v * appDPI) / 96
}

func readSystemDPI() int32 {
	hdc, _, _ := procGetDC.Call(0)
	if hdc == 0 {
		return 96
	}
	dpi, _, _ := procGetDeviceCaps.Call(hdc, logPixelsX)
	procReleaseDC.Call(0, hdc)
	if dpi < 72 || dpi > 480 {
		return 96
	}
	return int32(dpi)
}

func makeFont(px int32, weight int32) uintptr {
	face, _ := syscall.UTF16PtrFromString("Segoe UI")
	h, _, _ := procCreateFontW.Call(
		uintptr(int32(-sc(px))),
		0, 0, 0,
		uintptr(weight),
		0, 0, 0,
		defaultCharSet,
		0, 0,
		cleartypeQual,
		0,
		uintptr(unsafe.Pointer(face)),
	)
	return h
}

func drawText(hdc uintptr, text string, r *rect, color uintptr, font uintptr) {
	u16, err := syscall.UTF16FromString(text)
	if err != nil || len(u16) <= 1 {
		return
	}
	oldFont, _, _ := procSelectObject.Call(hdc, font)
	procSetTextColor.Call(hdc, color)
	procDrawTextW.Call(
		hdc,
		uintptr(unsafe.Pointer(&u16[0])),
		uintptr(len(u16)-1),
		uintptr(unsafe.Pointer(r)),
		dtLeft|dtWordBreak,
	)
	if oldFont != 0 {
		procSelectObject.Call(hdc, oldFont)
	}
}

func paintWindow(hwnd uintptr) {
	var ps paintStruct
	hdc, _, _ := procBeginPaint.Call(hwnd, uintptr(unsafe.Pointer(&ps)))
	if hdc == 0 {
		return
	}
	defer procEndPaint.Call(hwnd, uintptr(unsafe.Pointer(&ps)))

	w := sc(clientWidth)
	h := sc(clientHeight)
	full := rect{Left: 0, Top: 0, Right: w, Bottom: h}
	procFillRect.Call(hdc, uintptr(unsafe.Pointer(&full)), bgBrush)

	bar := rect{Left: 0, Top: 0, Right: sc(6), Bottom: h}
	titleColor := rgb(251, 191, 36) // #fbbf24 amber
	barBrush := amberBrush
	if currentState.Active {
		titleColor = rgb(74, 222, 128) // #4ade80 green
		barBrush = greenBrush
	}
	procFillRect.Call(hdc, uintptr(unsafe.Pointer(&bar)), barBrush)

	procSetBkMode.Call(hdc, transparentBk)

	titleRect := rect{
		Left:   sc(22),
		Top:    sc(24),
		Right:  w - sc(20),
		Bottom: sc(60),
	}
	drawText(hdc, currentState.Title, &titleRect, titleColor, titleFont)

	subRect := rect{
		Left:   sc(22),
		Top:    sc(64),
		Right:  w - sc(20),
		Bottom: h - sc(18),
	}
	drawText(hdc, currentState.Subtitle, &subRect, rgb(203, 213, 225), subtitleFont)
}

func wndProc(hwnd uintptr, message uint32, wParam, lParam uintptr) uintptr {
	switch message {
	case wmPaint:
		paintWindow(hwnd)
		return 0

	case wmTimer:
		if wParam == timerRetryID && guard != nil {
			next := guard.Acquire()
			changed := next.Active != currentState.Active || next.Title != currentState.Title
			currentState = next
			if currentState.Active {
				procKillTimer.Call(hwnd, timerRetryID)
				timerActive = false
			}
			if changed {
				procInvalidateRect.Call(hwnd, 0, 1)
			}
		}
		return 0

	case wmClose:
		if timerActive {
			procKillTimer.Call(hwnd, timerRetryID)
			timerActive = false
		}
		if guard != nil {
			guard.Close()
			guard = nil
		}
		procDestroyWindow.Call(hwnd)
		return 0

	case wmDestroy:
		for _, obj := range []uintptr{titleFont, subtitleFont, greenBrush, amberBrush, bgBrush} {
			if obj != 0 {
				procDeleteObject.Call(obj)
			}
		}
		titleFont, subtitleFont, greenBrush, amberBrush, bgBrush = 0, 0, 0, 0, 0
		procPostQuitMessage.Call(0)
		return 0
	}

	ret, _, _ := procDefWindowProcW.Call(hwnd, uintptr(message), wParam, lParam)
	return ret
}

func main() {
	runtime.LockOSThread()
	procSetProcessDPIAware.Call()
	appDPI = readSystemDPI()

	classPtr, _ := syscall.UTF16PtrFromString(windowClassName)
	titlePtr, _ := syscall.UTF16PtrFromString(windowTitle)

	// If already running, bring the existing status window to the front instead of duplicating it.
	appHandle, acquired := lock.TryAcquireAppInstance(appMutexName)
	if !acquired {
		existing, _, _ := procFindWindowW.Call(uintptr(unsafe.Pointer(classPtr)), 0)
		if existing != 0 {
			procShowWindow.Call(existing, swRestore)
			procSetForegroundWindow.Call(existing)
		}
		return
	}
	defer lock.ReleaseAppHandle(appHandle)

	guard = lock.NewPinnedGuard()
	currentState = guard.Acquire()
	defer func() {
		if guard != nil {
			guard.Close()
			guard = nil
		}
	}()

	bgBrush, _, _ = procCreateSolidBrush.Call(rgb(15, 23, 42))     // #0f172a
	greenBrush, _, _ = procCreateSolidBrush.Call(rgb(34, 197, 94)) // #22c55e
	amberBrush, _, _ = procCreateSolidBrush.Call(rgb(245, 158, 11)) // #f59e0b
	titleFont = makeFont(18, fwBold)
	subtitleFont = makeFont(13, fwRegular)

	hInstance, _, _ := procGetModuleHandleW.Call(0)
	hCursor, _, _ := procLoadCursorW.Call(0, idcArrow)

	wc := wndClassExW{
		Size:       uint32(unsafe.Sizeof(wndClassExW{})),
		WndProc:    syscall.NewCallback(wndProc),
		Instance:   hInstance,
		Cursor:     hCursor,
		Background: bgBrush,
		ClassName:  classPtr,
	}
	if atom, _, _ := procRegisterClassExW.Call(uintptr(unsafe.Pointer(&wc))); atom == 0 {
		return
	}

	wr := rect{Left: 0, Top: 0, Right: sc(clientWidth), Bottom: sc(clientHeight)}
	procAdjustWindowRectEx.Call(uintptr(unsafe.Pointer(&wr)), windowStyle, 0, 0)
	winW := wr.Right - wr.Left
	winH := wr.Bottom - wr.Top

	screenW, _, _ := procGetSystemMetrics.Call(smCxScreen)
	screenH, _, _ := procGetSystemMetrics.Call(smCyScreen)
	posX := (int32(screenW) - winW) / 2
	posY := (int32(screenH) - winH) / 2
	if posX < 0 {
		posX = 40
	}
	if posY < 0 {
		posY = 40
	}

	hwnd, _, _ := procCreateWindowExW.Call(
		0,
		uintptr(unsafe.Pointer(classPtr)),
		uintptr(unsafe.Pointer(titlePtr)),
		windowStyle,
		uintptr(posX),
		uintptr(posY),
		uintptr(winW),
		uintptr(winH),
		0, 0,
		hInstance,
		0,
	)
	if hwnd == 0 {
		return
	}

	procShowWindow.Call(hwnd, swShow)
	procUpdateWindow.Call(hwnd)

	// Zero idle CPU when active: only run a retry timer while waiting on an open Roblox window.
	if !currentState.Active {
		procSetTimer.Call(hwnd, timerRetryID, retryMs, 0)
		timerActive = true
	}

	var m msg
	for {
		ret, _, _ := procGetMessageW.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(ret) <= 0 {
			break
		}
		procTranslateMessage.Call(uintptr(unsafe.Pointer(&m)))
		procDispatchMessageW.Call(uintptr(unsafe.Pointer(&m)))
	}
}
