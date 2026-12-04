package service

import (
	"context"
	"errors"
	"log"
	"os"
	"runtime"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/identity"
	"rmm/endpoint-agent/internal/supervisor"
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
	return r.Client.Heartbeat(ctx, r.State, client.HeartbeatRequest{
		Hostname:      hostname,
		OSVersion:     runtime.GOOS + "/" + runtime.GOARCH,
		AgentVersion:  r.AgentVersion,
		UptimeSeconds: uptime,
		Components:    components,
	})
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
