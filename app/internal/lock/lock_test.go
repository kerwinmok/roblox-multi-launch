package lock

import (
	"reflect"
	"strings"
	"testing"
)

type fakeMutexAPI struct {
	responses map[string]struct {
		h   uintptr
		err uint32
	}
	created  []string
	released []uintptr
	closed   []uintptr
	next     uintptr
}

func newFakeAPI() *fakeMutexAPI {
	return &fakeMutexAPI{
		responses: make(map[string]struct {
			h   uintptr
			err uint32
		}),
		next: 100,
	}
}

func (f *fakeMutexAPI) CreateMutex(name string, initialOwner bool) (uintptr, uint32) {
	f.created = append(f.created, name)
	if resp, ok := f.responses[name]; ok {
		return resp.h, resp.err
	}
	h := f.next
	f.next++
	return h, 0
}

func (f *fakeMutexAPI) ReleaseMutex(handle uintptr) bool {
	f.released = append(f.released, handle)
	return true
}

func (f *fakeMutexAPI) CloseHandle(handle uintptr) bool {
	f.closed = append(f.closed, handle)
	return true
}

func TestAcquireIdempotentAndRelease(t *testing.T) {
	api := newFakeAPI()
	cl := NewCoreLock(api, SingletonNames)

	st := cl.Acquire()
	if !st.Active {
		t.Fatalf("expected active state, got %+v", st)
	}
	if !reflect.DeepEqual(st.Held, SingletonNames) {
		t.Fatalf("held = %v, want %v", st.Held, SingletonNames)
	}
	if st.Title != "Multiple Instances" {
		t.Fatalf("unexpected title: %q", st.Title)
	}
	if st.StatusTag != "ACTIVE" {
		t.Fatalf("unexpected status tag: %q", st.StatusTag)
	}
	if len(st.Instructions) != 2 {
		t.Fatalf("expected 2 instructions, got %v", st.Instructions)
	}
	joined := strings.Join(st.Instructions, " ")
	if !strings.Contains(joined, "browser window or profile") || !strings.Contains(joined, "Microsoft Store") {
		t.Fatalf("expected browser & Microsoft Store instructions, got %q", joined)
	}
	if strings.Contains(st.Footer, "(X)") || !strings.Contains(strings.ToLower(st.Footer), "taskbar") {
		t.Fatalf("unexpected footer: %q", st.Footer)
	}

	// Second acquire is a no-op.
	st2 := cl.Acquire()
	if !st2.Active || len(api.created) != 2 {
		t.Fatalf("expected idempotent acquire, created=%v state=%+v", api.created, st2)
	}

	cl.Release()
	if !reflect.DeepEqual(api.released, []uintptr{100, 101}) {
		t.Fatalf("released = %v, want [100 101]", api.released)
	}
	if !reflect.DeepEqual(api.closed, []uintptr{100, 101}) {
		t.Fatalf("closed = %v, want [100 101]", api.closed)
	}
	if cl.Status().Active {
		t.Fatalf("expected inactive after release")
	}
}

func TestAlreadyExistsSkipsReleaseMutex(t *testing.T) {
	api := newFakeAPI()
	api.responses["ROBLOX_singletonEvent"] = struct {
		h   uintptr
		err uint32
	}{h: 200, err: ErrAlreadyExists}
	api.responses["ROBLOX_singletonMutex"] = struct {
		h   uintptr
		err uint32
	}{h: 201, err: 0}

	cl := NewCoreLock(api, SingletonNames)
	if !cl.Acquire().Active {
		t.Fatalf("expected active state when mutex already exists")
	}
	cl.Release()

	if !reflect.DeepEqual(api.released, []uintptr{201}) {
		t.Fatalf("released = %v, want [201]", api.released)
	}
	if !reflect.DeepEqual(api.closed, []uintptr{200, 201}) {
		t.Fatalf("closed = %v, want [200 201]", api.closed)
	}
}

func TestAtomicRollbackAndRetry(t *testing.T) {
	api := newFakeAPI()
	api.responses["ROBLOX_singletonEvent"] = struct {
		h   uintptr
		err uint32
	}{h: 300, err: 0}
	api.responses["ROBLOX_singletonMutex"] = struct {
		h   uintptr
		err uint32
	}{h: 0, err: ErrInvalidHandle}

	cl := NewCoreLock(api, SingletonNames)
	st := cl.Acquire()
	if st.Active {
		t.Fatalf("expected inactive when second mutex is blocked")
	}
	if st.StatusTag != "WAITING" {
		t.Fatalf("expected WAITING status tag, got %q", st.StatusTag)
	}
	if len(st.Instructions) != 2 || !strings.Contains(strings.ToLower(st.Instructions[0]), "close") {
		t.Fatalf("unexpected waiting instructions: %v", st.Instructions)
	}
	if strings.Contains(st.Footer, "(X)") || !strings.Contains(strings.ToLower(st.Footer), "taskbar") {
		t.Fatalf("unexpected waiting footer: %q", st.Footer)
	}
	if len(st.Held) != 0 {
		t.Fatalf("expected partial handle rolled back, held=%v", st.Held)
	}
	if !reflect.DeepEqual(api.released, []uintptr{300}) || !reflect.DeepEqual(api.closed, []uintptr{300}) {
		t.Fatalf("expected partial handle released+closed, released=%v closed=%v", api.released, api.closed)
	}
	if !reflect.DeepEqual(st.Blocked, []string{"ROBLOX_singletonMutex"}) {
		t.Fatalf("blocked = %v, want [ROBLOX_singletonMutex]", st.Blocked)
	}

	// Clear blocker and retry.
	delete(api.responses, "ROBLOX_singletonMutex")
	stRetry := cl.Acquire()
	if !stRetry.Active {
		t.Fatalf("expected active after retry, got %+v", stRetry)
	}
	cl.Release()
}
