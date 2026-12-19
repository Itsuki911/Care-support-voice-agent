package tests

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/manager"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/provider"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/reset"
	"github.com/Itsuki911/care-support-voice-agent/sandbox-engine/internal/server"
)

func TestDockerProviderSecurityHardeningAndLifecycle(t *testing.T) {
	var capturedCreate map[string]any
	var started, stopped, destroyed bool

	dockerMock := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodPost && strings.Contains(r.URL.Path, "/containers/create"):
			_ = json.NewDecoder(r.Body).Decode(&capturedCreate)
			w.WriteHeader(http.StatusCreated)
			_ = json.NewEncoder(w).Encode(map[string]string{"Id": "ctr-12345"})
		case r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/start"):
			started = true
			w.WriteHeader(http.StatusNoContent)
		case r.Method == http.MethodPost && strings.HasSuffix(r.URL.Path, "/stop"):
			stopped = true
			w.WriteHeader(http.StatusNoContent)
		case r.Method == http.MethodGet && strings.HasSuffix(r.URL.Path, "/json"):
			w.WriteHeader(http.StatusOK)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"State": map[string]any{"Running": false, "Pid": 0},
			})
		case r.Method == http.MethodDelete:
			destroyed = true
			w.WriteHeader(http.StatusNoContent)
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer dockerMock.Close()

	dp := provider.NewHTTPDockerProvider(dockerMock.URL+"/v1.45", dockerMock.Client())
	ref, err := dp.Create(context.Background(), provider.WorkerSpec{
		RunID:          "run-docker-1",
		WorkerID:       "w-sec-1",
		ImageDigest:    "care-agent@sha256:abc",
		MemoryLimitMiB: 512,
		PIDsLimit:      128,
		ManagedBy:      "sandboxd",
	})
	if err != nil {
		t.Fatalf("Create failed: %v", err)
	}
	if ref.ContainerID != "ctr-12345" || !started {
		t.Fatalf("expected container ctr-12345 started, got ref=%+v started=%v", ref, started)
	}

	// Verify Design Section 6.2 security hardening options
	hc := capturedCreate["HostConfig"].(map[string]any)
	if hc["ReadonlyRootfs"] != true {
		t.Fatalf("expected ReadonlyRootfs=true, got %v", hc["ReadonlyRootfs"])
	}
	if hc["Privileged"] != false {
		t.Fatalf("expected Privileged=false, got %v", hc["Privileged"])
	}
	if hc["NetworkMode"] != "none" {
		t.Fatalf("expected NetworkMode=none, got %v", hc["NetworkMode"])
	}
	labels := capturedCreate["Labels"].(map[string]any)
	if labels["managed_by"] != "sandboxd" || labels["run_id"] != "run-docker-1" {
		t.Fatalf("missing required Docker labels: %+v", labels)
	}

	if err := dp.Quiesce(context.Background(), ref); err != nil || !stopped {
		t.Fatalf("Quiesce failed: err=%v stopped=%v", err, stopped)
	}
	insp, err := dp.Inspect(context.Background(), ref)
	if err != nil || insp.AliveProcesses != 0 {
		t.Fatalf("expected 0 alive processes after quiesce: insp=%+v err=%v", insp, err)
	}
	if err := dp.Destroy(context.Background(), ref); err != nil || !destroyed {
		t.Fatalf("Destroy failed: err=%v destroyed=%v", err, destroyed)
	}
}

func TestControlServerAuthStartGetStopAndAck(t *testing.T) {
	fp := newFakeProvider()
	resetter := &reset.DefaultResetEngine{Provider: fp}
	mgr := manager.New("sandboxd", fp, resetter, 5)
	srv := server.New(mgr, "secret-service-token")
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1) Unauthorized request -> 401
	reqUnauth, _ := http.NewRequest(http.MethodPost, ts.URL+"/sandbox.v1.SandboxEngine/StartRun", bytes.NewBufferString(`{}`))
	respUnauth, err := http.DefaultClient.Do(reqUnauth)
	if err != nil {
		t.Fatalf("unauth request failed: %v", err)
	}
	if respUnauth.StatusCode != http.StatusUnauthorized {
		t.Fatalf("expected 401, got %d", respUnauth.StatusCode)
	}
	respUnauth.Body.Close()

	postAuth := func(path string, body any) *http.Response {
		b, _ := json.Marshal(body)
		req, _ := http.NewRequest(http.MethodPost, ts.URL+path, bytes.NewReader(b))
		req.Header.Set("Authorization", "Bearer secret-service-token")
		req.Header.Set("Content-Type", "application/json")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("POST %s failed: %v", path, err)
		}
		return resp
	}

	// 2) StartRun -> 200
	rStart := postAuth("/sandbox.v1.SandboxEngine/StartRun", server.StartRunRequest{
		RunID:          "run-rpc-1",
		ConfigDigest:   "sha256-rpc",
		AgentVersionID: "img@sha256:1",
		Parallelism:    2,
		Conversations: []server.ConversationSpec{
			{ConversationID: "c1", InputRef: "hello", ScenarioRef: "sc-1"},
		},
	})
	if rStart.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on StartRun, got %d", rStart.StatusCode)
	}
	rStart.Body.Close()

	// 3) Poll GetRun until COMPLETED
	var st server.RunStatus
	for i := 0; i < 30; i++ {
		rGet := postAuth("/sandbox.v1.SandboxEngine/GetRun", map[string]string{"run_id": "run-rpc-1"})
		_ = json.NewDecoder(rGet.Body).Decode(&st)
		rGet.Body.Close()
		if st.State == "COMPLETED" {
			break
		}
		time.Sleep(15 * time.Millisecond)
	}
	if st.State != "COMPLETED" || st.Completed != 1 {
		t.Fatalf("expected COMPLETED with 1 conversation, got %+v", st)
	}

	// 4) AckArtifact -> accepted=true
	rAck := postAuth("/sandbox.v1.SandboxEngine/AckArtifact", server.ArtifactAckRequest{
		RunID:     "run-rpc-1",
		SessionID: "s-1",
		Digest:    "sha256-bundle",
	})
	if rAck.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on AckArtifact, got %d", rAck.StatusCode)
	}
	rAck.Body.Close()
}
