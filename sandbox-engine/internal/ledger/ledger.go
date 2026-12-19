// Package ledger owns the authoritative in-process/persistent Worker & Resource registry
// with generation/lease fencing and orphan recovery (Design Section 6.3 & T12).
package ledger

import (
	"errors"
	"fmt"
	"sync"
	"time"
)

var (
	ErrDuplicateRunDigestMismatch = errors.New("run_id already exists with a different config_digest")
	ErrWorkerNotFound             = errors.New("worker not found")
	ErrLeaseMismatch              = errors.New("worker lease/generation mismatch")
	ErrGlobalParallelLimit        = errors.New("global parallel worker limit exceeded")
)

type WorkerState string

const (
	WorkerCreating       WorkerState = "CREATING"
	WorkerIdle           WorkerState = "IDLE"
	WorkerPreparing      WorkerState = "PREPARING"
	WorkerBusy           WorkerState = "BUSY"
	WorkerCollecting     WorkerState = "COLLECTING"
	WorkerResetting      WorkerState = "RESETTING"
	WorkerVerifying      WorkerState = "VERIFYING"
	WorkerQuarantined    WorkerState = "QUARANTINED"
	WorkerDestroying     WorkerState = "DESTROYING"
	WorkerDestroyed      WorkerState = "DESTROYED"
	WorkerCleanupPending WorkerState = "CLEANUP_PENDING"
)

type WorkerRecord struct {
	WorkerID        string
	RunID           string
	ContainerID     string
	Generation      uint64
	State           WorkerState
	LeaseID         string
	SessionsHandled int
	ManagedBy       string
	LastHeartbeatAt time.Time
	CleanupState    string
}

type ResourceRecord struct {
	ResourceID      string
	RunID           string
	SessionID       string
	WorkerID        string
	Type            string // schema | role | simulator | container | network
	Locator         string
	ManagedBy       string
	Generation      uint64
	State           string // INTENT | ACTIVE | DESTROYED | CLEANUP_PENDING
	CleanupAttempts int
	LastErrorCode   string
}

type Ledger struct {
	mu                sync.Mutex
	serviceOwnerID    string
	maxGlobalParallel int
	runs              map[string]string // run_id -> config_digest
	workers           map[string]*WorkerRecord
	resources         map[string]*ResourceRecord
}

func New(serviceOwnerID string, maxGlobalParallel int) *Ledger {
	if maxGlobalParallel <= 0 {
		maxGlobalParallel = 5
	}
	return &Ledger{
		serviceOwnerID:    serviceOwnerID,
		maxGlobalParallel: maxGlobalParallel,
		runs:              make(map[string]string),
		workers:           make(map[string]*WorkerRecord),
		resources:         make(map[string]*ResourceRecord),
	}
}

// RegisterRun enforces idempotent (run_id + config_digest) registration (Design Section 4.2).
func (l *Ledger) RegisterRun(runID, configDigest string) (alreadyExists bool, err error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if existing, ok := l.runs[runID]; ok {
		if existing != configDigest {
			return false, ErrDuplicateRunDigestMismatch
		}
		return true, nil
	}
	l.runs[runID] = configDigest
	return false, nil
}

// ActiveWorkerCount returns workers holding capacity (including CLEANUP_PENDING per Design 5.1).
func (l *Ledger) ActiveWorkerCount() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	count := 0
	for _, w := range l.workers {
		if w.State != WorkerDestroyed {
			count++
		}
	}
	return count
}

func (l *Ledger) RegisterWorker(w WorkerRecord) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	active := 0
	for _, existing := range l.workers {
		if existing.State != WorkerDestroyed {
			active++
		}
	}
	if active >= l.maxGlobalParallel {
		return fmt.Errorf("%w: active=%d max=%d", ErrGlobalParallelLimit, active, l.maxGlobalParallel)
	}
	cp := w
	if cp.ManagedBy == "" {
		cp.ManagedBy = l.serviceOwnerID
	}
	cp.LastHeartbeatAt = time.Now().UTC()
	l.workers[cp.WorkerID] = &cp
	return nil
}

// AcquireWorkerLease enforces single active lease per worker (T07).
func (l *Ledger) AcquireWorkerLease(workerID, leaseID string) (uint64, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	w, ok := l.workers[workerID]
	if !ok {
		return 0, ErrWorkerNotFound
	}
	if w.State != WorkerIdle || w.LeaseID != "" {
		return 0, fmt.Errorf("%w: worker %s state=%s lease=%s", ErrLeaseMismatch, workerID, w.State, w.LeaseID)
	}
	w.Generation++
	w.LeaseID = leaseID
	w.State = WorkerPreparing
	w.LastHeartbeatAt = time.Now().UTC()
	return w.Generation, nil
}

func (l *Ledger) TransitionWorker(workerID, leaseID string, generation uint64, next WorkerState) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	w, ok := l.workers[workerID]
	if !ok {
		return ErrWorkerNotFound
	}
	if leaseID != "" && (w.LeaseID != leaseID || w.Generation != generation) {
		return ErrLeaseMismatch
	}
	w.State = next
	if next == WorkerIdle {
		w.LeaseID = ""
		w.SessionsHandled++
	}
	if next == WorkerDestroyed {
		w.LeaseID = ""
		w.CleanupState = "CLEAN"
	}
	w.LastHeartbeatAt = time.Now().UTC()
	return nil
}

func (l *Ledger) GetWorker(workerID string) (WorkerRecord, bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	w, ok := l.workers[workerID]
	if !ok {
		return WorkerRecord{}, false
	}
	return *w, true
}

func (l *Ledger) RecordResourceIntent(r ResourceRecord) {
	l.mu.Lock()
	defer l.mu.Unlock()
	cp := r
	if cp.ManagedBy == "" {
		cp.ManagedBy = l.serviceOwnerID
	}
	if cp.State == "" {
		cp.State = "INTENT"
	}
	l.resources[cp.ResourceID] = &cp
}

func (l *Ledger) MarkResourceState(resourceID, state, errCode string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if r, ok := l.resources[resourceID]; ok {
		r.State = state
		r.LastErrorCode = errCode
		if state == "CLEANUP_PENDING" {
			r.CleanupAttempts++
		}
	}
}

// FindOrphanedResources returns ONLY resources owned by this serviceOwnerID that are not DESTROYED (T12).
func (l *Ledger) FindOrphanedResources() []ResourceRecord {
	l.mu.Lock()
	defer l.mu.Unlock()
	var out []ResourceRecord
	for _, r := range l.resources {
		if r.ManagedBy == l.serviceOwnerID && r.State != "DESTROYED" {
			out = append(out, *r)
		}
	}
	return out
}

func (l *Ledger) AllResources() []ResourceRecord {
	l.mu.Lock()
	defer l.mu.Unlock()
	out := make([]ResourceRecord, 0, len(l.resources))
	for _, r := range l.resources {
		out = append(out, *r)
	}
	return out
}
