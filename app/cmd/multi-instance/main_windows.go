//go:build windows

package main

import (
	"runtime"
	"runtime/debug"
	"strconv"
	"syscall"
	"unsafe"

	"roblox-multi-launch/internal/lock"
)

const (
	windowClassName = "RobloxMultiInstanceWindow"
	windowTitle     = "Roblox Multi-Instance"
	appMutexName    = `Local\RobloxMultiInstance_Window`

	clientWidth  int32 = 380
	clientHeight int32 = 178

	timerRetryID uintptr = 1
	retryMs      uintptr = 2000

	wsPopup       = 0x80000000
	wsSysMenu     = 0x00080000
	wsMinimizeBox = 0x00020000
	wsVisible     = 0x10000000
	windowStyle   = wsPopup | wsSysMenu | wsMinimizeBox | wsVisible
	windowExStyle = 0x00040000 // WS_EX_APPWINDOW: visible in taskbar & Win+Tab without caption chrome

	wmDestroy     = 0x0002
	wmPaint       = 0x000F
	wmClose       = 0x0010
	wmNCHitTest   = 0x0084
	wmTimer       = 0x0113
	wmMouseMove   = 0x0200
	wmLButtonDown = 0x0201
	wmLButtonUp   = 0x0202
	wmMouseLeave  = 0x02A3

	htClient  = 1
	htCaption = 2

	tmeLeave = 0x00000002

	swRestore = 9
	swShow    = 5

	smCxScreen = 0
	smCyScreen = 1

	logPixelsX = 88

	idcArrow = 32512

	dtLeft       = 0x00000000
	dtCenter     = 0x00000001
	dtRight      = 0x00000002
	dtVCenter    = 0x00000004
	dtWordBreak  = 0x00000010
	dtSingleLine = 0x00000020

	transparentBk  = 1
	nullPen        = 8
	fwRegular      = 400
	fwSemiBold     = 600
	defaultCharSet = 1
	cleartypeQual  = 5

	dwmwaUseImmersiveDarkMode   = 20
	dwmwaWindowCornerPreference = 33
	dwmwaBorderColor            = 34
	dwmwcpRound                 = 2
)

var (
	user32   = syscall.NewLazyDLL("user32.dll")
	gdi32    = syscall.NewLazyDLL("gdi32.dll")
	kernel32 = syscall.NewLazyDLL("kernel32.dll")
	dwmapi   = syscall.NewLazyDLL("dwmapi.dll")

	procGetModuleHandleW    = kernel32.NewProc("GetModuleHandleW")
	procSetProcessDPIAware  = user32.NewProc("SetProcessDPIAware")
	procGetDC               = user32.NewProc("GetDC")
	procReleaseDC           = user32.NewProc("ReleaseDC")
	procGetSystemMetrics    = user32.NewProc("GetSystemMetrics")
	procLoadCursorW         = user32.NewProc("LoadCursorW")
	procRegisterClassExW    = user32.NewProc("RegisterClassExW")
	procAdjustWindowRectEx  = user32.NewProc("AdjustWindowRectEx")
	procCreateWindowExW     = user32.NewProc("CreateWindowExW")
	procShowWindow          = user32.NewProc("ShowWindow")
	procUpdateWindow        = user32.NewProc("UpdateWindow")
	procFindWindowW         = user32.NewProc("FindWindowW")
	procSetForegroundWindow = user32.NewProc("SetForegroundWindow")
	procGetMessageW         = user32.NewProc("GetMessageW")
	procTranslateMessage    = user32.NewProc("TranslateMessage")
	procDispatchMessageW    = user32.NewProc("DispatchMessageW")
	procDefWindowProcW      = user32.NewProc("DefWindowProcW")
	procBeginPaint          = user32.NewProc("BeginPaint")
	procEndPaint            = user32.NewProc("EndPaint")
	procFillRect            = user32.NewProc("FillRect")
	procFrameRect           = user32.NewProc("FrameRect")
	procDrawTextW           = user32.NewProc("DrawTextW")
	procSetTimer            = user32.NewProc("SetTimer")
	procKillTimer           = user32.NewProc("KillTimer")
	procInvalidateRect      = user32.NewProc("InvalidateRect")
	procDestroyWindow       = user32.NewProc("DestroyWindow")
	procPostQuitMessage     = user32.NewProc("PostQuitMessage")
	procScreenToClient      = user32.NewProc("ScreenToClient")
	procTrackMouseEvent     = user32.NewProc("TrackMouseEvent")
	procPostMessageW        = user32.NewProc("PostMessageW")
	procSetCapture          = user32.NewProc("SetCapture")
	procReleaseCapture      = user32.NewProc("ReleaseCapture")

	procGetDeviceCaps    = gdi32.NewProc("GetDeviceCaps")
	procCreateSolidBrush = gdi32.NewProc("CreateSolidBrush")
	procCreateFontW      = gdi32.NewProc("CreateFontW")
	procSelectObject     = gdi32.NewProc("SelectObject")
	procGetStockObject   = gdi32.NewProc("GetStockObject")
	procEllipse          = gdi32.NewProc("Ellipse")
	procRoundRect        = gdi32.NewProc("RoundRect")
	procSetTextColor     = gdi32.NewProc("SetTextColor")
	procSetBkMode        = gdi32.NewProc("SetBkMode")
	procDeleteObject     = gdi32.NewProc("DeleteObject")

	procDwmSetWindowAttribute = dwmapi.NewProc("DwmSetWindowAttribute")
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

type trackMouseEventStruct struct {
	CbSize      uint32
	DwFlags     uint32
	HwndTrack   uintptr
	DwHoverTime uint32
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
	appDPI        int32 = 96
	coreLock      *lock.CoreLock
	currentState  lock.State
	timerActive   bool
	dwmRounded    bool
	closeHovered  bool
	closePressed  bool
	trackingMouse bool

	bgBrush         uintptr
	dividerBrush    uintptr
	borderBrush     uintptr
	greenBrush      uintptr
	amberBrush      uintptr
	closeHoverBrush uintptr
	titleFont       uintptr
	tagFont         uintptr
	bodyFont        uintptr
	footerFont      uintptr
	closeFont       uintptr
)

func rgb(r, g, b byte) uintptr {
	return uintptr(uint32(r) | uint32(g)<<8 | uint32(b)<<16)
}

func sc(v int32) int32 {
	return (v * appDPI) / 96
}

func closeBtnRect(w int32) rect {
	return rect{
		Left:   w - sc(40),
		Top:    sc(14),
		Right:  w - sc(14),
		Bottom: sc(40),
	}
}

func pointInRect(x, y int32, r rect) bool {
	return x >= r.Left && x < r.Right && y >= r.Top && y < r.Bottom
}

func lpPoint(lParam uintptr) (int32, int32) {
	return int32(int16(lParam & 0xFFFF)), int32(int16((lParam >> 16) & 0xFFFF))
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

func applyModernFrame(hwnd uintptr) bool {
	if procDwmSetWindowAttribute.Find() != nil {
		return false
	}

	dark := uint32(1)
	procDwmSetWindowAttribute.Call(hwnd, dwmwaUseImmersiveDarkMode, uintptr(unsafe.Pointer(&dark)), unsafe.Sizeof(dark))

	cornerPref := uint32(dwmwcpRound)
	hr, _, _ := procDwmSetWindowAttribute.Call(hwnd, dwmwaWindowCornerPreference, uintptr(unsafe.Pointer(&cornerPref)), unsafe.Sizeof(cornerPref))

	borderColor := uint32(rgb(42, 48, 58)) // #2a303a
	procDwmSetWindowAttribute.Call(hwnd, dwmwaBorderColor, uintptr(unsafe.Pointer(&borderColor)), unsafe.Sizeof(borderColor))

	return hr == 0
}

func drawText(hdc uintptr, text string, r *rect, color uintptr, font uintptr, flags uintptr) {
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
		flags,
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

	// On Windows 10 (no DWM rounded frame), draw a clean 1px rectangular hairline border.
	if !dwmRounded {
		procFrameRect.Call(hdc, uintptr(unsafe.Pointer(&full)), borderBrush)
	}

	accentColor := rgb(251, 191, 36) // #fbbf24 amber
	dotBrush := amberBrush
	if currentState.Active {
		accentColor = rgb(74, 222, 128) // #4ade80 green
		dotBrush = greenBrush
	}

	hNullPen, _, _ := procGetStockObject.Call(nullPen)
	oldPen, _, _ := procSelectObject.Call(hdc, hNullPen)
	oldBrush, _, _ := procSelectObject.Call(hdc, dotBrush)
	procEllipse.Call(hdc, uintptr(sc(22)), uintptr(sc(24)), uintptr(sc(32)), uintptr(sc(34)))
	if oldBrush != 0 {
		procSelectObject.Call(hdc, oldBrush)
	}
	if oldPen != 0 {
		procSelectObject.Call(hdc, oldPen)
	}

	procSetBkMode.Call(hdc, transparentBk)

	// Header row: title, subtle status tag, and minimal clickable close button.
	titleRect := rect{
		Left:   sc(42),
		Top:    sc(19),
		Right:  w - sc(126),
		Bottom: sc(42),
	}
	drawText(hdc, currentState.Title, &titleRect, rgb(243, 244, 246), titleFont, dtLeft|dtSingleLine)

	tagRect := rect{
		Left:   w - sc(124),
		Top:    sc(22),
		Right:  w - sc(50),
		Bottom: sc(40),
	}
	drawText(hdc, currentState.StatusTag, &tagRect, accentColor, tagFont, dtRight|dtSingleLine)

	btn := closeBtnRect(w)
	closeColor := rgb(139, 149, 165) // #8b95a5
	if closeHovered {
		oldP, _, _ := procSelectObject.Call(hdc, hNullPen)
		oldB, _, _ := procSelectObject.Call(hdc, closeHoverBrush)
		procRoundRect.Call(hdc, uintptr(btn.Left), uintptr(btn.Top), uintptr(btn.Right), uintptr(btn.Bottom), uintptr(sc(6)), uintptr(sc(6)))
		if oldB != 0 {
			procSelectObject.Call(hdc, oldB)
		}
		if oldP != 0 {
			procSelectObject.Call(hdc, oldP)
		}
		closeColor = rgb(252, 165, 165) // #fca5a5
	}
	drawText(hdc, "\u00d7", &btn, closeColor, closeFont, dtCenter|dtVCenter|dtSingleLine)

	// Hairline horizontal divider.
	divider := rect{
		Left:   sc(22),
		Top:    sc(52),
		Right:  w - sc(22),
		Bottom: sc(52) + maxInt32(1, sc(1)),
	}
	procFillRect.Call(hdc, uintptr(unsafe.Pointer(&divider)), dividerBrush)

	// Numbered launch instructions.
	y := int32(66)
	for i, line := range currentState.Instructions {
		numRect := rect{
			Left:   sc(22),
			Top:    sc(y + 1),
			Right:  sc(36),
			Bottom: sc(y + 22),
		}
		drawText(hdc, strconv.Itoa(i+1), &numRect, rgb(107, 114, 128), tagFont, dtLeft|dtSingleLine)

		lineRect := rect{
			Left:   sc(40),
			Top:    sc(y),
			Right:  w - sc(22),
			Bottom: sc(y + 24),
		}
		drawText(hdc, line, &lineRect, rgb(203, 213, 225), bodyFont, dtLeft|dtWordBreak)
		y += 28
	}

	// Muted footer hint.
	footerRect := rect{
		Left:   sc(22),
		Top:    h - sc(30),
		Right:  w - sc(22),
		Bottom: h - sc(12),
	}
	drawText(hdc, currentState.Footer, &footerRect, rgb(107, 114, 128), footerFont, dtLeft|dtSingleLine)
}

func maxInt32(a, b int32) int32 {
	if a > b {
		return a
	}
	return b
}

func wndProc(hwnd uintptr, message uint32, wParam, lParam uintptr) uintptr {
	switch message {
	case wmNCHitTest:
		x, y := lpPoint(lParam)
		pt := point{X: x, Y: y}
		procScreenToClient.Call(hwnd, uintptr(unsafe.Pointer(&pt)))
		if pointInRect(pt.X, pt.Y, closeBtnRect(sc(clientWidth))) {
			return htClient
		}
		// Drag the frameless card from anywhere outside the close button.
		return htCaption

	case wmMouseMove:
		x, y := lpPoint(lParam)
		btn := closeBtnRect(sc(clientWidth))
		hovered := pointInRect(x, y, btn)
		if hovered && !trackingMouse {
			tme := trackMouseEventStruct{
				CbSize:    uint32(unsafe.Sizeof(trackMouseEventStruct{})),
				DwFlags:   tmeLeave,
				HwndTrack: hwnd,
			}
			procTrackMouseEvent.Call(uintptr(unsafe.Pointer(&tme)))
			trackingMouse = true
		}
		if hovered != closeHovered {
			closeHovered = hovered
			procInvalidateRect.Call(hwnd, uintptr(unsafe.Pointer(&btn)), 0)
		}
		return 0

	case wmMouseLeave:
		trackingMouse = false
		if closeHovered || closePressed {
			closeHovered = false
			closePressed = false
			btn := closeBtnRect(sc(clientWidth))
			procInvalidateRect.Call(hwnd, uintptr(unsafe.Pointer(&btn)), 0)
		}
		return 0

	case wmLButtonDown:
		x, y := lpPoint(lParam)
		if pointInRect(x, y, closeBtnRect(sc(clientWidth))) {
			closePressed = true
			procSetCapture.Call(hwnd)
			return 0
		}

	case wmLButtonUp:
		if closePressed {
			closePressed = false
			procReleaseCapture.Call()
			x, y := lpPoint(lParam)
			if pointInRect(x, y, closeBtnRect(sc(clientWidth))) {
				procPostMessageW.Call(hwnd, wmClose, 0, 0)
			}
			return 0
		}

	case wmPaint:
		paintWindow(hwnd)
		return 0

	case wmTimer:
		if wParam == timerRetryID && coreLock != nil {
			next := coreLock.Acquire()
			changed := next.Active != currentState.Active || next.Title != currentState.Title || next.StatusTag != currentState.StatusTag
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
		if coreLock != nil {
			coreLock.Release()
			coreLock = nil
		}
		procDestroyWindow.Call(hwnd)
		return 0

	case wmDestroy:
		for _, obj := range []uintptr{titleFont, tagFont, bodyFont, footerFont, closeFont, greenBrush, amberBrush, bgBrush, dividerBrush, borderBrush, closeHoverBrush} {
			if obj != 0 {
				procDeleteObject.Call(obj)
			}
		}
		titleFont, tagFont, bodyFont, footerFont, closeFont = 0, 0, 0, 0, 0
		greenBrush, amberBrush, bgBrush, dividerBrush, borderBrush, closeHoverBrush = 0, 0, 0, 0, 0, 0
		procPostQuitMessage.Call(0)
		return 0
	}

	ret, _, _ := procDefWindowProcW.Call(hwnd, uintptr(message), wParam, lParam)
	return ret
}

func main() {
	// Keep Go runtime minimal: single OS thread owns both the Win32 window and Roblox mutexes.
	runtime.GOMAXPROCS(1)
	debug.SetGCPercent(20)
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

	coreLock = lock.NewCoreLock(lock.WinMutexAPI{}, lock.SingletonNames)
	currentState = coreLock.Acquire()
	defer func() {
		if coreLock != nil {
			coreLock.Release()
			coreLock = nil
		}
	}()

	bgBrush, _, _ = procCreateSolidBrush.Call(rgb(17, 19, 23))         // #111317
	dividerBrush, _, _ = procCreateSolidBrush.Call(rgb(34, 39, 48))    // #222730
	borderBrush, _, _ = procCreateSolidBrush.Call(rgb(42, 48, 58))     // #2a303a
	greenBrush, _, _ = procCreateSolidBrush.Call(rgb(34, 197, 94))     // #22c55e
	amberBrush, _, _ = procCreateSolidBrush.Call(rgb(245, 158, 11))    // #f59e0b
	closeHoverBrush, _, _ = procCreateSolidBrush.Call(rgb(74, 30, 34)) // subtle dark crimson hover
	titleFont = makeFont(15, fwSemiBold)
	tagFont = makeFont(11, fwSemiBold)
	bodyFont = makeFont(13, fwRegular)
	footerFont = makeFont(11, fwRegular)
	closeFont = makeFont(16, fwRegular)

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
	procAdjustWindowRectEx.Call(uintptr(unsafe.Pointer(&wr)), windowStyle, 0, windowExStyle)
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
		windowExStyle,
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

	dwmRounded = applyModernFrame(hwnd)

	procShowWindow.Call(hwnd, swShow)
	procUpdateWindow.Call(hwnd)
	runtime.GC()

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
