package service

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/netprobe"
)

type fakeNetAPI struct {
	mu          sync.Mutex
	configCalls int
	sampleCalls int
	etags       []string
}

func (f *fakeNetAPI) handler(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	switch r.URL.Path {
	case "/api/v1/agent/network/config":
		f.configCalls++
		var req map[string]string
		_ = json.NewDecoder(r.Body).Decode(&req)
		f.etags = append(f.etags, req["etag"])
		_ = json.NewEncoder(w).Encode(netprobe.Config{
			Enabled: true, Changed: req["etag"] != "e1", ETag: "e1",
			// TEST-NET-1 address and no SNMP: the poll ends quickly as unreachable.
			Targets: []netprobe.Target{{ID: "n1", Address: "192.0.2.1", Kind: "router", IntervalSeconds: 60}},
		})
	case "/api/v1/agent/network/samples":
		f.sampleCalls++
		_ = json.NewEncoder(w).Encode(client.NetworkSamplesResult{Accepted: 1})
	default:
		w.WriteHeader(http.StatusNotFound)
	}
}

func newNetRunner(t *testing.T) (*Runner, *fakeNetAPI) {
	t.Helper()
	api := &fakeNetAPI{}
	srv := httptest.NewServer(http.HandlerFunc(api.handler))
	t.Cleanup(srv.Close)
	pub, priv, fp, err := identity.GenerateKeypair()
	if err != nil {
		t.Fatal(err)
	}
	st := &identity.State{DeviceID: "d", TenantID: "t", PublicKeyB64: pub, PrivateKeyB64: priv, KeyFingerprint: fp}
	return &Runner{Client: client.New(srv.URL, 5*time.Second), State: st}, api
}

func TestNetProbeCycleIdleWhenNotAProbe(t *testing.T) {
	r, api := newNetRunner(t)
	sched := netprobe.NewScheduler()
	var next time.Time
	r.netProbeCycle(context.Background(), sched, &next)
	if api.configCalls != 0 || api.sampleCalls != 0 {
		t.Fatalf("non-probe must not call the network API: %+v", api)
	}
}

func TestNetProbeCycleFetchesPollsAndReports(t *testing.T) {
	r, api := newNetRunner(t)
	sched := netprobe.NewScheduler()
	var next time.Time
	r.netProbe.Store(true)
	r.netRefresh.Store(true)

	r.netProbeCycle(context.Background(), sched, &next)
	if api.configCalls != 1 || api.sampleCalls != 1 || sched.ETag() != "e1" {
		t.Fatalf("first cycle: %+v etag=%q", api, sched.ETag())
	}
	// Second cycle: config not due, target not due -> no traffic.
	r.netProbeCycle(context.Background(), sched, &next)
	if api.configCalls != 1 || api.sampleCalls != 1 {
		t.Fatalf("second cycle must be quiet: %+v", api)
	}
	// Forced refresh sends the known etag.
	r.netRefresh.Store(true)
	r.netProbeCycle(context.Background(), sched, &next)
	if api.configCalls != 2 || api.etags[1] != "e1" {
		t.Fatalf("refresh: %+v", api)
	}
	// Losing the probe flag clears targets without calling the API.
	r.netProbe.Store(false)
	r.netProbeCycle(context.Background(), sched, &next)
	if sched.ETag() != "" || api.configCalls != 2 {
		t.Fatalf("disable: etag=%q %+v", sched.ETag(), api)
	}
}
