//go:build !windows

package netprobe

import (
	"context"
	"time"
)

// ping: without raw sockets or extra privileges there is no portable ICMP echo;
// reachability then comes from SNMP alone.
func ping(_ context.Context, _ string, _ time.Duration) (float64, error) {
	return 0, ErrPingUnsupported
}
