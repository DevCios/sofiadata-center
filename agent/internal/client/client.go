package client

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"

	"rmm/endpoint-agent/internal/executor"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/netprobe"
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

// ValidateBaseURL enforces TLS; plaintext HTTP is accepted only for loopback
// development or when the operator explicitly opts in.
func ValidateBaseURL(raw string, allowInsecure bool) error {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return fmt.Errorf("invalid API URL %q", raw)
	}
	if u.Scheme == "https" {
		return nil
	}
	if u.Scheme == "http" {
		host := u.Hostname()
		ip := net.ParseIP(host)
		if allowInsecure || host == "localhost" || (ip != nil && ip.IsLoopback()) {
			return nil
		}
	}
	return fmt.Errorf("API URL must use https (got %q)", raw)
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
			// Never follow redirects: one could downgrade the channel to plaintext.
			CheckRedirect: func(*http.Request, []*http.Request) error {
				return http.ErrUseLastResponse
			},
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
	JobSigningKey    string `json:"job_signing_public_key"`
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
	// NetworkProbe is true when the console designated this device as a network probe.
	NetworkProbe bool `json:"network_probe"`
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
	return c.postSigned(ctx, st, apiPath, payload, nil)
}

// postSigned sends an Ed25519-signed JSON request and optionally decodes the reply.
func (c *Client) postSigned(ctx context.Context, st *identity.State, apiPath string, payload, out any) error {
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

	respBody, _ := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return fmt.Errorf("%w: %s", ErrRevokedOrUnauthorized, strings.TrimSpace(string(respBody)))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("%s failed with HTTP %d: %s", apiPath, resp.StatusCode, strings.TrimSpace(string(respBody)))
	}
	if out != nil {
		if err := json.Unmarshal(respBody, out); err != nil {
			return fmt.Errorf("decode %s response: %w", apiPath, err)
		}
	}
	return nil
}

// SendInventory posts the endpoint hardware/software snapshot signed with Ed25519.
func (c *Client) SendInventory(ctx context.Context, st *identity.State, snap telemetry.InventorySnapshot) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/inventory", snap)
}

// SendPatches posts the Windows Update scan result signed with Ed25519.
func (c *Client) SendPatches(ctx context.Context, st *identity.State, report telemetry.PatchReport) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/patches", report)
}

// SendMetrics posts system resource metrics (native or Zabbix Agent 2) signed with Ed25519.
func (c *Client) SendMetrics(ctx context.Context, st *identity.State, snap telemetry.MetricsSnapshot) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/metrics", snap)
}

// PollJobs requests authorized pending automation jobs for this device.
func (c *Client) PollJobs(ctx context.Context, st *identity.State) ([]executor.SignedJob, error) {
	var jobs []executor.SignedJob
	if err := c.postSigned(ctx, st, "/api/v1/agent/jobs/poll", struct{}{}, &jobs); err != nil {
		return nil, err
	}
	return jobs, nil
}

// ConsentRequest is a remote session waiting for the endpoint user's decision.
type ConsentRequest struct {
	SessionID string `json:"session_id"`
	Mode      string `json:"mode"`
	Reason    string `json:"reason"`
}

// PollConsentRequests lists remote sessions awaiting the local user's consent.
func (c *Client) PollConsentRequests(ctx context.Context, st *identity.State) ([]ConsentRequest, error) {
	var pending []ConsentRequest
	if err := c.postSigned(ctx, st, "/api/v1/agent/remote-sessions/poll", struct{}{}, &pending); err != nil {
		return nil, err
	}
	return pending, nil
}

// SendConsent reports the local user's decision for one remote session.
func (c *Client) SendConsent(ctx context.Context, st *identity.State, sessionID string, approved bool) error {
	path := "/api/v1/agent/remote-sessions/" + url.PathEscape(sessionID) + "/consent"
	return c.postSignedJSON(ctx, st, path, map[string]bool{"approved": approved})
}

// ReportJobResult posts the signed execution outcome of an automation job run.
func (c *Client) ReportJobResult(ctx context.Context, st *identity.State, runID string, res executor.Result) error {
	return c.postSignedJSON(ctx, st, "/api/v1/agent/jobs/"+runID+"/result", res)
}

// maxNetworkSamplesPerRequest mirrors the API cap on /agent/network/samples.
const maxNetworkSamplesPerRequest = 500

// NetworkSamplesResult is the API's tally for one upload.
type NetworkSamplesResult struct {
	Accepted        int `json:"accepted"`
	Rejected        int `json:"rejected"`
	AlertsTriggered int `json:"alerts_triggered"`
	AlertsResolved  int `json:"alerts_resolved"`
}

// FetchNetworkConfig asks for the probe's targets; etag lets the API answer
// "unchanged" without resending credentials.
func (c *Client) FetchNetworkConfig(ctx context.Context, st *identity.State, etag string) (*netprobe.Config, error) {
	var cfg netprobe.Config
	if err := c.postSigned(ctx, st, "/api/v1/agent/network/config", map[string]string{"etag": etag}, &cfg); err != nil {
		return nil, err
	}
	return &cfg, nil
}

// SendNetworkSamples uploads poll results in chunks the API accepts.
func (c *Client) SendNetworkSamples(ctx context.Context, st *identity.State, samples []netprobe.Sample) (NetworkSamplesResult, error) {
	var total NetworkSamplesResult
	for start := 0; start < len(samples); start += maxNetworkSamplesPerRequest {
		end := start + maxNetworkSamplesPerRequest
		if end > len(samples) {
			end = len(samples)
		}
		var res NetworkSamplesResult
		payload := map[string]any{"samples": samples[start:end]}
		if err := c.postSigned(ctx, st, "/api/v1/agent/network/samples", payload, &res); err != nil {
			return total, err
		}
		total.Accepted += res.Accepted
		total.Rejected += res.Rejected
		total.AlertsTriggered += res.AlertsTriggered
		total.AlertsResolved += res.AlertsResolved
	}
	return total, nil
}
