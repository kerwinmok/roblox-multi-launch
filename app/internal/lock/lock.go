package lock

// SingletonNames are the Windows named synchronization objects checked by the official Roblox client.
var SingletonNames = []string{
	"ROBLOX_singletonEvent",
	"ROBLOX_singletonMutex",
}

const (
	ErrAccessDenied  uint32 = 5
	ErrInvalidHandle uint32 = 6
	ErrAlreadyExists uint32 = 183
)

// MutexAPI abstracts kernel32 mutex operations so CoreLock can be tested on any OS.
type MutexAPI interface {
	CreateMutex(name string, initialOwner bool) (uintptr, uint32)
	ReleaseMutex(handle uintptr) bool
	CloseHandle(handle uintptr) bool
}

// State summarizes the current lock status and the text displayed in the window.
type State struct {
	Active       bool
	Held         []string
	Blocked      []string
	Title        string
	StatusTag    string
	Subtitle     string
	Instructions []string
	Footer       string
}

type heldHandle struct {
	handle uintptr
	owned  bool
}

// CoreLock atomically acquires and holds the singleton mutexes inside this process.
type CoreLock struct {
	api     MutexAPI
	names   []string
	handles map[string]heldHandle
}

// NewCoreLock constructs a CoreLock using the provided MutexAPI and object names.
func NewCoreLock(api MutexAPI, names []string) *CoreLock {
	if len(names) == 0 {
		names = SingletonNames
	}
	copied := make([]string, len(names))
	copy(copied, names)
	return &CoreLock{
		api:     api,
		names:   copied,
		handles: make(map[string]heldHandle, len(copied)),
	}
}

func (l *CoreLock) buildState(blocked []string) State {
	held := make([]string, 0, len(l.handles))
	for _, name := range l.names {
		if _, ok := l.handles[name]; ok {
			held = append(held, name)
		}
	}
	active := len(l.handles) == len(l.names) && len(blocked) == 0
	if active {
		instructions := []string{
			"Launch from a new browser window or profile",
			"Or open Microsoft Store + a browser account",
		}
		return State{
			Active:       true,
			Held:         held,
			Title:        "Multiple Instances",
			StatusTag:    "ACTIVE",
			Subtitle:     instructions[0] + "\n" + instructions[1],
			Instructions: instructions,
			Footer:       "Keep open while playing  ·  Drag anywhere  ·  Close from taskbar",
		}
	}
	instructions := []string{
		"Close any open Roblox window once",
		"Turns green automatically when ready",
	}
	return State{
		Active:       false,
		Held:         held,
		Blocked:      blocked,
		Title:        "Close Roblox First",
		StatusTag:    "WAITING",
		Subtitle:     instructions[0] + "\n" + instructions[1],
		Instructions: instructions,
		Footer:       "Checking automatically  ·  Drag anywhere  ·  Close from taskbar",
	}
}

// Acquire tries to create and own every singleton mutex atomically.
// If any mutex is blocked by an already-open client, partial handles from this
// attempt are rolled back so the lock is never left half-acquired.
func (l *CoreLock) Acquire() State {
	var blocked []string
	var newlyAdded []string

	for _, name := range l.names {
		if _, exists := l.handles[name]; exists {
			continue
		}
		h, winErr := l.api.CreateMutex(name, true)
		if h != 0 {
			owned := winErr != ErrAlreadyExists
			l.handles[name] = heldHandle{handle: h, owned: owned}
			newlyAdded = append(newlyAdded, name)
			continue
		}
		blocked = append(blocked, name)
	}

	if len(blocked) > 0 && len(newlyAdded) > 0 {
		for _, name := range newlyAdded {
			entry := l.handles[name]
			delete(l.handles, name)
			if entry.owned {
				l.api.ReleaseMutex(entry.handle)
			}
			l.api.CloseHandle(entry.handle)
		}
	}

	return l.buildState(blocked)
}

// Status returns the current lock state without attempting new acquisitions.
func (l *CoreLock) Status() State {
	return l.buildState(nil)
}

// Release frees and closes all mutex handles currently held by this lock.
func (l *CoreLock) Release() {
	for _, name := range l.names {
		entry, ok := l.handles[name]
		if !ok {
			continue
		}
		delete(l.handles, name)
		if entry.owned {
			l.api.ReleaseMutex(entry.handle)
		}
		l.api.CloseHandle(entry.handle)
	}
}
