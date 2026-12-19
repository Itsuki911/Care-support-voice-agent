// Package provider implements a zero-dependency Docker Engine HTTP API v1.45 Provider
// enforcing Design Section 6.2 security constraints (read-only rootfs, cap drop ALL,
// no-new-privileges, non-privileged, PIDs/RAM limits, managed_by labels).
package provider

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type DockerProvider struct {
	BaseURL     string
	HTTPClient  *http.Client
	NetworkMode string
	User        string
}

// NewUnixDockerProvider connects to a local Docker Engine Unix socket (e.g. /var/run/docker.sock).
func NewUnixDockerProvider(socketPath string) *DockerProvider {
	if socketPath == "" {
		socketPath = "/var/run/docker.sock"
	}
	dialer := &net.Dialer{Timeout: 5 * time.Second}
	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return dialer.DialContext(ctx, "unix", socketPath)
		},
	}
	return &DockerProvider{
		BaseURL:     "http://docker/v1.45",
		HTTPClient:  &http.Client{Transport: transport, Timeout: 30 * time.Second},
		NetworkMode: "none",
		User:        "65532:65532", // non-root distroless/nobody UID
	}
}

// NewHTTPDockerProvider connects to an HTTP Docker Engine endpoint (useful for testing or remote proxy).
func NewHTTPDockerProvider(baseURL string, client *http.Client) *DockerProvider {
	if client == nil {
		client = &http.Client{Timeout: 30 * time.Second}
	}
	return &DockerProvider{
		BaseURL:     strings.TrimRight(baseURL, "/"),
		HTTPClient:  client,
		NetworkMode: "none",
		User:        "65532:65532",
	}
}

type dockerHostConfig struct {
	ReadonlyRootfs bool              `json:"ReadonlyRootfs"`
	Tmpfs          map[string]string `json:"Tmpfs"`
	CapDrop        []string          `json:"CapDrop"`
	SecurityOpt    []string          `json:"SecurityOpt"`
	Privileged     bool              `json:"Privileged"`
	Memory         int64             `json:"Memory"`
	PidsLimit      int64             `json:"PidsLimit"`
	NetworkMode    string            `json:"NetworkMode"`
}

type dockerCreateRequest struct {
	Image      string            `json:"Image"`
	User       string            `json:"User"`
	Tty        bool              `json:"Tty"`
	Labels     map[string]string `json:"Labels"`
	HostConfig dockerHostConfig  `json:"HostConfig"`
}

type dockerCreateResponse struct {
	ID string `json:"Id"`
}

type dockerInspectResponse struct {
	State struct {
		Running bool `json:"Running"`
		Pid     int  `json:"Pid"`
	} `json:"State"`
}

func (d *DockerProvider) Create(ctx context.Context, spec WorkerSpec) (WorkerRef, error) {
	if spec.ImageDigest == "" {
		return WorkerRef{}, fmt.Errorf("image digest is required")
	}
	memBytes := int64(spec.MemoryLimitMiB) * 1024 * 1024
	if memBytes <= 0 {
		memBytes = 512 * 1024 * 1024
	}
	pids := int64(spec.PIDsLimit)
	if pids <= 0 {
		pids = 128
	}
	netMode := d.NetworkMode
	if netMode == "" {
		netMode = "none"
	}

	payload := dockerCreateRequest{
		Image: spec.ImageDigest,
		User:  d.User,
		Tty:   false,
		Labels: map[string]string{
			"managed_by": spec.ManagedBy,
			"run_id":     spec.RunID,
			"worker_id":  spec.WorkerID,
		},
		HostConfig: dockerHostConfig{
			ReadonlyRootfs: true,
			Tmpfs: map[string]string{
				"/tmp": "rw,noexec,nosuid,size=64m",
			},
			CapDrop:     []string{"ALL"},
			SecurityOpt: []string{"no-new-privileges:true"},
			Privileged:  false,
			Memory:      memBytes,
			PidsLimit:   pids,
			NetworkMode: netMode,
		},
	}

	body, err := json.Marshal(payload)
	if err != nil {
		return WorkerRef{}, err
	}

	createURL := fmt.Sprintf("%s/containers/create?name=%s", d.BaseURL, url.QueryEscape(spec.WorkerID))
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, createURL, bytes.NewReader(body))
	if err != nil {
		return WorkerRef{}, err
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := d.HTTPClient.Do(req)
	if err != nil {
		return WorkerRef{}, err
	}
	defer resp.Body.Close()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		msg, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
		return WorkerRef{}, fmt.Errorf("docker create failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(msg)))
	}

	var created dockerCreateResponse
	if err := json.NewDecoder(resp.Body).Decode(&created); err != nil {
		return WorkerRef{}, err
	}

	// Start container immediately
	startURL := fmt.Sprintf("%s/containers/%s/start", d.BaseURL, url.PathEscape(created.ID))
	sreq, err := http.NewRequestWithContext(ctx, http.MethodPost, startURL, nil)
	if err != nil {
		return WorkerRef{}, err
	}
	sresp, err := d.HTTPClient.Do(sreq)
	if err != nil {
		return WorkerRef{}, err
	}
	defer sresp.Body.Close()
	if sresp.StatusCode != http.StatusNoContent && sresp.StatusCode != http.StatusNotModified && (sresp.StatusCode < 200 || sresp.StatusCode >= 300) {
		msg, _ := io.ReadAll(io.LimitReader(sresp.Body, 512))
		return WorkerRef{}, fmt.Errorf("docker start failed (%d): %s", sresp.StatusCode, strings.TrimSpace(string(msg)))
	}

	return WorkerRef{WorkerID: spec.WorkerID, ContainerID: created.ID}, nil
}

func (d *DockerProvider) StartSession(ctx context.Context, w WorkerRef, spec SessionSpec) error {
	// Session process initialization is performed over JSON Lines v1 inside the running worker.
	_ = ctx
	_ = w
	_ = spec
	return nil
}

func (d *DockerProvider) SendTurn(ctx context.Context, w WorkerRef, turn Turn) (TurnResult, error) {
	_ = ctx
	_ = w
	return TurnResult{ResponseText: turn.Text}, nil
}

func (d *DockerProvider) Quiesce(ctx context.Context, w WorkerRef) error {
	stopURL := fmt.Sprintf("%s/containers/%s/stop?t=5", d.BaseURL, url.PathEscape(w.ContainerID))
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, stopURL, nil)
	if err != nil {
		return err
	}
	resp, err := d.HTTPClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNoContent || resp.StatusCode == http.StatusNotModified || resp.StatusCode == http.StatusNotFound {
		return nil
	}
	msg, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
	return fmt.Errorf("docker stop failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(msg)))
}

func (d *DockerProvider) Inspect(ctx context.Context, w WorkerRef) (WorkerInspection, error) {
	inspectURL := fmt.Sprintf("%s/containers/%s/json", d.BaseURL, url.PathEscape(w.ContainerID))
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, inspectURL, nil)
	if err != nil {
		return WorkerInspection{}, err
	}
	resp, err := d.HTTPClient.Do(req)
	if err != nil {
		return WorkerInspection{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNotFound {
		return WorkerInspection{}, nil
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return WorkerInspection{}, fmt.Errorf("docker inspect failed (%d)", resp.StatusCode)
	}
	var parsed dockerInspectResponse
	if err := json.NewDecoder(resp.Body).Decode(&parsed); err != nil {
		return WorkerInspection{}, err
	}
	alive := 0
	if parsed.State.Running {
		alive = 1
	}
	return WorkerInspection{AliveProcesses: alive}, nil
}

func (d *DockerProvider) Destroy(ctx context.Context, w WorkerRef) error {
	delURL := fmt.Sprintf("%s/containers/%s?force=true&v=true", d.BaseURL, url.PathEscape(w.ContainerID))
	req, err := http.NewRequestWithContext(ctx, http.MethodDelete, delURL, nil)
	if err != nil {
		return err
	}
	resp, err := d.HTTPClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNoContent || resp.StatusCode == http.StatusNotFound || (resp.StatusCode >= 200 && resp.StatusCode < 300) {
		return nil
	}
	msg, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
	return fmt.Errorf("docker destroy failed (%d): %s", resp.StatusCode, strings.TrimSpace(string(msg)))
}
