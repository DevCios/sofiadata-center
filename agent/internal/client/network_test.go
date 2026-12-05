package client

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/netprobe"
)

func testState(t *testing.T) *identity.State {
	t.Helper()
	pub, priv, fp, err := identity.GenerateKeypair()
	if err != nil {
		t.Fatal(err)
	}
	return &identity.State{DeviceID: "d", TenantID: "t", PublicKeyB64: pub, PrivateKeyB64: priv, KeyFingerprint: fp}
}

func TestNetworkConfigAndChunkedSamples(t *testing.T) {
	var chunks []int
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Signature") == "" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		switch r.URL.Path {
		case "/api/v1/agent/network/config":
			var req map[string]string
			_ = json.NewDecoder(r.Body).Decode(&req)
			_ = json.NewEncoder(w).Encode(netprobe.Config{
				Enabled: true, Changed: req["etag"] != "e1", ETag: "e1",
				Targets: []netprobe.Target{{ID: "x", Address: "10.0.0.1", Kind: "switch", IntervalSeconds: 60,
					SNMP: &netprobe.SNMPCredential{Version: "v2c", Community: "public"}}},
			})
		case "/api/v1/agent/network/samples":
			var req struct {
				Samples []json.RawMessage `json:"samples"`
			}
			_ = json.NewDecoder(r.Body).Decode(&req)
			chunks = append(chunks, len(req.Samples))
			_ = json.NewEncoder(w).Encode(NetworkSamplesResult{Accepted: len(req.Samples), AlertsTriggered: 1})
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	c, st := New(srv.URL, 5*time.Second), testState(t)
	cfg, err := c.FetchNetworkConfig(context.Background(), st, "")
	if err != nil || !cfg.Changed || len(cfg.Targets) != 1 || cfg.Targets[0].SNMP.Community != "public" {
		t.Fatalf("cfg=%+v err=%v", cfg, err)
	}
	if cfg, _ = c.FetchNetworkConfig(context.Background(), st, "e1"); cfg.Changed {
		t.Fatal("same etag must report unchanged")
	}

	samples := make([]netprobe.Sample, 1203)
	for i := range samples {
		samples[i] = netprobe.Sample{NetworkDeviceID: fmt.Sprintf("s%d", i), CollectedAt: time.Now().UTC()}
	}
	res, err := c.SendNetworkSamples(context.Background(), st, samples)
	if err != nil {
		t.Fatal(err)
	}
	if fmt.Sprint(chunks) != "[500 500 203]" || res.Accepted != 1203 || res.AlertsTriggered != 3 {
		t.Fatalf("chunks=%v res=%+v", chunks, res)
	}
}
