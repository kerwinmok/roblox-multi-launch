//go:build windows

package lock

import (
	"runtime"
	"syscall"
	"unsafe"
)

var (
	kernel32         = syscall.NewLazyDLL("kernel32.dll")
	procCreateMutexW = kernel32.NewProc("CreateMutexW")
	procReleaseMutex = kernel32.NewProc("ReleaseMutex")
	procCloseHandle  = kernel32.NewProc("CloseHandle")
)

// WinMutexAPI implements MutexAPI using standard kernel32 mutex calls.
type WinMutexAPI struct{}

func (WinMutexAPI) CreateMutex(name string, initialOwner bool) (uintptr, uint32) {
	namePtr, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return 0, ErrInvalidHandle
	}
	var owner uintptr
	if initialOwner {
		owner = 1
	}
	h, _, callErr := procCreateMutexW.Call(0, owner, uintptr(unsafe.Pointer(namePtr)))
	var winErr uint32
	if errno, ok := callErr.(syscall.Errno); ok {
		winErr = uint32(errno)
	}
	return h, winErr
}

func (WinMutexAPI) ReleaseMutex(handle uintptr) bool {
	ret, _, _ := procReleaseMutex.Call(handle)
	return ret != 0
}

func (WinMutexAPI) CloseHandle(handle uintptr) bool {
	ret, _, _ := procCloseHandle.Call(handle)
	return ret != 0
}

type guardOp int

const (
	opAcquire guardOp = iota
	opStatus
	opClose
)

type guardReq struct {
	op    guardOp
	reply chan State
}

// PinnedGuard holds Windows mutexes on a single locked OS thread so mutex
// ownership is never abandoned by the Go runtime scheduler.
type PinnedGuard struct {
	reqs chan guardReq
	done chan struct{}
}

// NewPinnedGuard starts the dedicated OS-thread worker managing the singleton lock.
func NewPinnedGuard() *PinnedGuard {
	g := &PinnedGuard{
		reqs: make(chan guardReq),
		done: make(chan struct{}),
	}
	go g.run()
	return g
}

func (g *PinnedGuard) run() {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	defer close(g.done)

	core := NewCoreLock(WinMutexAPI{}, SingletonNames)
	defer core.Release()

	for req := range g.reqs {
		switch req.op {
		case opAcquire:
			req.reply <- core.Acquire()
		case opStatus:
			req.reply <- core.Status()
		case opClose:
			core.Release()
			req.reply <- core.Status()
			return
		}
	}
}

func (g *PinnedGuard) send(op guardOp) State {
	reply := make(chan State, 1)
	select {
	case g.reqs <- guardReq{op: op, reply: reply}:
		return <-reply
	case <-g.done:
		return State{Active: false}
	}
}

// Acquire requests ownership of the singleton mutexes on the pinned thread.
func (g *PinnedGuard) Acquire() State {
	return g.send(opAcquire)
}

// Status returns the current lock state from the pinned thread.
func (g *PinnedGuard) Status() State {
	return g.send(opStatus)
}

// Close releases all mutex handles and stops the pinned thread cleanly.
func (g *PinnedGuard) Close() {
	reply := make(chan State, 1)
	select {
	case g.reqs <- guardReq{op: opClose, reply: reply}:
		<-reply
		<-g.done
	case <-g.done:
	}
}

// TryAcquireAppInstance ensures only one visible window runs at a time.
func TryAcquireAppInstance(name string) (uintptr, bool) {
	h, winErr := (WinMutexAPI{}).CreateMutex(name, false)
	if h == 0 {
		return 0, true
	}
	if winErr == ErrAlreadyExists {
		(WinMutexAPI{}).CloseHandle(h)
		return 0, false
	}
	return h, true
}

// ReleaseAppHandle closes the handle returned by TryAcquireAppInstance.
func ReleaseAppHandle(handle uintptr) {
	if handle != 0 {
		(WinMutexAPI{}).CloseHandle(handle)
	}
}
