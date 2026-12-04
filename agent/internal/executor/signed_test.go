package executor

import (
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"testing"
	"time"
)

func TestVerifySignedJob(t *testing.T) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	key := base64.StdEncoding.EncodeToString(pub)
	payload := []byte(`{"run_id":"r1","device_id":"d1","body":"x","expires_at":2000}`)
	job := SignedJob{
		RunID:         "r1",
		SignedPayload: base64.StdEncoding.EncodeToString(payload),
		Signature:     base64.StdEncoding.EncodeToString(ed25519.Sign(priv, payload)),
	}
	now := time.Unix(1000, 0)

	spec, err := VerifySignedJob(key, "d1", job, now)
	if err != nil || spec.Body != "x" {
		t.Fatalf("valid job rejected: %v %+v", err, spec)
	}

	tampered := job
	tampered.SignedPayload = base64.StdEncoding.EncodeToString(
		[]byte(`{"run_id":"r1","device_id":"d1","body":"evil","expires_at":2000}`))
	otherRun := job
	otherRun.RunID = "r2"

	cases := map[string]func() error{
		"tampered":      func() error { _, e := VerifySignedJob(key, "d1", tampered, now); return e },
		"other device":  func() error { _, e := VerifySignedJob(key, "d2", job, now); return e },
		"other run":     func() error { _, e := VerifySignedJob(key, "d1", otherRun, now); return e },
		"expired":       func() error { _, e := VerifySignedJob(key, "d1", job, time.Unix(3000, 0)); return e },
		"no pinned key": func() error { _, e := VerifySignedJob("", "d1", job, now); return e },
	}
	for name, run := range cases {
		if run() == nil {
			t.Errorf("%s: expected rejection", name)
		}
	}
}
