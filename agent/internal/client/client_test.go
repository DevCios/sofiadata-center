package client

import (
	"context"
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"rmm/endpoint-agent/internal/identity"
)

func TestEnrollAndSignedHeartbeat(t *testing.T) {
	pubB64, privB64, fp, err := identity.GenerateKeypair()
	if err != nil {
		t.Fatalf("GenerateKeypair: %v", err)
	}
	pubBytes, _ := base64.StdEncoding.DecodeString(pubB64)

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v1/agent/enroll":
			w.WriteHeader(http.StatusCreated)
			_ = json.NewEncoder(w).Encode(EnrollResponse{
				DeviceID:         "0193a8f0-1234-7000-8000-000000000099",
				TenantID:         "0193a8f0-1234-7000-8000-000000000001",
				HeartbeatSeconds: 30,
				KeyFingerprint:   fp,
			})
		case "/api/v1/agent/heartbeat":
			body, _ := io.ReadAll(r.Body)
			sig, _ := base64.StdEncoding.DecodeString(r.Header.Get("X-Signature"))
			payload := identity.BuildCanonicalPayload(
				r.Method,
				r.URL.Path,
				r.Header.Get("X-Timestamp"),
				r.Header.Get("X-Nonce"),
				body,
			)
			if !ed25519.Verify(ed25519.PublicKey(pubBytes), payload, sig) {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			w.WriteHeader(http.StatusOK)
			_ = json.NewEncoder(w).Encode(HeartbeatResponse{
				Status:               "ok",
				ServerTime:           time.Now().UTC().Format(time.RFC3339),
				NextHeartbeatSeconds: 30,
			})
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	c := New(srv.URL, 5*time.Second)
	enrollResp, err := c.Enroll(context.Background(), EnrollRequest{
		EnrollmentToken:  "enr_test_token_1234567890",
		Hostname:         "WIN-TEST-01",
		OSFamily:         "windows",
		OSVersion:        "Windows 11",
		Arch:             "amd64",
		AgentVersion:     "0.1.0",
		PublicKeyEd25519: pubB64,
	})
	if err != nil {
		t.Fatalf("Enroll failed: %v", err)
	}

	st := &identity.State{
		DeviceID:         enrollResp.DeviceID,
		TenantID:         enrollResp.TenantID,
		PublicKeyB64:     pubB64,
		PrivateKeyB64:    privB64,
		KeyFingerprint:   fp,
		HeartbeatSeconds: enrollResp.HeartbeatSeconds,
	}
	hbResp, err := c.Heartbeat(context.Background(), st, HeartbeatRequest{
		Hostname:      "WIN-TEST-01",
		OSVersion:     "Windows 11",
		AgentVersion:  "0.1.0",
		UptimeSeconds: 120,
	})
	if err != nil {
		t.Fatalf("Heartbeat failed: %v", err)
	}
	if hbResp.Status != "ok" {
		t.Fatalf("unexpected heartbeat status: %s", hbResp.Status)
	}
}

func TestValidateBaseURL(t *testing.T) {
	for _, ok := range []string{"https://rmm.example.com", "http://localhost:8080", "http://127.0.0.1:8080"} {
		if err := ValidateBaseURL(ok, false); err != nil {
			t.Errorf("%s should be accepted: %v", ok, err)
		}
	}
	for _, bad := range []string{"http://rmm.example.com", "http://10.0.0.5", "ftp://localhost", "rmm.example.com"} {
		if ValidateBaseURL(bad, false) == nil {
			t.Errorf("%s should be rejected", bad)
		}
	}
	if err := ValidateBaseURL("http://nginx:8080", true); err != nil {
		t.Errorf("explicit opt-in should allow http: %v", err)
	}
}
