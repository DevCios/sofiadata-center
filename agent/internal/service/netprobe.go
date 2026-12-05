package service

import (
	"context"
	"errors"
	"log"
	"time"

	"rmm/endpoint-agent/internal/client"
	"rmm/endpoint-agent/internal/netprobe"
)

const (
	// netTick is how often the probe loop checks for due targets.
	netTick = 10 * time.Second
	// netConfigRefresh is how often an active probe re-reads its targets
	// (cheap: an unchanged etag returns no targets or credentials).
	netConfigRefresh = 2 * time.Minute
	// netRetry is the wait after a failed config fetch.
	netRetry = time.Minute
)

// netProbeLoop runs the network probe (ADR-0009) apart from the heartbeat so a
// slow LAN never delays it. It only talks to the network endpoints while the
// heartbeat reports this device as a probe, and re-reads the configuration at
// once when that flag changes.
func (r *Runner) netProbeLoop(ctx context.Context) {
	r.netProbeLoopEvery(ctx, netTick)
}

func (r *Runner) netProbeLoopEvery(ctx context.Context, tick time.Duration) {
	sched := netprobe.NewScheduler()
	var nextConfig time.Time
	ticker := time.NewTicker(tick)
	defer ticker.Stop()
	for {
		r.netProbeCycle(ctx, sched, &nextConfig)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

func (r *Runner) netProbeCycle(ctx context.Context, sched *netprobe.Scheduler, nextConfig *time.Time) {
	if !r.netProbe.Load() {
		if sched.ETag() != "" {
			log.Printf("INFO: network probe disabled; targets cleared")
		}
		sched.Apply(netprobe.Config{Enabled: false})
		r.netRefresh.Store(false)
		return
	}
	now := time.Now()
	if r.netRefresh.Swap(false) || !now.Before(*nextConfig) {
		*nextConfig = now.Add(r.refreshNetConfig(ctx, sched))
	}
	due := sched.Due(now)
	if len(due) == 0 {
		return
	}
	samples := netprobe.PollAll(ctx, due, netprobe.DefaultConcurrency)
	if ctx.Err() != nil || len(samples) == 0 {
		return
	}
	res, err := r.Client.SendNetworkSamples(ctx, r.State, samples)
	switch {
	case errors.Is(err, client.ErrRevokedOrUnauthorized):
		// No longer a probe: drop targets; the next heartbeat settles the flag.
		log.Printf("WARN: network samples refused: %v", err)
		sched.Apply(netprobe.Config{Enabled: false})
		*nextConfig = time.Now().Add(netRetry)
	case err != nil:
		log.Printf("WARN: network samples upload failed: %v", err)
	case res.Rejected > 0:
		log.Printf("WARN: network samples: %d accepted, %d rejected", res.Accepted, res.Rejected)
	}
}

// refreshNetConfig applies the latest probe configuration and returns the wait
// before the next refresh.
func (r *Runner) refreshNetConfig(ctx context.Context, sched *netprobe.Scheduler) time.Duration {
	cfg, err := r.Client.FetchNetworkConfig(ctx, r.State, sched.ETag())
	if err != nil {
		if ctx.Err() == nil {
			log.Printf("WARN: network probe config fetch failed: %v", err)
		}
		return netRetry
	}
	for _, e := range sched.Apply(*cfg) {
		log.Printf("WARN: network probe target ignored: %v", e)
	}
	if !cfg.Enabled {
		log.Printf("INFO: network probe not active (%s)", cfg.Reason)
		return netConfigRefresh
	}
	if cfg.Changed {
		log.Printf("INFO: network probe configured with %d targets", len(cfg.Targets))
	}
	return netConfigRefresh
}
