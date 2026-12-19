// Package provider defines the Sandbox Worker Provider contract (Design Section 6.1).
package provider

import "context"

type WorkerSpec struct {
	RunID           string
	WorkerID        string
	ImageDigest     string
	MemoryLimitMiB  int
	PIDsLimit       int
	ManagedBy       string
	MaxSessions     int
}

type WorkerRef struct {
	WorkerID    string
	ContainerID string
}

type SessionSpec struct {
	RunID          string
	SessionID      string
	ConversationID string
	SchemaName     string
	RoleName       string
	ConfigRef      string
}

type Turn struct {
	TurnID string
	Text   string
}

type TurnResult struct {
	ResponseText string
	ToolEvents   []string
}

type WorkerInspection struct {
	AliveProcesses     int
	ResidualFiles      int
	ActiveDBSessions   int
	ResidualSimulators int
	ActiveLeases       int
}

// Provider abstracts Docker/container lifecycle operations (Design Section 6.1).
type Provider interface {
	Create(ctx context.Context, spec WorkerSpec) (WorkerRef, error)
	StartSession(ctx context.Context, w WorkerRef, spec SessionSpec) error
	SendTurn(ctx context.Context, w WorkerRef, turn Turn) (TurnResult, error)
	Quiesce(ctx context.Context, w WorkerRef) error
	Inspect(ctx context.Context, w WorkerRef) (WorkerInspection, error)
	Destroy(ctx context.Context, w WorkerRef) error
}
