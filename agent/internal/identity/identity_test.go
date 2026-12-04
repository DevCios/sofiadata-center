package identity

import (
	"crypto/ed25519"
	"encoding/base64"
	"testing"
	"time"
)

func TestGenerateSaveLoadAndSign(t *testing.T) {
	pubB64, privB64, fp, err := GenerateKeypair()
	if err != nil {
		t.Fatalf("GenerateKeypair failed: %v", err)
	}
	if len(fp) != 64 {
		t.Fatalf("expected 64-char sha256 fingerprint, got %d", len(fp))
	}

	dir := t.TempDir()
	st := &State{
		DeviceID:         "0193a8f0-1234-7000-8000-000000000001",
		TenantID:         "0193a8f0-1234-7000-8000-000000000002",
		PublicKeyB64:     pubB64,
		PrivateKeyB64:    privB64,
		KeyFingerprint:   fp,
		HeartbeatSeconds: 30,
		EnrolledAtUTC:    time.Now().UTC().Format(time.RFC3339),
	}

	if err := Save(dir, st); err != nil {
		t.Fatalf("Save failed: %v", err)
	}
	loaded, err := Load(dir)
	if err != nil {
		t.Fatalf("Load failed: %v", err)
	}
	if loaded.DeviceID != st.DeviceID || loaded.KeyFingerprint != st.KeyFingerprint {
		t.Fatalf("loaded state mismatch: %+v", loaded)
	}

	body := []byte(`{"agent_version":"0.1.0"}`)
	headers, err := loaded.SignRequest("POST", "/api/v1/agent/heartbeat", body, time.Unix(1733270000, 0))
	if err != nil {
		t.Fatalf("SignRequest failed: %v", err)
	}

	pubBytes, _ := base64.StdEncoding.DecodeString(pubB64)
	sigBytes, _ := base64.StdEncoding.DecodeString(headers["X-Signature"])
	payload := BuildCanonicalPayload("POST", "/api/v1/agent/heartbeat", headers["X-Timestamp"], headers["X-Nonce"], body)
	if !ed25519.Verify(ed25519.PublicKey(pubBytes), payload, sigBytes) {
		t.Fatal("ed25519 signature verification failed")
	}
}
