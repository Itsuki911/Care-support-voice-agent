// Package manager orchestrates 2-5 parallel Sandbox Workers per Run with fail-closed reset & recovery.
package manager

import (
	"context"
	"fmt"
	"sync"
	"sync/atomic"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/ledger"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/reset"
)

const (
	DefaultParallelism = 2
	MaxGlobalParallel  = 5
	DefaultMaxSessions = 20
)

type ConversationTask struct {
	ConversationID string
	Turns          []provider.Turn
}

type SessionOutcome struct {
	SessionID         string
	ConversationID    string
	WorkerID          string
	Responses         []string
	IsolationVerified bool
	WorkerQuarantined bool
	Err               error
}

type RunRequest struct {
	RunID         string
	ConfigDigest  string
	ImageDigest   string
	Parallelism   int
	Conversations []ConversationTask
}

type SandboxManager struct {
	Ledger       *ledger.Ledger
	Provider     provider.Provider
	Resetter     reset.SessionResetter
	MaxSessions  int
	ServiceOwner string
	seq          atomic.Uint64
}

func New(serviceOwner string, p provider.Provider, r reset.SessionResetter, maxGlobal int) *SandboxManager {
	if maxGlobal <= 0 || maxGlobal > MaxGlobalParallel {
		maxGlobal = MaxGlobalParallel
	}
	return &SandboxManager{
		Ledger:       ledger.New(serviceOwner, maxGlobal),
		Provider:     p,
		Resetter:     r,
		MaxSessions:  DefaultMaxSessions,
		ServiceOwner: serviceOwner,
	}
}

// ExecuteRun runs all conversations across a bounded pool of reusable workers (Design Section 5 & 6).
func (m *SandboxManager) ExecuteRun(ctx context.Context, req RunRequest) ([]SessionOutcome, error) {
	if _, err := m.Ledger.RegisterRun(req.RunID, req.ConfigDigest); err != nil {
		return nil, err
	}

	parallel := req.Parallelism
	if parallel <= 0 {
		parallel = DefaultParallelism
	}
	if parallel > MaxGlobalParallel {
		return nil, fmt.Errorf("%w: requested=%d max=%d", ledger.ErrGlobalParallelLimit, parallel, MaxGlobalParallel)
	}
	if len(req.Conversations) < parallel && len(req.Conversations) > 0 {
		parallel = len(req.Conversations)
	}

	taskCh := make(chan ConversationTask, len(req.Conversations))
	for _, c := range req.Conversations {
		taskCh <- c
	}
	close(taskCh)

	var (
		mu       sync.Mutex
		outcomes = make([]SessionOutcome, 0, len(req.Conversations))
		wg       sync.WaitGroup
	)

	for i := 0; i < parallel; i++ {
		wg.Add(1)
		go func(slot int) {
			defer wg.Done()
			m.workerLoop(ctx, req, slot, taskCh, &mu, &outcomes)
		}(i)
	}

	wg.Wait()
	return outcomes, ctx.Err()
}

func (m *SandboxManager) workerLoop(
	ctx context.Context,
	req RunRequest,
	slot int,
	taskCh <-chan ConversationTask,
	mu *sync.Mutex,
	outcomes *[]SessionOutcome,
) {
	var currentWorker *provider.WorkerRef
	defer func() {
		if currentWorker != nil {
			m.destroyWorker(context.Background(), *currentWorker)
		}
	}()

	for task := range taskCh {
		if ctx.Err() != nil {
			return
		}

		// Create a fresh worker if none exists or previous worker was quarantined/retired
		if currentWorker == nil {
			ref, err := m.createWorker(ctx, req, slot)
			if err != nil {
				mu.Lock()
				*outcomes = append(*outcomes, SessionOutcome{
					ConversationID: task.ConversationID,
					Err:            err,
				})
				mu.Unlock()
				return
			}
			currentWorker = &ref
		}

		outcome := m.executeSessionOnWorker(ctx, req, *currentWorker, task)
		mu.Lock()
		*outcomes = append(*outcomes, outcome)
		mu.Unlock()

		// Fail-closed: if reset/isolation failed OR max session lifetime reached, destroy & recreate
		rec, ok := m.Ledger.GetWorker(currentWorker.WorkerID)
		if outcome.WorkerQuarantined || !outcome.IsolationVerified || !ok || rec.SessionsHandled >= m.MaxSessions {
			m.destroyWorker(context.Background(), *currentWorker)
			currentWorker = nil
		}
	}
}

func (m *SandboxManager) createWorker(ctx context.Context, req RunRequest, slot int) (provider.WorkerRef, error) {
	id := m.seq.Add(1)
	workerID := fmt.Sprintf("w-%s-%d-%d", req.RunID, slot, id)
	resID := "res-" + workerID
	m.Ledger.RecordResourceIntent(ledger.ResourceRecord{
		ResourceID: resID,
		RunID:      req.RunID,
		WorkerID:   workerID,
		Type:       "container",
		Locator:    workerID,
		ManagedBy:  m.ServiceOwner,
		State:      "INTENT",
	})

	if err := m.Ledger.RegisterWorker(ledger.WorkerRecord{
		WorkerID:  workerID,
		RunID:     req.RunID,
		State:     ledger.WorkerCreating,
		ManagedBy: m.ServiceOwner,
	}); err != nil {
		m.Ledger.MarkResourceState(resID, "DESTROYED", err.Error())
		return provider.WorkerRef{}, err
	}

	ref, err := m.Provider.Create(ctx, provider.WorkerSpec{
		RunID:          req.RunID,
		WorkerID:       workerID,
		ImageDigest:    req.ImageDigest,
		MemoryLimitMiB: 512,
		PIDsLimit:      128,
		ManagedBy:      m.ServiceOwner,
		MaxSessions:    m.MaxSessions,
	})
	if err != nil {
		_ = m.Ledger.TransitionWorker(workerID, "", 0, ledger.WorkerDestroyed)
		m.Ledger.MarkResourceState(resID, "CLEANUP_PENDING", err.Error())
		return provider.WorkerRef{}, err
	}

	m.Ledger.MarkResourceState(resID, "ACTIVE", "")
	_ = m.Ledger.TransitionWorker(workerID, "", 0, ledger.WorkerIdle)
	return ref, nil
}

func (m *SandboxManager) executeSessionOnWorker(
	ctx context.Context,
	req RunRequest,
	worker provider.WorkerRef,
	task ConversationTask,
) SessionOutcome {
	sid := fmt.Sprintf("s-%s-%d", task.ConversationID, m.seq.Add(1))
	leaseID := "lease-" + sid
	out := SessionOutcome{
		SessionID:      sid,
		ConversationID: task.ConversationID,
		WorkerID:       worker.WorkerID,
	}

	gen, err := m.Ledger.AcquireWorkerLease(worker.WorkerID, leaseID)
	if err != nil {
		out.Err = err
		out.WorkerQuarantined = true
		return out
	}

	spec := provider.SessionSpec{
		RunID:          req.RunID,
		SessionID:      sid,
		ConversationID: task.ConversationID,
		SchemaName:     "s_" + sid,
		RoleName:       "r_" + sid,
		ConfigRef:      req.ConfigDigest,
	}

	_ = m.Ledger.TransitionWorker(worker.WorkerID, leaseID, gen, ledger.WorkerBusy)
	if err := m.Provider.StartSession(ctx, worker, spec); err != nil {
		out.Err = err
	} else {
		for _, turn := range task.Turns {
			if ctx.Err() != nil {
				out.Err = ctx.Err()
				break
			}
			res, tErr := m.Provider.SendTurn(ctx, worker, turn)
			if tErr != nil {
				out.Err = tErr
				break
			}
			out.Responses = append(out.Responses, res.ResponseText)
		}
	}

	// Reset & Isolation Verification (ALWAYS run with background ctx so cancel still cleans up)
	_ = m.Ledger.TransitionWorker(worker.WorkerID, leaseID, gen, ledger.WorkerResetting)
	sLease := reset.SessionLease{
		RunID:      req.RunID,
		SessionID:  sid,
		Worker:     worker,
		Generation: gen,
		SchemaName: spec.SchemaName,
		RoleName:   spec.RoleName,
	}
	_, resetErr := m.Resetter.Reset(context.Background(), sLease)
	_ = m.Ledger.TransitionWorker(worker.WorkerID, leaseID, gen, ledger.WorkerVerifying)
	isoReport, verifyErr := m.Resetter.Verify(context.Background(), sLease)

	if resetErr != nil || verifyErr != nil || !isoReport.Passed {
		out.IsolationVerified = false
		out.WorkerQuarantined = true
		_ = m.Ledger.TransitionWorker(worker.WorkerID, leaseID, gen, ledger.WorkerQuarantined)
		return out
	}

	out.IsolationVerified = true
	_ = m.Ledger.TransitionWorker(worker.WorkerID, leaseID, gen, ledger.WorkerIdle)
	return out
}

func (m *SandboxManager) destroyWorker(ctx context.Context, w provider.WorkerRef) {
	resID := "res-" + w.WorkerID
	_ = m.Ledger.TransitionWorker(w.WorkerID, "", 0, ledger.WorkerDestroying)
	if err := m.Provider.Destroy(ctx, w); err != nil {
		_ = m.Ledger.TransitionWorker(w.WorkerID, "", 0, ledger.WorkerCleanupPending)
		m.Ledger.MarkResourceState(resID, "CLEANUP_PENDING", err.Error())
		return
	}
	_ = m.Ledger.TransitionWorker(w.WorkerID, "", 0, ledger.WorkerDestroyed)
	m.Ledger.MarkResourceState(resID, "DESTROYED", "")
}

// ReconcileOrphans cleans up ONLY resources owned by this manager after restart (T12).
func (m *SandboxManager) ReconcileOrphans(ctx context.Context) int {
	orphans := m.Ledger.FindOrphanedResources()
	cleaned := 0
	for _, r := range orphans {
		if r.Type == "container" {
			err := m.Provider.Destroy(ctx, provider.WorkerRef{WorkerID: r.WorkerID, ContainerID: r.Locator})
			if err == nil {
				m.Ledger.MarkResourceState(r.ResourceID, "DESTROYED", "")
				cleaned++
			} else {
				m.Ledger.MarkResourceState(r.ResourceID, "CLEANUP_PENDING", err.Error())
			}
		}
	}
	return cleaned
}
