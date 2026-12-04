package client

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"rmm/endpoint-agent/internal/executor"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/supervisor"
	"rmm/endpoint-agent/internal/telemetry"
)

var (
	ErrRevokedOrUnauthorized = errors.New("agent credentials unauthorized or revoked")
)

// Client communicates outbound-only with the Core API over TLS 1.3.
type Client struct {
	baseURL    string
	httpClient *http.Client
}

// New creates an outbound-only HTTP/TLS client with strict TLS 1.2+/1.3 settings.
func New(baseURL string, timeout time.Duration) *Client {
	transport := &http.Transport{
		TLSClientConfig: &tls.Config{
			MinVersion: tls.VersionTLS12,
		},
		ForceAttemptHTTP2:     true,
		MaxIdleConns:          10,
		IdleConnTimeout:       60 * time.Second,
		TLSHandshakeTimeout:   10 * time.Second,
		ResponseHeaderTimeout: timeout,
	}
	return &Client{
		baseURL: strings.TrimRight(baseURL, "/"),
		httpClient: &http.Client{
			Transport: transport,
			Timeout:   timeout,
		},
	}
}

type EnrollRequest struct {
	EnrollmentToken  string `json:"enrollment_token"`
	Hostname         string `json:"hostname"`
	OSFamily         string `json:"os_family"`
	OSVersion        string `json:"os_version"`
	Arch             string `json:"arch"`
	AgentVersion     string `json:"agent_version"`
	PublicKeyEd25519 string `json:"public_key_ed25519"`
}

type EnrollResponse struct {
	DeviceID         string `json:"device_id"`
	TenantID         string `json:"tenant_id"`
	HeartbeatSeconds int    `json:"heartbeat_interval_seconds"`
	KeyFingerprint   string `json:"key_fingerprint"`
}

type HeartbeatRequest struct {
	Hostname      string                       `json:"hostname"`
	OSVersion     string                       `json:"os_version"`
	AgentVersion  string                       `json:"agent_version"`
	UptimeSeconds int64                        `json:"uptime_seconds"`
	Components    []supervisor.ComponentStatus `json:"components"`
}

type HeartbeatResponse struct {
	Status               string `json:"status"`
	ServerTime           string `json:"server_time"`
	NextHeartbeatSeconds int    `json:"next_heartbeat_seconds"`
}

func (c *Client) Enroll(ctx context.Context, req EnrollRequest) (*EnrollResponse, error) {
	body, err := json.Marshal(req)
	if err != nil {
		return nil, fmt.Errorf("marshal enroll request: %w", err)
	}
	endpoint := c.baseURL + "/api/v1/agent/enroll"
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("build enroll request: %w", err)
	}
	httpReq.Header.Set("Content-Type", "application/json")

	resp, err := c.httpClient.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("enroll request failed: %w", err)
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return nil, fmt.Errorf("%w: %s", ErrRevokedOrUnauthorized, strings.TrimSpace(string(respBody)))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("enroll rejected with HTTP %d: %s", resp.StatusCode, strings.TrimSpace(string(respBody)))
	}

	var out EnrollResponse
	if err := json.Unmarshal(respBody, &out); err != nil {
		return nil, fmt.Errorf("decode enroll response: %w", err)
	}
	return &out, nil
}

func (c *Client) Heartbeat(ctx context.Context, st *identity.State, req HeartbeatRequest) (*HeartbeatResponse, error) {
	body, err := json.Marshal(req)
	if err != nil {
		return nil, fmt.Errorf("marshal heartbeat request: %w", err)
	}
	endpoint := c.baseURL + "/api/v1/agent/heartbeat"
	parsedURL, err := url.Parse(endpoint)
	if err != nil {
		return nil, fmt.Errorf("parse heartbeat url: %w", err)
	}

	headers, err := st.SignRequest(http.MethodPost, parsedURL.Path, body, time.Now().UTC())
	if err != nil {
		return nil, fmt.Errorf("sign heartbeat: %w", err)
	}

	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("build heartbeat request: %w", err)
	}
	httpReq.Header.Set("Content-Type", "application/json")
	for k, v := range headers {
		httpReq.Header.Set(k, v)
	}

	resp, err := c.httpClient.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("heartbeat request failed: %w", err)
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return nil, fmt.Errorf("%w: %s", ErrRevokedOrUnauthorized, strings.TrimSpace(string(respBody)))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("heartbeat failed with HTTP %d: %s", resp.StatusCode, strings.TrimSpace(string(respBody)))
	}

	var out HeartbeatResponse
	if err := json.Unmarshal(respBody, &out); err != nil {
		return nil, fmt.Errorf("decode heartbeat response: %w", err)
	}
	return &out, nil
}

func (c *Client) postSignedJSON(ctx context.Context, st *identity.State, apiPath string, payload any) error {
	body, err := json.Marshal(payload)
	if err != nil {
		return fmt.Errorf("marshal payload: %w", err)
	}
	endpoint := c.baseURL + apiPath
	parsedURL, err := url.Parse(endpoint)
	if err != nil {
		return fmt.Errorf("parse url: %w", err)
	}
	headers, err := st.SignRequest(http.MethodPost, parsedURL.Path, body, time.Now().UTC())
	if err != nil {
		return fmt.Errorf("sign request: %w", err)
	}
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return fmt.Errorf("build request: %w", err)
	}
	httpReq.Header.Set("Content-Type", "application/json")
	for k, v := range headers {
		httpReq.Header.Set(k, v)
	}
	resp, err := c.httpClient.Do(httpReq)
	if err != nil {
		return fmt.Errorf("request %s failed: %w", apiPath, err)
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return fmt.Errorf("%w: %s", ErrRevokedOrUnauthorized, strings.TrimSpace(string(respBody)))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("%s failed with HTTP %d: %s", apiPath, resp.StatusCode, strings.TrimSpace(string(respBody)))
	}
	return nil
}

// SendInventory posts the endpoint hardware/software snapshot signed with Ed25519.
func (c *Client) SendInventory(ctx context.Context, st *identity.State, snap telemetry.InventorySnapshot) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/inventory", snap)
}

// SendMetrics posts system resource metrics (native or Zabbix Agent 2) signed with Ed25519.
func (c *Client) SendMetrics(ctx context.Context, st *identity.State, snap telemetry.MetricsSnapshot) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/metrics", snap)
}

// PollJobs requests authorized pending automation jobs for this device.
func (c *Client) PollJobs(ctx context.Context, st *identity.State) ([]executor.JobSpec, error) {
	body := []byte("{}")
	endpoint := c.baseURL + "/api/v1/agent/jobs/poll"
	parsedURL, err := url.Parse(endpoint)
	if err != nil {
		return nil, fmt.Errorf("parse poll url: %w", err)
	}
	headers, err := st.SignRequest(http.MethodPost, parsedURL.Path, body, time.Now().UTC())
	if err != nil {
		return nil, fmt.Errorf("sign poll request: %w", err)
	}
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("build poll request: %w", err)
	}
	httpReq.Header.Set("Content-Type", "application/json")
	for k, v := range headers {
		httpReq.Header.Set(k, v)
	}
	resp, err := c.httpClient.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("poll jobs failed: %w", err)
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return nil, fmt.Errorf("%w: %s", ErrRevokedOrUnauthorized, strings.TrimSpace(string(respBody)))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, fmt.Errorf("poll jobs failed with HTTP %d: %s", resp.StatusCode, strings.TrimSpace(string(respBody)))
	}
	var jobs []executor.JobSpec
	if err := json.Unmarshal(respBody, &jobs); err != nil {
		return nil, fmt.Errorf("decode polled jobs: %w", err)
	}
	return jobs, nil
}

// ReportJobResult posts the signed execution outcome of an automation job run.
func (c *Client) ReportJobResult(ctx context.Context, st *identity.State, runID string, res executor.Result) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/jobs/"+runID+"/result", res)
}
