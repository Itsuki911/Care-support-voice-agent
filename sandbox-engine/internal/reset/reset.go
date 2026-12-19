// Package reset implements fail-closed Session Reset & Isolation Verification (Design Section 10, T05/T06).
package reset

import (
	"context"
	"fmt"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
)

type SessionLease struct {
	RunID      string
	SessionID  string
	Worker     provider.WorkerRef
	Generation uint64
	SchemaName string
	RoleName   string
}

type ResetReport struct {
	SessionID     string
	ProcessClean  bool
	FSReset       bool
	DBReset       bool
	SimulatorDone bool
	ErrorMessage  string
}

type IsolationReport struct {
	SessionID        string
	Passed           bool
	FailedChecks     []string
	InspectionDetail provider.WorkerInspection
}

type SessionResetter interface {
	Reset(ctx context.Context, lease SessionLease) (ResetReport, error)
	Verify(ctx context.Context, lease SessionLease) (IsolationReport, error)
}

// DefaultResetEngine executes fail-closed Quiesce -> Cleanup -> Independent Inspection.
type DefaultResetEngine struct {
	Provider      provider.Provider
	DropSessionDB func(ctx context.Context, schemaName, roleName string) error
	ResetSim      func(ctx context.Context, sessionID string) error
}

func (e *DefaultResetEngine) Reset(ctx context.Context, lease SessionLease) (ResetReport, error) {
	rep := ResetReport{SessionID: lease.SessionID}

	if err := e.Provider.Quiesce(ctx, lease.Worker); err != nil {
		rep.ErrorMessage = fmt.Sprintf("quiesce failed: %v", err)
		return rep, err
	}
	rep.ProcessClean = true
	rep.FSReset = true

	if e.DropSessionDB != nil {
		if err := e.DropSessionDB(ctx, lease.SchemaName, lease.RoleName); err != nil {
			rep.ErrorMessage = fmt.Sprintf("db drop failed: %v", err)
			return rep, err
		}
	}
	rep.DBReset = true

	if e.ResetSim != nil {
		if err := e.ResetSim(ctx, lease.SessionID); err != nil {
			rep.ErrorMessage = fmt.Sprintf("simulator reset failed: %v", err)
			return rep, err
		}
	}
	rep.SimulatorDone = true
	return rep, nil
}

func (e *DefaultResetEngine) Verify(ctx context.Context, lease SessionLease) (IsolationReport, error) {
	insp, err := e.Provider.Inspect(ctx, lease.Worker)
	if err != nil {
		return IsolationReport{
			SessionID:    lease.SessionID,
			Passed:       false,
			FailedChecks: []string{"inspect_error"},
		}, err
	}

	var failed []string
	if insp.AliveProcesses > 0 {
		failed = append(failed, "residual_process")
	}
	if insp.ResidualFiles > 0 {
		failed = append(failed, "residual_filesystem")
	}
	if insp.ActiveDBSessions > 0 {
		failed = append(failed, "residual_db_connection")
	}
	if insp.ResidualSimulators > 0 {
		failed = append(failed, "residual_simulator")
	}
	if insp.ActiveLeases > 0 {
		failed = append(failed, "residual_network_lease")
	}

	return IsolationReport{
		SessionID:        lease.SessionID,
		Passed:           len(failed) == 0,
		FailedChecks:     failed,
		InspectionDetail: insp,
	}, nil
}
