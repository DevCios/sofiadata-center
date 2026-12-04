package executor

import (
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"time"
)

// SignedJob is a dispatch envelope; only the signed payload is ever executed.
type SignedJob struct {
	RunID         string `json:"run_id"`
	SignedPayload string `json:"signed_payload"`
	Signature     string `json:"signature"`
}

// VerifySignedJob authenticates a dispatch against the key pinned at enrollment.
func VerifySignedJob(pinnedKeyB64, deviceID string, job SignedJob, now time.Time) (JobSpec, error) {
	key, err := base64.StdEncoding.DecodeString(pinnedKeyB64)
	if err != nil || len(key) != ed25519.PublicKeySize {
		return JobSpec{}, errors.New("no valid job signing key pinned; re-enroll this device")
	}
	payload, err := base64.StdEncoding.DecodeString(job.SignedPayload)
	if err != nil {
		return JobSpec{}, fmt.Errorf("decode job payload: %w", err)
	}
	signature, err := base64.StdEncoding.DecodeString(job.Signature)
	if err != nil || !ed25519.Verify(ed25519.PublicKey(key), payload, signature) {
		return JobSpec{}, errors.New("job signature verification failed")
	}
	var signed struct {
		JobSpec
		DeviceID  string `json:"device_id"`
		ExpiresAt int64  `json:"expires_at"`
	}
	if err := json.Unmarshal(payload, &signed); err != nil {
		return JobSpec{}, fmt.Errorf("parse job payload: %w", err)
	}
	if signed.DeviceID != deviceID || signed.RunID != job.RunID {
		return JobSpec{}, errors.New("job was signed for a different device or run")
	}
	if now.Unix() > signed.ExpiresAt {
		return JobSpec{}, errors.New("job signature expired")
	}
	return signed.JobSpec, nil
}
