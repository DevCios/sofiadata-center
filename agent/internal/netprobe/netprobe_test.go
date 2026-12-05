package netprobe

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gosnmp/gosnmp"
)

type fakeSession struct {
	get   map[string]gosnmp.SnmpPDU
	walk  map[string][]gosnmp.SnmpPDU
	delay time.Duration
	err   error
}

func (f *fakeSession) Get(oids []string) ([]gosnmp.SnmpPDU, error) {
	if f.err != nil {
		return nil, f.err
	}
	time.Sleep(f.delay)
	out := []gosnmp.SnmpPDU{}
	for _, o := range oids {
		if p, ok := f.get[o]; ok {
			out = append(out, p)
		} else {
			out = append(out, gosnmp.SnmpPDU{Name: o, Type: gosnmp.NoSuchObject})
		}
	}
	return out, nil
}

func (f *fakeSession) Walk(root string) ([]gosnmp.SnmpPDU, error) {
	pdus, ok := f.walk[root]
	if !ok {
		return nil, errors.New("no such table")
	}
	return pdus, nil
}

func (f *fakeSession) Close() {}

func pdu(oid string, t gosnmp.Asn1BER, v any) gosnmp.SnmpPDU {
	return gosnmp.SnmpPDU{Name: oid, Type: t, Value: v}
}

func systemGroup() map[string]gosnmp.SnmpPDU {
	return map[string]gosnmp.SnmpPDU{
		oidSysDescr:  pdu(oidSysDescr, gosnmp.OctetString, []byte("Switch\x00 OS 1.2")),
		oidSysName:   pdu(oidSysName, gosnmp.OctetString, []byte("sw-core")),
		oidSysUpTime: pdu(oidSysUpTime, gosnmp.TimeTicks, uint32(123400)),
	}
}

func withFakes(t *testing.T, sess *fakeSession, pingErr error) {
	t.Helper()
	oldPing, oldDial := pingFunc, dialSNMP
	pingFunc = func(context.Context, string, time.Duration) (float64, error) {
		if pingErr != nil {
			return 0, pingErr
		}
		return 3, nil
	}
	dialSNMP = func(context.Context, Target) (snmpSession, error) {
		if sess == nil {
			return nil, errors.New("dial refused")
		}
		return sess, nil
	}
	t.Cleanup(func() { pingFunc, dialSNMP = oldPing, oldDial })
}

func v2c() *SNMPCredential { return &SNMPCredential{Version: "v2c", Community: "public"} }

func TestValidateTarget(t *testing.T) {
	ok := []Target{
		{ID: "a", Address: "192.168.1.10"},
		{ID: "b", Address: "printer.lan", SNMP: v2c()},
		{ID: "c", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v3", Username: "u", SecurityLevel: "authPriv",
			AuthProtocol: "SHA256", AuthPassword: "x", PrivProtocol: "AES", PrivPassword: "y"}},
	}
	for _, tg := range ok {
		if err := ValidateTarget(tg); err != nil {
			t.Errorf("%s: unexpected error %v", tg.ID, err)
		}
	}
	bad := []Target{
		{ID: "", Address: "10.0.0.1"},
		{ID: "a", Address: ""},
		{ID: "a", Address: "http://10.0.0.1"},
		{ID: "a", Address: "127.0.0.1"},
		{ID: "a", Address: "224.0.0.1"},
		{ID: "a", Address: "0.0.0.0"},
		{ID: "a", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v2c"}},
		{ID: "a", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v1", Community: "public"}},
		{ID: "a", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v3", Username: "u", AuthPassword: "x",
			AuthProtocol: "MD5", SecurityLevel: "authNoPriv"}},
		{ID: "a", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v3", Username: "u", AuthPassword: "x",
			AuthProtocol: "SHA", SecurityLevel: "authPriv", PrivProtocol: "DES", PrivPassword: "y"}},
		{ID: "a", Address: "10.0.0.1", SNMP: &SNMPCredential{Version: "v3", Username: "u", AuthPassword: "x",
			AuthProtocol: "SHA", SecurityLevel: "noAuthNoPriv"}},
	}
	for i, tg := range bad {
		if err := ValidateTarget(tg); err == nil {
			t.Errorf("bad[%d] %+v accepted", i, tg)
		}
	}
}

func TestSchedulerApplyAndDue(t *testing.T) {
	s := NewScheduler()
	errs := s.Apply(Config{Enabled: true, Changed: true, ETag: "e1", Targets: []Target{
		{ID: "a", Address: "10.0.0.1", IntervalSeconds: 60},
		{ID: "b", Address: "10.0.0.2", IntervalSeconds: 5}, // clamped to MinInterval
		{ID: "bad", Address: "127.0.0.1"},
	}})
	if len(errs) != 1 || s.ETag() != "e1" {
		t.Fatalf("errs=%v etag=%q", errs, s.ETag())
	}
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	if due := s.Due(now); len(due) != 2 {
		t.Fatalf("first round due=%d", len(due))
	}
	if due := s.Due(now.Add(10 * time.Second)); len(due) != 0 {
		t.Fatalf("nothing should be due, got %d", len(due))
	}
	due := s.Due(now.Add(31 * time.Second))
	if len(due) != 1 || due[0].ID != "b" {
		t.Fatalf("expected b after 31s, got %+v", due)
	}
	// Unchanged config keeps the schedule; a new one keeps known targets' slots.
	s.Apply(Config{Enabled: true, Changed: false})
	s.Apply(Config{Enabled: true, Changed: true, ETag: "e2", Targets: []Target{{ID: "a", Address: "10.0.0.1", IntervalSeconds: 60}}})
	if due := s.Due(now.Add(40 * time.Second)); len(due) != 0 {
		t.Fatalf("a keeps its slot, got %d due", len(due))
	}
	// Disabled clears everything.
	s.Apply(Config{Enabled: false})
	if s.ETag() != "" || len(s.Due(now.Add(time.Hour))) != 0 {
		t.Fatal("disabled config must clear targets")
	}
}

func TestSchedulerCapsTargets(t *testing.T) {
	targets := make([]Target, MaxTargets+5)
	for i := range targets {
		targets[i] = Target{ID: fmt.Sprintf("t%04d", i), Address: fmt.Sprintf("10.1.%d.%d", i/250, i%250+1)}
	}
	s := NewScheduler()
	errs := s.Apply(Config{Enabled: true, Changed: true, Targets: targets})
	if len(errs) != 1 || len(s.Due(time.Now())) != MaxTargets {
		t.Fatalf("errs=%v", errs)
	}
}

func TestPollOneSystemAndInterfaces(t *testing.T) {
	sess := &fakeSession{get: systemGroup(), walk: map[string][]gosnmp.SnmpPDU{
		oidIfDescr: {
			pdu(oidIfDescr+".1", gosnmp.OctetString, []byte("eth0")),
			pdu(oidIfDescr+".2", gosnmp.OctetString, []byte("eth1")),
		},
		oidIfName:        {pdu(oidIfName+".1", gosnmp.OctetString, []byte("Gi0/1"))},
		oidIfOperStatus:  {pdu(oidIfOperStatus+".1", gosnmp.Integer, 1), pdu(oidIfOperStatus+".2", gosnmp.Integer, 2)},
		oidIfAdminStatus: {pdu(oidIfAdminStatus+".1", gosnmp.Integer, 1), pdu(oidIfAdminStatus+".2", gosnmp.Integer, 1)},
		oidIfSpeed:       {pdu(oidIfSpeed+".1", gosnmp.Gauge32, uint(100000000))},
		oidIfHighSpeed:   {pdu(oidIfHighSpeed+".1", gosnmp.Gauge32, uint(1000))},
		oidIfInOctets:    {pdu(oidIfInOctets+".1", gosnmp.Counter32, uint(10))},
		oidIfHCInOctets:  {pdu(oidIfHCInOctets+".1", gosnmp.Counter64, uint64(1)<<40)},
		oidIfInErrors:    {pdu(oidIfInErrors+".2", gosnmp.Counter32, uint(7))},
	}}
	withFakes(t, sess, nil)
	s := PollOne(context.Background(), Target{ID: "x", Address: "10.0.0.1", Kind: "switch", SNMP: v2c()})
	if !s.Reachable || s.LatencyMs == nil || *s.LatencyMs != 3 || s.SNMP == nil || !s.SNMP.OK {
		t.Fatalf("sample=%+v", s)
	}
	d := s.SNMP
	if d.SysName != "sw-core" || d.SysDescr != "Switch OS 1.2" || d.UptimeSeconds == nil || *d.UptimeSeconds != 1234 {
		t.Fatalf("system group %+v", d)
	}
	if len(d.Interfaces) != 2 {
		t.Fatalf("interfaces %+v", d.Interfaces)
	}
	i1, i2 := d.Interfaces[0], d.Interfaces[1]
	if i1.Name != "Gi0/1" || i1.OperStatus != "up" || i1.SpeedBps != 1_000_000_000 || i1.InOctets != uint64(1)<<40 {
		t.Fatalf("if1 %+v", i1)
	}
	if i2.Name != "eth1" || i2.OperStatus != "down" || i2.InErrors != 7 {
		t.Fatalf("if2 %+v", i2)
	}
	if d.Supplies == nil || len(d.Supplies) != 0 || d.UPS != nil {
		t.Fatal("switch must not report supplies or UPS")
	}
}

func TestPollOnePrinterSupplies(t *testing.T) {
	sess := &fakeSession{get: systemGroup(), walk: map[string][]gosnmp.SnmpPDU{
		oidIfDescr: {},
		oidSupplyDescr: {
			pdu(oidSupplyDescr+".1.1", gosnmp.OctetString, []byte("Black Toner")),
			pdu(oidSupplyDescr+".1.2", gosnmp.OctetString, []byte("Waste")),
		},
		oidSupplyMax:   {pdu(oidSupplyMax+".1.1", gosnmp.Integer, 2000), pdu(oidSupplyMax+".1.2", gosnmp.Integer, -2)},
		oidSupplyLevel: {pdu(oidSupplyLevel+".1.1", gosnmp.Integer, 200), pdu(oidSupplyLevel+".1.2", gosnmp.Integer, -3)},
	}}
	withFakes(t, sess, nil)
	s := PollOne(context.Background(), Target{ID: "p", Address: "10.0.0.5", Kind: "printer", SNMP: v2c()})
	sup := s.SNMP.Supplies
	if len(sup) != 2 || sup[0].Description != "Black Toner" || sup[0].LevelPercent == nil || *sup[0].LevelPercent != 10 {
		t.Fatalf("supplies %+v", sup)
	}
	if sup[1].LevelPercent != nil {
		t.Fatal("negative (unknown) levels must not become a percentage")
	}
}

func TestPollOneUPS(t *testing.T) {
	g := systemGroup()
	g[oidUpsBatteryStatus] = pdu(oidUpsBatteryStatus, gosnmp.Integer, 3)
	g[oidUpsMinutesLeft] = pdu(oidUpsMinutesLeft, gosnmp.Integer, 12)
	g[oidUpsChargeLeft] = pdu(oidUpsChargeLeft, gosnmp.Integer, 40)
	g[oidUpsOutputSource] = pdu(oidUpsOutputSource, gosnmp.Integer, 5)
	withFakes(t, &fakeSession{get: g, walk: map[string][]gosnmp.SnmpPDU{oidIfDescr: {}}}, nil)
	s := PollOne(context.Background(), Target{ID: "u", Address: "10.0.0.6", Kind: "ups", SNMP: v2c()})
	u := s.SNMP.UPS
	if u == nil || u.OnBattery == nil || !*u.OnBattery || *u.ChargePercent != 40 || *u.RuntimeMinutes != 12 || u.BatteryStatus != "low" {
		t.Fatalf("ups %+v", u)
	}
}

func TestPollOneFailures(t *testing.T) {
	// No ping support and SNMP refused: unreachable, with the SNMP error.
	withFakes(t, nil, ErrPingUnsupported)
	s := PollOne(context.Background(), Target{ID: "x", Address: "10.0.0.1", SNMP: v2c()})
	if s.Reachable || s.SNMP == nil || s.SNMP.OK || !strings.Contains(s.SNMP.Error, "dial refused") || s.Error != "" {
		t.Fatalf("sample %+v snmp %+v", s, s.SNMP)
	}
	// Ping fails but SNMP answers: reachable, ICMP error recorded.
	withFakes(t, &fakeSession{get: systemGroup(), walk: map[string][]gosnmp.SnmpPDU{}}, errors.New("timeout"))
	s = PollOne(context.Background(), Target{ID: "x", Address: "10.0.0.1", SNMP: v2c()})
	if !s.Reachable || s.LatencyMs != nil || !strings.Contains(s.Error, "icmp: timeout") || !strings.Contains(s.SNMP.Error, "interfaces") {
		t.Fatalf("sample %+v", s)
	}
	// SNMP answers with no system data: not OK.
	withFakes(t, &fakeSession{get: map[string]gosnmp.SnmpPDU{}}, errors.New("timeout"))
	s = PollOne(context.Background(), Target{ID: "x", Address: "10.0.0.1", SNMP: v2c()})
	if s.Reachable || s.SNMP.OK {
		t.Fatalf("sample %+v", s)
	}
	// ICMP only.
	withFakes(t, nil, nil)
	s = PollOne(context.Background(), Target{ID: "x", Address: "10.0.0.1"})
	if !s.Reachable || s.SNMP != nil {
		t.Fatalf("sample %+v", s)
	}
}

func TestCleanStringAndHelpers(t *testing.T) {
	if got := cleanString([]byte("a\x01b\xffc  "), 10); got != "abc" {
		t.Fatalf("got %q", got)
	}
	if got := cleanString([]byte("ñññ"), 3); got != "ñ" {
		t.Fatalf("utf8 cut %q", got)
	}
	if cleanString(42, 10) != "" {
		t.Fatal("non-string must be empty")
	}
	if idx, ok := indexAfter("1.3.6.1.2.1.2.2.1.2.15", oidIfDescr); !ok || idx != 15 {
		t.Fatalf("indexAfter %d %v", idx, ok)
	}
	if _, ok := indexAfter(oidIfDescr+".1.2", oidIfDescr); ok {
		t.Fatal("compound index must be rejected")
	}
	if _, ok := toUint(-1); ok {
		t.Fatal("negative must not be uint")
	}
}

// TestPollAllLoad: 200 targets, each taking 200 ms of SNMP, finish well within
// one 60 s cycle at the default concurrency and never exceed it.
func TestPollAllLoad(t *testing.T) {
	var inFlight, peak int64
	oldPing, oldDial := pingFunc, dialSNMP
	pingFunc = func(context.Context, string, time.Duration) (float64, error) { return 1, nil }
	dialSNMP = func(context.Context, Target) (snmpSession, error) {
		n := atomic.AddInt64(&inFlight, 1)
		for {
			p := atomic.LoadInt64(&peak)
			if n <= p || atomic.CompareAndSwapInt64(&peak, p, n) {
				break
			}
		}
		return &countingSession{fakeSession: fakeSession{get: systemGroup(), walk: map[string][]gosnmp.SnmpPDU{oidIfDescr: {}}, delay: 200 * time.Millisecond}, inFlight: &inFlight}, nil
	}
	t.Cleanup(func() { pingFunc, dialSNMP = oldPing, oldDial })

	targets := make([]Target, 200)
	for i := range targets {
		targets[i] = Target{ID: fmt.Sprintf("t%03d", i), Address: fmt.Sprintf("10.2.0.%d", i+1), SNMP: v2c()}
	}
	start := time.Now()
	samples := PollAll(context.Background(), targets, 0)
	elapsed := time.Since(start)
	if len(samples) != 200 {
		t.Fatalf("got %d samples", len(samples))
	}
	for _, s := range samples {
		if !s.Reachable || !s.SNMP.OK {
			t.Fatalf("sample %+v", s)
		}
	}
	if peak > DefaultConcurrency {
		t.Fatalf("peak concurrency %d > %d", peak, DefaultConcurrency)
	}
	if elapsed > 60*time.Second {
		t.Fatalf("200 targets took %s", elapsed)
	}
	t.Logf("200 targets in %s, peak concurrency %d", elapsed, peak)
}

type countingSession struct {
	fakeSession
	inFlight *int64
}

func (c *countingSession) Close() { atomic.AddInt64(c.inFlight, -1) }

func TestPollAllHonoursCancel(t *testing.T) {
	withFakes(t, nil, nil)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if got := PollAll(ctx, []Target{{ID: "a", Address: "10.0.0.1"}}, 1); len(got) != 0 {
		t.Fatalf("cancelled poll returned %d", len(got))
	}
}
