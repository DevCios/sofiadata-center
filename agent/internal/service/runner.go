package service

import (
	"context"
	"errors"
	"log"
	"os"
	"runtime"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/executor"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/supervisor"
	"rmm/endpoint-agent/internal/telemetry"
)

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
	// Poll & execute authorized automation jobs
	if jobs, pollErr := r.Client.PollJobs(ctx, r.State); pollErr != nil {
		log.Printf("WARN: job poll failed: %v", pollErr)
	} else {
		for _, job := range jobs {
			log.Printf("INFO: executing authorized job run_id=%s script=%s", job.RunID, job.ScriptName)
			res := executor.Execute(ctx, job)
			if repErr := r.Client.ReportJobResult(ctx, r.State, job.RunID, res); repErr != nil {
				log.Printf("WARN: failed reporting job result run_id=%s: %v", job.RunID, repErr)
			}
		}
	}
	return resp, nil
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
