package tests

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/ledger"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/manager"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/reset"
)

type fakeProvider struct {
	mu                sync.Mutex
	created           []string
	destroyed         []string
	activeByWorker    map[string]int
	maxConcurrent     int
	currentConcurrent int
	failInspectOnce   atomic.Bool
	turnDelay         time.Duration
}

func newFakeProvider() *fakeProvider {
	return &fakeProvider{
		activeByWorker: make(map[string]int),
	}
}

func (f *fakeProvider) Create(ctx context.Context, spec provider.WorkerSpec) (provider.WorkerRef, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.created = append(f.created, spec.WorkerID)
	return provider.WorkerRef{WorkerID: spec.WorkerID, ContainerID: "ctr-" + spec.WorkerID}, nil
}

func (f *fakeProvider) StartSession(ctx context.Context, w provider.WorkerRef, spec provider.SessionSpec) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.activeByWorker[w.WorkerID] > 0 {
		return errors.New("double lease on same worker")
	}
	f.activeByWorker[w.WorkerID]++
	f.currentConcurrent++
	if f.currentConcurrent > f.maxConcurrent {
		f.maxConcurrent = f.currentConcurrent
	}
	return nil
}

func (f *fakeProvider) SendTurn(ctx context.Context, w provider.WorkerRef, turn provider.Turn) (provider.TurnResult, error) {
	if f.turnDelay > 0 {
		select {
		case <-time.After(f.turnDelay):
		case <-ctx.Done():
			return provider.TurnResult{}, ctx.Err()
		}
	}
	return provider.TurnResult{ResponseText: "ok:" + turn.Text}, nil
}

func (f *fakeProvider) Quiesce(ctx context.Context, w provider.WorkerRef) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.activeByWorker[w.WorkerID] > 0 {
		f.activeByWorker[w.WorkerID]--
		f.currentConcurrent--
	}
	return nil
}

func (f *fakeProvider) Inspect(ctx context.Context, w provider.WorkerRef) (provider.WorkerInspection, error) {
	if f.failInspectOnce.CompareAndSwap(true, false) {
		return provider.WorkerInspection{ResidualFiles: 1}, nil
	}
	return provider.WorkerInspection{}, nil
}

func (f *fakeProvider) Destroy(ctx context.Context, w provider.WorkerRef) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.destroyed = append(f.destroyed, w.WorkerID)
	return nil
}

func TestParallelWorkerPoolReuseAndLimitT07(t *testing.T) {
	fp := newFakeProvider()
	fp.turnDelay = 10 * time.Millisecond
	resetter := &reset.DefaultResetEngine{Provider: fp}
	mgr := manager.New("sandbox-svc-1", fp, resetter, 5)

	// Reject parallelism > 5 (T07)
	_, err := mgr.ExecuteRun(context.Background(), manager.RunRequest{
		RunID:        "run-too-many",
		ConfigDigest: "sha256-a",
		Parallelism:  6,
	})
	if !errors.Is(err, ledger.ErrGlobalParallelLimit) {
		t.Fatalf("expected ErrGlobalParallelLimit, got %v", err)
	}

	convs := make([]manager.ConversationTask, 6)
	for i := range convs {
		convs[i] = manager.ConversationTask{
			ConversationID: "conv-" + string(rune('a'+i)),
			Turns:          []provider.Turn{{TurnID: "t1", Text: "hello"}},
		}
	}

	outcomes, err := mgr.ExecuteRun(context.Background(), manager.RunRequest{
		RunID:         "run-parallel-3",
		ConfigDigest:  "sha256-fixed",
		ImageDigest:   "img@sha256:123",
		Parallelism:   3,
		Conversations: convs,
	})
	if err != nil {
		t.Fatalf("ExecuteRun failed: %v", err)
	}
	if len(outcomes) != 6 {
		t.Fatalf("expected 6 outcomes, got %d", len(outcomes))
	}
	for _, o := range outcomes {
		if !o.IsolationVerified || o.Err != nil {
			t.Fatalf("unexpected outcome failure: %+v", o)
		}
	}
	if fp.maxConcurrent > 3 {
		t.Fatalf("exceeded requested parallelism 3: max=%d", fp.maxConcurrent)
	}
	if len(fp.created) != 3 {
		t.Fatalf("expected 3 reusable workers created for 6 conversations, got %d", len(fp.created))
	}
	if mgr.Ledger.ActiveWorkerCount() != 0 {
		t.Fatalf("expected 0 active workers after run completion, got %d", mgr.Ledger.ActiveWorkerCount())
	}

	// Idempotent run_id + mismatched digest rejected
	_, err = mgr.ExecuteRun(context.Background(), manager.RunRequest{
		RunID:        "run-parallel-3",
		ConfigDigest: "sha256-different",
		Parallelism:  2,
	})
	if !errors.Is(err, ledger.ErrDuplicateRunDigestMismatch) {
		t.Fatalf("expected ErrDuplicateRunDigestMismatch, got %v", err)
	}
}

func TestResetFailureQuarantinesAndRecreatesWorkerT05T06(t *testing.T) {
	fp := newFakeProvider()
	fp.failInspectOnce.Store(true) // First session fails isolation check (canary residual)
	resetter := &reset.DefaultResetEngine{Provider: fp}
	mgr := manager.New("sandbox-svc-1", fp, resetter, 5)

	outcomes, err := mgr.ExecuteRun(context.Background(), manager.RunRequest{
		RunID:        "run-reset-fail",
		ConfigDigest: "sha256-rf",
		Parallelism:  1,
		Conversations: []manager.ConversationTask{
			{ConversationID: "c1", Turns: []provider.Turn{{TurnID: "t1", Text: "first"}}},
			{ConversationID: "c2", Turns: []provider.Turn{{TurnID: "t1", Text: "second"}}},
		},
	})
	if err != nil {
		t.Fatalf("ExecuteRun failed: %v", err)
	}
	if len(outcomes) != 2 {
		t.Fatalf("expected 2 outcomes, got %d", len(outcomes))
	}
	if !outcomes[0].WorkerQuarantined || outcomes[0].IsolationVerified {
		t.Fatalf("expected first session worker to be quarantined: %+v", outcomes[0])
	}
	if outcomes[1].WorkerQuarantined || !outcomes[1].IsolationVerified {
		t.Fatalf("expected second session to pass on fresh worker: %+v", outcomes[1])
	}
	if outcomes[0].WorkerID == outcomes[1].WorkerID {
		t.Fatalf("quarantined worker %s MUST NOT be reused", outcomes[0].WorkerID)
	}
	if len(fp.created) != 2 || len(fp.destroyed) != 2 {
		t.Fatalf("expected 2 workers created and 2 destroyed, got created=%d destroyed=%d", len(fp.created), len(fp.destroyed))
	}
}

func TestCancellationCleansUpAllWorkersT11(t *testing.T) {
	fp := newFakeProvider()
	fp.turnDelay = 200 * time.Millisecond
	resetter := &reset.DefaultResetEngine{Provider: fp}
	mgr := manager.New("sandbox-svc-1", fp, resetter, 5)

	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		time.Sleep(30 * time.Millisecond)
		cancel()
	}()

	_, err := mgr.ExecuteRun(ctx, manager.RunRequest{
		RunID:        "run-cancel",
		ConfigDigest: "sha256-cancel",
		Parallelism:  2,
		Conversations: []manager.ConversationTask{
			{ConversationID: "c1", Turns: []provider.Turn{{TurnID: "t1", Text: "slow"}}},
			{ConversationID: "c2", Turns: []provider.Turn{{TurnID: "t1", Text: "slow"}}},
		},
	})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
	if mgr.Ledger.ActiveWorkerCount() != 0 {
		t.Fatalf("expected all workers cleaned up on cancel, got %d", mgr.Ledger.ActiveWorkerCount())
	}
}

func TestOrphanReconciliationOnlyCleansOwnResourcesT12(t *testing.T) {
	fp := newFakeProvider()
	resetter := &reset.DefaultResetEngine{Provider: fp}
	mgr := manager.New("sandbox-svc-1", fp, resetter, 5)

	mgr.Ledger.RecordResourceIntent(ledger.ResourceRecord{
		ResourceID: "res-own-orphan",
		WorkerID:   "w-own",
		Type:       "container",
		Locator:    "ctr-own",
		ManagedBy:  "sandbox-svc-1",
		State:      "ACTIVE",
	})
	mgr.Ledger.RecordResourceIntent(ledger.ResourceRecord{
		ResourceID: "res-foreign",
		WorkerID:   "w-other",
		Type:       "container",
		Locator:    "ctr-other",
		ManagedBy:  "other-service",
		State:      "ACTIVE",
	})

	cleaned := mgr.ReconcileOrphans(context.Background())
	if cleaned != 1 {
		t.Fatalf("expected exactly 1 own orphan cleaned, got %d", cleaned)
	}
	if len(fp.destroyed) != 1 || fp.destroyed[0] != "w-own" {
		t.Fatalf("expected only w-own destroyed, got %v", fp.destroyed)
	}
}
