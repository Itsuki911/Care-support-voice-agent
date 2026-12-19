// Package server exposes the SandboxEngine control API (aligned with protocols/proto/sandbox/v1/sandbox.proto)
// protected by constant-time Bearer service authentication.
package server

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"net/http"
	"sync"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/ledger"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/manager"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
)

type ConversationSpec struct {
	ConversationID string `json:"conversation_id"`
	InputRef       string `json:"input_ref"`
	ScenarioRef    string `json:"scenario_ref"`
}

type StartRunRequest struct {
	RunID          string             `json:"run_id"`
	ConfigDigest   string             `json:"config_digest"`
	AgentVersionID string             `json:"agent_version_id"`
	Parallelism    uint32             `json:"parallelism"`
	Conversations  []ConversationSpec `json:"conversations"`
}

type RunStatus struct {
	RunID     string `json:"run_id"`
	State     string `json:"state"`
	Completed uint32 `json:"completed"`
	Total     uint32 `json:"total"`
}

type StopRunRequest struct {
	RunID  string `json:"run_id"`
	Reason string `json:"reason"`
}

type ArtifactAckRequest struct {
	RunID     string `json:"run_id"`
	SessionID string `json:"session_id"`
	Digest    string `json:"digest"`
}

type runEntry struct {
	status RunStatus
	cancel context.CancelFunc
}

type ControlServer struct {
	manager      *manager.SandboxManager
	serviceToken string

	mu   sync.Mutex
	runs map[string]*runEntry
	acks map[string]string // run_id:session_id -> digest
}

func New(mgr *manager.SandboxManager, serviceToken string) *ControlServer {
	return &ControlServer{
		manager:      mgr,
		serviceToken: serviceToken,
		runs:         make(map[string]*runEntry),
		acks:         make(map[string]string),
	}
}

func (s *ControlServer) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", s.handleHealth)
	mux.HandleFunc("POST /sandbox.v1.SandboxEngine/StartRun", s.withAuth(s.handleStartRun))
	mux.HandleFunc("POST /sandbox.v1.SandboxEngine/GetRun", s.withAuth(s.handleGetRun))
	mux.HandleFunc("POST /sandbox.v1.SandboxEngine/StopRun", s.withAuth(s.handleStopRun))
	mux.HandleFunc("POST /sandbox.v1.SandboxEngine/AckArtifact", s.withAuth(s.handleAckArtifact))
	return mux
}

func (s *ControlServer) withAuth(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if s.serviceToken == "" {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "service token not configured"})
			return
		}
		got := r.Header.Get("Authorization")
		want := "Bearer " + s.serviceToken
		if len(got) != len(want) || subtle.ConstantTimeCompare([]byte(got), []byte(want)) != 1 {
			writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "unauthorized"})
			return
		}
		next(w, r)
	}
}

func (s *ControlServer) handleHealth(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":         "ok",
		"active_workers": s.manager.Ledger.ActiveWorkerCount(),
	})
}

func (s *ControlServer) handleStartRun(w http.ResponseWriter, r *http.Request) {
	var req StartRunRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid json"})
		return
	}
	if req.RunID == "" || req.ConfigDigest == "" {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "run_id and config_digest required"})
		return
	}

	already, err := s.manager.Ledger.RegisterRun(req.RunID, req.ConfigDigest)
	if err != nil {
		if errors.Is(err, ledger.ErrDuplicateRunDigestMismatch) {
			writeJSON(w, http.StatusConflict, map[string]string{"error": err.Error()})
			return
		}
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	if already {
		writeJSON(w, http.StatusOK, map[string]string{"run_id": req.RunID})
		return
	}

	convs := make([]manager.ConversationTask, 0, len(req.Conversations))
	for _, c := range req.Conversations {
		convs = append(convs, manager.ConversationTask{
			ConversationID: c.ConversationID,
			Turns:          []provider.Turn{{TurnID: "t0", Text: c.InputRef}},
		})
	}

	runCtx, cancel := context.WithCancel(context.Background())
	s.mu.Lock()
	s.runs[req.RunID] = &runEntry{
		status: RunStatus{
			RunID: req.RunID,
			State: "RUNNING",
			Total: uint32(len(convs)),
		},
		cancel: cancel,
	}
	s.mu.Unlock()

	go func() {
		defer cancel()
		outcomes, execErr := s.manager.ExecuteRun(runCtx, manager.RunRequest{
			RunID:         req.RunID,
			ConfigDigest:  req.ConfigDigest,
			ImageDigest:   req.AgentVersionID,
			Parallelism:   int(req.Parallelism),
			Conversations: convs,
		})
		s.mu.Lock()
		defer s.mu.Unlock()
		if entry, ok := s.runs[req.RunID]; ok {
			entry.status.Completed = uint32(len(outcomes))
			if errors.Is(execErr, context.Canceled) {
				entry.status.State = "CANCELLED"
			} else if execErr != nil {
				entry.status.State = "FAILED"
			} else {
				entry.status.State = "COMPLETED"
			}
		}
	}()

	writeJSON(w, http.StatusOK, map[string]string{"run_id": req.RunID})
}

func (s *ControlServer) handleGetRun(w http.ResponseWriter, r *http.Request) {
	var req struct {
		RunID string `json:"run_id"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid json"})
		return
	}
	s.mu.Lock()
	entry, ok := s.runs[req.RunID]
	var st RunStatus
	if ok {
		st = entry.status
	}
	s.mu.Unlock()
	if !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "run not found"})
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *ControlServer) handleStopRun(w http.ResponseWriter, r *http.Request) {
	var req StopRunRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid json"})
		return
	}
	s.mu.Lock()
	entry, ok := s.runs[req.RunID]
	if ok {
		if entry.status.State == "RUNNING" {
			entry.status.State = "STOPPING"
		}
		if entry.cancel != nil {
			entry.cancel()
		}
	}
	var st RunStatus
	if ok {
		st = entry.status
	}
	s.mu.Unlock()
	if !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "run not found"})
		return
	}
	writeJSON(w, http.StatusOK, st)
}

func (s *ControlServer) handleAckArtifact(w http.ResponseWriter, r *http.Request) {
	var req ArtifactAckRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid json"})
		return
	}
	if req.RunID == "" || req.SessionID == "" || req.Digest == "" {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "run_id, session_id, digest required"})
		return
	}
	s.mu.Lock()
	s.acks[req.RunID+":"+req.SessionID] = req.Digest
	s.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]bool{"accepted": true})
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}
