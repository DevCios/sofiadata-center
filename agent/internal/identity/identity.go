package identity

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const (
	stateFileName = "identity.json"
)

// State holds the persisted cryptographic identity of an enrolled endpoint.
type State struct {
	DeviceID         string `json:"device_id"`
	TenantID         string `json:"tenant_id"`
	PublicKeyB64     string `json:"public_key_ed25519"`
	PrivateKeyB64    string `json:"private_key_ed25519"`
	KeyFingerprint   string `json:"key_fingerprint"`
	HeartbeatSeconds int    `json:"heartbeat_interval_seconds"`
	EnrolledAtUTC    string `json:"enrolled_at_utc"`
	// JobSigningKeyB64 is the Core public key pinned at enrollment (ADR-0007).
	JobSigningKeyB64 string `json:"job_signing_public_key,omitempty"`
}

// GenerateKeypair creates a fresh Ed25519 keypair and returns base64-encoded
// public key, private key, and hex SHA-256 fingerprint.
func GenerateKeypair() (pubB64, privB64, fingerprint string, err error) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return "", "", "", fmt.Errorf("generate ed25519 keypair: %w", err)
	}
	sum := sha256.Sum256(pub)
	return base64.StdEncoding.EncodeToString(pub),
		base64.StdEncoding.EncodeToString(priv),
		hex.EncodeToString(sum[:]),
		nil
}

// Load reads identity.json from stateDir.
func Load(stateDir string) (*State, error) {
	path := filepath.Join(stateDir, stateFileName)
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read identity state: %w", err)
	}
	var st State
	if err := json.Unmarshal(raw, &st); err != nil {
		return nil, fmt.Errorf("parse identity state: %w", err)
	}
	if st.DeviceID == "" || st.PrivateKeyB64 == "" || st.PublicKeyB64 == "" {
		return nil, errors.New("identity state is incomplete")
	}
	return &st, nil
}

// Save persists identity.json with restrictive permissions (0600).
func Save(stateDir string, st *State) error {
	if err := os.MkdirAll(stateDir, 0o700); err != nil {
		return fmt.Errorf("create state dir: %w", err)
	}
	raw, err := json.MarshalIndent(st, "", "  ")
	if err != nil {
		return fmt.Errorf("marshal identity state: %w", err)
	}
	path := filepath.Join(stateDir, stateFileName)
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o600); err != nil {
		return fmt.Errorf("write temp identity state: %w", err)
	}
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return fmt.Errorf("commit identity state: %w", err)
	}
	return nil
}

// BuildCanonicalPayload builds the deterministic payload signed by the agent.
func BuildCanonicalPayload(method, path, timestamp, nonce string, body []byte) []byte {
	bodySum := sha256.Sum256(body)
	canonical := strings.ToUpper(method) + "\n" +
		path + "\n" +
		timestamp + "\n" +
		nonce + "\n" +
		hex.EncodeToString(bodySum[:])
	return []byte(canonical)
}

// SignRequest generates anti-replay headers (X-Device-ID, X-Timestamp, X-Nonce, X-Signature).
func (s *State) SignRequest(method, path string, body []byte, now time.Time) (map[string]string, error) {
	privBytes, err := base64.StdEncoding.DecodeString(s.PrivateKeyB64)
	if err != nil {
		return nil, fmt.Errorf("decode private key: %w", err)
	}
	if len(privBytes) != ed25519.PrivateKeySize {
		return nil, errors.New("invalid ed25519 private key length")
	}

	nonceBytes := make([]byte, 16)
	if _, err := rand.Read(nonceBytes); err != nil {
		return nil, fmt.Errorf("generate nonce: %w", err)
	}
	nonce := hex.EncodeToString(nonceBytes)
	ts := strconv.FormatInt(now.UTC().Unix(), 10)
	payload := BuildCanonicalPayload(method, path, ts, nonce, body)
	sig := ed25519.Sign(ed25519.PrivateKey(privBytes), payload)

	return map[string]string{
		"X-Device-ID": s.DeviceID,
		"X-Timestamp": ts,
		"X-Nonce":     nonce,
		"X-Signature": base64.StdEncoding.EncodeToString(sig),
	}, nil
}
