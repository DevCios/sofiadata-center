//go:build windows

package netprobe

import (
	"context"
	"encoding/binary"
	"fmt"
	"syscall"
	"time"
	"unsafe"
)

var (
	iphlpapi            = syscall.NewLazyDLL("iphlpapi.dll")
	procIcmpCreateFile  = iphlpapi.NewProc("IcmpCreateFile")
	procIcmpCloseHandle = iphlpapi.NewProc("IcmpCloseHandle")
	procIcmpSendEcho    = iphlpapi.NewProc("IcmpSendEcho")
)

// ICMP_ECHO_REPLY offsets (same on 32 and 64 bits for these fields).
const (
	replyStatusOffset = 4
	replyRTTOffset    = 8
	ipSuccess         = 0
)

// ping sends one ICMP echo through the Windows ICMP helper API, which needs no
// raw socket or administrator rights. IPv4 only.
func ping(ctx context.Context, host string, timeout time.Duration) (float64, error) {
	ip, err := resolveIPv4(ctx, host)
	if err != nil {
		return 0, err
	}
	handle, _, callErr := procIcmpCreateFile.Call()
	if handle == 0 || handle == uintptr(syscall.InvalidHandle) {
		return 0, fmt.Errorf("IcmpCreateFile: %v", callErr)
	}
	defer procIcmpCloseHandle.Call(handle) //nolint:errcheck

	// IPAddr is the address in network byte order read as a little-endian DWORD.
	addr := binary.LittleEndian.Uint32(ip)
	payload := []byte("sofia-probe")
	reply := make([]byte, 128+len(payload))
	ms := uint32(timeout / time.Millisecond)
	started := time.Now()
	n, _, callErr := procIcmpSendEcho.Call(
		handle,
		uintptr(addr),
		uintptr(unsafe.Pointer(&payload[0])),
		uintptr(len(payload)),
		0,
		uintptr(unsafe.Pointer(&reply[0])),
		uintptr(len(reply)),
		uintptr(ms),
	)
	if n == 0 {
		if time.Since(started) >= timeout {
			return 0, fmt.Errorf("no reply within %s", timeout)
		}
		return 0, fmt.Errorf("IcmpSendEcho: %v", callErr)
	}
	if status := binary.LittleEndian.Uint32(reply[replyStatusOffset:]); status != ipSuccess {
		return 0, fmt.Errorf("echo failed (status %d)", status)
	}
	return float64(binary.LittleEndian.Uint32(reply[replyRTTOffset:])), nil
}
