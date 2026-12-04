package service

import (
	"context"
	"errors"
	"fmt"
	"log"
	"os"
	"runtime"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/consent"
	"rmm/endpoint-agent/internal/executor"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/supervisor"
	"rmm/endpoint-agent/internal/telemetry"
)

const consentTimeoutSeconds = 60

// Runner executes the periodic heartbeat and component supervision loop.
type Runner struct {
	Client       *client.Client
	State        *identity.State
	AgentVersion string
	Hostname     string
	StartedAt    time.Time
}

// SendOnce collects supervised component status and sends a single signed heartbeat.
func (r *Runner) SendOnce(ctx context.Context) (*client.HeartbeatResponse, error) {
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
	// Report baseline inventory & metrics telemetry on each cycle
	if invErr := r.Client.SendInventory(ctx, r.State, telemetry.CollectInventory(hostname)); invErr != nil {
		log.Printf("WARN: inventory report failed: %v", invErr)
	}
	if metErr := r.Client.SendMetrics(ctx, r.State, telemetry.CollectMetrics(ctx)); metErr != nil {
		log.Printf("WARN: metrics report failed: %v", metErr)
	}
	r.runPendingJobs(ctx)
	r.askPendingConsents(ctx)
	return resp, nil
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
			log.Printf("INFO: executing authorized job run_id=%s script=%s", job.RunID, job.ScriptName)
			res = executor.Execute(ctx, job)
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
	// One prompt per cycle keeps the heartbeat inside the offline threshold.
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

// RunLoop runs until ctx is canceled or device identity is revoked.
func (r *Runner) RunLoop(ctx context.Context) error {
	interval := time.Duration(r.State.HeartbeatSeconds) * time.Second
	if interval < 5*time.Second {
		interval = 30 * time.Second
	}

	backoff := interval
	for {
		resp, err := r.SendOnce(ctx)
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

		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(interval):
		}
	}
}
