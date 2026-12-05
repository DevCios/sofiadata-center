// Package netprobe polls the network devices of the probe's site over ICMP and
// read-only SNMP (ADR-0009). Targets and credentials come from the API over the
// authenticated channel and live only in memory; only a fixed set of OIDs
// compiled into the agent is ever read, and nothing is ever written (no SET).
package netprobe

import (
	"context"
	"errors"
	"fmt"
	"net"
	"sort"
	"strings"
	"sync"
	"time"
)

const (
	// MaxTargets mirrors the API cap per probe.
	MaxTargets = 500
	// DefaultConcurrency bounds parallel polls so a probe never floods its LAN.
	DefaultConcurrency = 16
	// MinInterval is the shortest poll period accepted from the API.
	MinInterval = 30 * time.Second
	// targetTimeout bounds one device poll (ICMP + all SNMP requests).
	targetTimeout = 10 * time.Second
	snmpTimeout   = 2 * time.Second
	pingTimeout   = 1500 * time.Millisecond
	maxInterfaces = 256
	maxSupplies   = 32
)

// SNMPCredential is a v2c community or a v3 user, exactly as the API sends it.
type SNMPCredential struct {
	Version       string `json:"version"`
	Community     string `json:"community"`
	Username      string `json:"username"`
	SecurityLevel string `json:"security_level"`
	AuthProtocol  string `json:"auth_protocol"`
	AuthPassword  string `json:"auth_password"`
	PrivProtocol  string `json:"priv_protocol"`
	PrivPassword  string `json:"priv_password"`
}

// Target is one network device to poll.
type Target struct {
	ID              string          `json:"id"`
	Address         string          `json:"address"`
	Kind            string          `json:"kind"`
	IntervalSeconds int             `json:"interval_seconds"`
	SNMP            *SNMPCredential `json:"snmp"`
}

// Config is the probe configuration returned by /agent/network/config.
type Config struct {
	Enabled bool     `json:"enabled"`
	Changed bool     `json:"changed"`
	ETag    string   `json:"etag"`
	Targets []Target `json:"targets"`
	Reason  string   `json:"reason"`
}

// Interface is one row of ifTable/ifXTable.
type Interface struct {
	Index       int    `json:"index"`
	Name        string `json:"name"`
	OperStatus  string `json:"oper_status"`
	AdminStatus string `json:"admin_status"`
	SpeedBps    uint64 `json:"speed_bps"`
	InOctets    uint64 `json:"in_octets"`
	OutOctets   uint64 `json:"out_octets"`
	InErrors    uint64 `json:"in_errors"`
	OutErrors   uint64 `json:"out_errors"`
}

// Supply is a printer consumable (Printer-MIB).
type Supply struct {
	Description  string   `json:"description"`
	LevelPercent *float64 `json:"level_percent"`
}

// UPS is the UPS-MIB battery summary.
type UPS struct {
	OnBattery      *bool    `json:"on_battery"`
	ChargePercent  *float64 `json:"charge_percent"`
	RuntimeMinutes *int     `json:"runtime_minutes"`
	BatteryStatus  string   `json:"battery_status"`
}

// SNMPData is what SNMP returned for one device.
type SNMPData struct {
	OK            bool        `json:"ok"`
	Error         string      `json:"error,omitempty"`
	SysName       string      `json:"sys_name"`
	SysDescr      string      `json:"sys_descr"`
	UptimeSeconds *int64      `json:"uptime_seconds"`
	Interfaces    []Interface `json:"interfaces"`
	Supplies      []Supply    `json:"supplies"`
	UPS           *UPS        `json:"ups"`
}

// Sample is one poll result sent to /agent/network/samples.
type Sample struct {
	NetworkDeviceID string    `json:"network_device_id"`
	CollectedAt     time.Time `json:"collected_at"`
	Reachable       bool      `json:"reachable"`
	LatencyMs       *float64  `json:"latency_ms"`
	Error           string    `json:"error,omitempty"`
	SNMP            *SNMPData `json:"snmp"`
}

// ErrPingUnsupported means ICMP is not available on this platform; reachability
// then depends on SNMP alone.
var ErrPingUnsupported = errors.New("icmp echo is not supported on this platform")

// Test hooks.
var (
	pingFunc = ping
	dialSNMP = dialGoSNMP
	nowFunc  = time.Now
)

// ValidateTarget rejects anything that is not a plain host and a known SNMP setup.
func ValidateTarget(t Target) error {
	if t.ID == "" || len(t.ID) > 64 {
		return errors.New("invalid target id")
	}
	host := strings.TrimSpace(t.Address)
	if host == "" || len(host) > 255 || strings.ContainsAny(host, " /:@?#\\") && net.ParseIP(host) == nil {
		return fmt.Errorf("invalid address %q", t.Address)
	}
	if ip := net.ParseIP(host); ip != nil && (ip.IsLoopback() || ip.IsMulticast() || ip.IsUnspecified()) {
		return fmt.Errorf("address %q not allowed", t.Address)
	}
	if t.SNMP == nil {
		return nil
	}
	switch t.SNMP.Version {
	case "v2c":
		if t.SNMP.Community == "" {
			return errors.New("v2c without community")
		}
	case "v3":
		if t.SNMP.Username == "" || t.SNMP.AuthPassword == "" {
			return errors.New("v3 without user or auth passphrase")
		}
		if _, ok := authProtocols[t.SNMP.AuthProtocol]; !ok {
			return fmt.Errorf("auth protocol %q not allowed", t.SNMP.AuthProtocol)
		}
		switch t.SNMP.SecurityLevel {
		case "authNoPriv":
		case "authPriv":
			if _, ok := privProtocols[t.SNMP.PrivProtocol]; !ok || t.SNMP.PrivPassword == "" {
				return errors.New("authPriv needs a privacy protocol and passphrase")
			}
		default:
			return fmt.Errorf("security level %q not allowed", t.SNMP.SecurityLevel)
		}
	default:
		return fmt.Errorf("snmp version %q not allowed", t.SNMP.Version)
	}
	return nil
}

// Scheduler keeps the targets and when each one is next due.
type Scheduler struct {
	mu      sync.Mutex
	targets map[string]Target
	nextDue map[string]time.Time
	etag    string
}

// NewScheduler returns an empty scheduler.
func NewScheduler() *Scheduler {
	return &Scheduler{targets: map[string]Target{}, nextDue: map[string]time.Time{}}
}

// ETag of the configuration currently applied.
func (s *Scheduler) ETag() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.etag
}

// Apply installs a new configuration; invalid targets are dropped and returned
// as errors. A disabled config clears every target and credential.
func (s *Scheduler) Apply(cfg Config) []error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if !cfg.Enabled {
		s.targets, s.nextDue, s.etag = map[string]Target{}, map[string]time.Time{}, ""
		return nil
	}
	if !cfg.Changed {
		return nil
	}
	var errs []error
	targets := map[string]Target{}
	for _, t := range cfg.Targets {
		if len(targets) >= MaxTargets {
			errs = append(errs, fmt.Errorf("more than %d targets; ignoring the rest", MaxTargets))
			break
		}
		if err := ValidateTarget(t); err != nil {
			errs = append(errs, fmt.Errorf("target %s: %w", t.ID, err))
			continue
		}
		targets[t.ID] = t
	}
	next := map[string]time.Time{}
	for id := range targets {
		if due, ok := s.nextDue[id]; ok {
			next[id] = due
		}
	}
	s.targets, s.nextDue, s.etag = targets, next, cfg.ETag
	return errs
}

// Due returns the targets whose poll is due and schedules their next run.
func (s *Scheduler) Due(now time.Time) []Target {
	s.mu.Lock()
	defer s.mu.Unlock()
	var due []Target
	for id, t := range s.targets {
		if next, ok := s.nextDue[id]; ok && now.Before(next) {
			continue
		}
		interval := time.Duration(t.IntervalSeconds) * time.Second
		if interval < MinInterval {
			interval = MinInterval
		}
		s.nextDue[id] = now.Add(interval)
		due = append(due, t)
	}
	sort.Slice(due, func(i, j int) bool { return due[i].ID < due[j].ID })
	return due
}

// PollAll polls the targets with at most `concurrency` in flight.
func PollAll(ctx context.Context, targets []Target, concurrency int) []Sample {
	if concurrency <= 0 {
		concurrency = DefaultConcurrency
	}
	samples := make([]Sample, len(targets))
	sem := make(chan struct{}, concurrency)
	var wg sync.WaitGroup
	for i, t := range targets {
		if ctx.Err() != nil {
			break
		}
		wg.Add(1)
		sem <- struct{}{}
		go func(i int, t Target) {
			defer wg.Done()
			defer func() { <-sem }()
			samples[i] = PollOne(ctx, t)
		}(i, t)
	}
	wg.Wait()
	out := samples[:0]
	for _, s := range samples {
		if s.NetworkDeviceID != "" {
			out = append(out, s)
		}
	}
	return out
}

// PollOne checks one device: ICMP echo, then SNMP when a credential exists.
func PollOne(ctx context.Context, t Target) Sample {
	ctx, cancel := context.WithTimeout(ctx, targetTimeout)
	defer cancel()
	sample := Sample{NetworkDeviceID: t.ID, CollectedAt: nowFunc().UTC()}
	var errs []string

	latency, err := pingFunc(ctx, t.Address, pingTimeout)
	switch {
	case err == nil:
		sample.Reachable = true
		sample.LatencyMs = &latency
	case errors.Is(err, ErrPingUnsupported):
	default:
		errs = append(errs, "icmp: "+err.Error())
	}

	if t.SNMP != nil {
		data := collectSNMP(ctx, t)
		sample.SNMP = &data
		if data.OK {
			sample.Reachable = true
		}
	}
	sample.Error = truncate(strings.Join(errs, "; "), 500)
	return sample
}

func truncate(s string, n int) string {
	if len(s) <= n {
		return s
	}
	return s[:n]
}
