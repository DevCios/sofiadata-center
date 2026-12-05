package service

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"runtime"
	"sync"
	"sync/atomic"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/consent"
	"rmm/endpoint-agent/internal/executor"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/supervisor"
	"rmm/endpoint-agent/internal/telemetry"
)

const consentTimeoutSeconds = 60

const (
	// inventoryRefreshInterval forces an inventory upload even when nothing changed.
	inventoryRefreshInterval = 6 * time.Hour
	// patchScanInterval is the period between Windows Update scans.
	patchScanInterval = 6 * time.Hour
	// patchRetryInterval is the wait after a failed scan or upload.
	patchRetryInterval = time.Hour
)

// Runner executes the periodic heartbeat and component supervision loop.
type Runner struct {
	Client       *client.Client
	State        *identity.State
	AgentVersion string
	Hostname     string
	StartedAt    time.Time

	// workBusy is true while a job/consent cycle runs in the background, so a
	// long job never delays the heartbeat and cycles never overlap.
	workBusy atomic.Bool

	// Inventory is uploaded only when its content changes (or every
	// inventoryRefreshInterval); these fields are touched by the heartbeat loop only.
	lastInventoryHash [32]byte
	lastInventorySent time.Time

	// patchBusy guards the background Windows Update scan; nextPatchScan is
	// only read and written by the goroutine holding patchBusy.
	patchBusy     atomic.Bool
	nextPatchScan time.Time
	// rescanPatches asks for a scan on the next cycle (set after installing updates).
	rescanPatches atomic.Bool

	// netProbe mirrors the heartbeat's network_probe flag; netRefresh asks the
	// probe loop to re-read its configuration now (set when the flag changes).
	netProbe   atomic.Bool
	netRefresh atomic.Bool
}

// SendOnce sends a single signed heartbeat and then processes pending work
// synchronously (used by the --once mode).
func (r *Runner) SendOnce(ctx context.Context) (*client.HeartbeatResponse, error) {
	resp, err := r.sendHeartbeat(ctx)
	if err != nil {
		return nil, err
	}
	r.processWork(ctx)
	return resp, nil
}

// sendHeartbeat collects supervised component status, sends the signed
// heartbeat and reports inventory and metrics telemetry.
func (r *Runner) sendHeartbeat(ctx context.Context) (*client.HeartbeatResponse, error) {
	hostname := r.Hostname
	if hostname == "" {
		hostname, _ = os.Hostname()
	}
	components := supervisor.ProbeAll(ctx, supervisor.DefaultComponents())
	uptime := int64(time.Since(r.StartedAt).Seconds())
	if uptime < 0 {
		uptime = 0
	}
	resp, err := r.Client.Heartbeat(ctx, r.State, client.HeartbeatRequest{
		Hostname:      hostname,
		OSVersion:     runtime.GOOS + "/" + runtime.GOARCH,
		AgentVersion:  r.AgentVersion,
		UptimeSeconds: uptime,
		Components:    components,
	})
	if err != nil {
		return nil, err
	}
	if r.netProbe.Swap(resp.NetworkProbe) != resp.NetworkProbe {
		r.netRefresh.Store(true)
	}
	r.reportInventory(ctx, hostname)
	if metErr := r.Client.SendMetrics(ctx, r.State, telemetry.CollectMetrics(ctx)); metErr != nil {
		log.Printf("WARN: metrics report failed: %v", metErr)
	}
	return resp, nil
}

// reportInventory uploads the inventory when it changed or is due for a refresh.
func (r *Runner) reportInventory(ctx context.Context, hostname string) {
	snap := telemetry.CollectInventory(hostname)
	hash := inventoryHash(snap)
	if hash == r.lastInventoryHash && time.Since(r.lastInventorySent) < inventoryRefreshInterval {
		return
	}
	if err := r.Client.SendInventory(ctx, r.State, snap); err != nil {
		log.Printf("WARN: inventory report failed: %v", err)
		return
	}
	r.lastInventoryHash = hash
	r.lastInventorySent = time.Now()
}

// inventoryHash fingerprints the inventory, ignoring the agent memory counter
// that changes on every cycle.
func inventoryHash(snap telemetry.InventorySnapshot) [32]byte {
	hardware := make(map[string]any, len(snap.Hardware))
	for k, v := range snap.Hardware {
		if k != "agent_alloc_kb" {
			hardware[k] = v
		}
	}
	snap.Hardware = hardware
	raw, err := json.Marshal(snap)
	if err != nil {
		return [32]byte{}
	}
	return sha256.Sum256(raw)
}

// startPatchScan launches a background Windows Update scan when one is due.
// Scans can take many minutes, so they never run in the heartbeat or job paths.
func (r *Runner) startPatchScan(ctx context.Context, wg *sync.WaitGroup) {
	if !r.patchBusy.CompareAndSwap(false, true) {
		return
	}
	if time.Now().Before(r.nextPatchScan) && !r.rescanPatches.Load() {
		r.patchBusy.Store(false)
		return
	}
	r.rescanPatches.Store(false)
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer r.patchBusy.Store(false)
		r.nextPatchScan = time.Now().Add(r.scanAndReportPatches(ctx))
	}()
}

// scanAndReportPatches runs one scan, uploads the result and returns the wait
// before the next scan.
func (r *Runner) scanAndReportPatches(ctx context.Context) time.Duration {
	report, err := telemetry.ScanPatches(ctx)
	if errors.Is(err, telemetry.ErrPatchScanUnsupported) {
		return patchScanInterval
	}
	wait := patchScanInterval
	if err != nil {
		log.Printf("WARN: patch scan failed: %v", err)
		msg := err.Error()
		if len(msg) > 1000 {
			msg = msg[:1000]
		}
		report = telemetry.PatchReport{
			Pending:   []telemetry.PendingPatch{},
			Installed: []telemetry.InstalledPatch{},
			ScanError: msg,
			ScannedAt: time.Now().UTC(),
		}
		wait = patchRetryInterval
	}
	if ctx.Err() != nil {
		return wait
	}
	if sendErr := r.Client.SendPatches(ctx, r.State, report); sendErr != nil {
		log.Printf("WARN: patch report failed: %v", sendErr)
		return patchRetryInterval
	}
	log.Printf("INFO: patch scan reported (pending=%d installed=%d)", len(report.Pending), len(report.Installed))
	return wait
}

// processWork runs pending jobs and then asks for pending remote-session consent.
func (r *Runner) processWork(ctx context.Context) {
	r.runPendingJobs(ctx)
	r.askPendingConsents(ctx)
}

// startWork launches a background work cycle unless one is already running.
func (r *Runner) startWork(ctx context.Context, wg *sync.WaitGroup) {
	if !r.workBusy.CompareAndSwap(false, true) {
		return
	}
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer r.workBusy.Store(false)
		r.processWork(ctx)
	}()
}

// runPendingJobs executes only jobs whose signature verifies against the pinned key.
func (r *Runner) runPendingJobs(ctx context.Context) {
	jobs, err := r.Client.PollJobs(ctx, r.State)
	if err != nil {
		log.Printf("WARN: job poll failed: %v", err)
		return
	}
	for _, envelope := range jobs {
		var res executor.Result
		job, verifyErr := executor.VerifySignedJob(r.State.JobSigningKeyB64, r.State.DeviceID, envelope, time.Now())
		if verifyErr != nil {
			log.Printf("ERROR: refusing job run_id=%s: %v", envelope.RunID, verifyErr)
			res = executor.Result{Status: "failed", ExitCode: -1, Stderr: verifyErr.Error()}
		} else {
			log.Printf("INFO: executing authorized job run_id=%s kind=%s name=%s", job.RunID, job.Kind, job.ScriptName)
			res = executor.Run(ctx, job)
			if job.Kind == "patch" {
				// Report the new update state as soon as possible.
				r.rescanPatches.Store(true)
			}
		}
		if repErr := r.Client.ReportJobResult(ctx, r.State, envelope.RunID, res); repErr != nil {
			log.Printf("WARN: failed reporting job result run_id=%s: %v", envelope.RunID, repErr)
		}
	}
}

// askPendingConsents prompts the local user for each waiting remote session.
func (r *Runner) askPendingConsents(ctx context.Context) {
	pending, err := r.Client.PollConsentRequests(ctx, r.State)
	if err != nil {
		log.Printf("WARN: consent poll failed: %v", err)
		return
	}
	if len(pending) == 0 {
		return
	}
	// One prompt per cycle; the rest are picked up by the next work cycle.
	req := pending[0]
	message := fmt.Sprintf("Un técnico solicita acceso remoto (%s).\nMotivo: %s\n\n¿Permitir?", req.Mode, req.Reason)
	approved, err := consent.Ask(message, consentTimeoutSeconds)
	if err != nil {
		log.Printf("WARN: could not ask for consent session_id=%s: %v", req.SessionID, err)
		return
	}
	if err := r.Client.SendConsent(ctx, r.State, req.SessionID, approved); err != nil {
		log.Printf("WARN: failed sending consent session_id=%s: %v", req.SessionID, err)
	}
}

// RunLoop runs until ctx is canceled or device identity is revoked. Jobs and
// consent prompts run in a background cycle so heartbeats keep flowing while a
// long job executes; on exit the cycle is canceled and awaited.
func (r *Runner) RunLoop(parent context.Context) error {
	ctx, cancel := context.WithCancel(parent)
	var wg sync.WaitGroup
	defer func() {
		cancel()
		wg.Wait()
	}()

	interval := time.Duration(r.State.HeartbeatSeconds) * time.Second
	if interval < 5*time.Second {
		interval = 30 * time.Second
	}

	wg.Add(1)
	go func() {
		defer wg.Done()
		r.netProbeLoop(ctx)
	}()

	backoff := interval
	for {
		resp, err := r.sendHeartbeat(ctx)
		if err != nil {
			if errors.Is(err, client.ErrRevokedOrUnauthorized) {
				log.Printf("ERROR: device identity rejected or revoked: %v", err)
				return err
			}
			log.Printf("WARN: heartbeat failed (retrying in %s): %v", backoff, err)
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(backoff):
				if backoff < 5*time.Minute {
					backoff *= 2
				}
				continue
			}
		}

		if resp.NextHeartbeatSeconds >= 5 {
			interval = time.Duration(resp.NextHeartbeatSeconds) * time.Second
		}
		backoff = interval
		log.Printf("INFO: heartbeat acknowledged (next=%s)", interval)
		r.startWork(ctx, &wg)
		r.startPatchScan(ctx, &wg)

		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(interval):
		}
	}
}
