package netprobe

import (
	"context"
	"errors"
	"fmt"
	"net"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/gosnmp/gosnmp"
)

// Fixed, read-only OIDs. The API cannot ask for anything else.
const (
	oidSysDescr  = ".1.3.6.1.2.1.1.1.0"
	oidSysUpTime = ".1.3.6.1.2.1.1.3.0"
	oidSysName   = ".1.3.6.1.2.1.1.5.0"

	oidIfDescr       = ".1.3.6.1.2.1.2.2.1.2"
	oidIfSpeed       = ".1.3.6.1.2.1.2.2.1.5"
	oidIfAdminStatus = ".1.3.6.1.2.1.2.2.1.7"
	oidIfOperStatus  = ".1.3.6.1.2.1.2.2.1.8"
	oidIfInOctets    = ".1.3.6.1.2.1.2.2.1.10"
	oidIfInErrors    = ".1.3.6.1.2.1.2.2.1.14"
	oidIfOutOctets   = ".1.3.6.1.2.1.2.2.1.16"
	oidIfOutErrors   = ".1.3.6.1.2.1.2.2.1.20"
	oidIfName        = ".1.3.6.1.2.1.31.1.1.1.1"
	oidIfHCInOctets  = ".1.3.6.1.2.1.31.1.1.1.6"
	oidIfHCOutOctets = ".1.3.6.1.2.1.31.1.1.1.10"
	oidIfHighSpeed   = ".1.3.6.1.2.1.31.1.1.1.15"

	oidSupplyDescr = ".1.3.6.1.2.1.43.11.1.1.6"
	oidSupplyMax   = ".1.3.6.1.2.1.43.11.1.1.8"
	oidSupplyLevel = ".1.3.6.1.2.1.43.11.1.1.9"

	oidUpsBatteryStatus = ".1.3.6.1.2.1.33.1.2.1.0"
	oidUpsMinutesLeft   = ".1.3.6.1.2.1.33.1.2.3.0"
	oidUpsChargeLeft    = ".1.3.6.1.2.1.33.1.2.4.0"
	oidUpsOutputSource  = ".1.3.6.1.2.1.33.1.4.1.0"
)

// maxHighSpeedMbps keeps ifHighSpeed*1e6 inside the API's signed 64-bit range.
const maxHighSpeedMbps = 9_000_000_000_000

var authProtocols = map[string]gosnmp.SnmpV3AuthProtocol{
	"SHA": gosnmp.SHA, "SHA256": gosnmp.SHA256, "SHA512": gosnmp.SHA512,
}

var privProtocols = map[string]gosnmp.SnmpV3PrivProtocol{
	"AES": gosnmp.AES, "AES256": gosnmp.AES256,
}

// snmpSession is the read-only subset of SNMP the probe uses.
type snmpSession interface {
	Get(oids []string) ([]gosnmp.SnmpPDU, error)
	Walk(root string) ([]gosnmp.SnmpPDU, error)
	Close()
}

type goSNMPSession struct{ g *gosnmp.GoSNMP }

func (s goSNMPSession) Get(oids []string) ([]gosnmp.SnmpPDU, error) {
	pkt, err := s.g.Get(oids)
	if err != nil {
		return nil, err
	}
	return pkt.Variables, nil
}

func (s goSNMPSession) Walk(root string) ([]gosnmp.SnmpPDU, error) {
	if s.g.Version == gosnmp.Version1 {
		return s.g.WalkAll(root)
	}
	return s.g.BulkWalkAll(root)
}

func (s goSNMPSession) Close() {
	if s.g.Conn != nil {
		_ = s.g.Conn.Close()
	}
}

func dialGoSNMP(ctx context.Context, t Target) (snmpSession, error) {
	cred := t.SNMP
	g := &gosnmp.GoSNMP{
		Target:             t.Address,
		Port:               161,
		Transport:          "udp",
		Timeout:            snmpTimeout,
		Retries:            1,
		MaxRepetitions:     25,
		MaxOids:            gosnmp.MaxOids,
		Context:            ctx,
		ExponentialTimeout: false,
	}
	switch cred.Version {
	case "v2c":
		g.Version = gosnmp.Version2c
		g.Community = cred.Community
	case "v3":
		g.Version = gosnmp.Version3
		g.SecurityModel = gosnmp.UserSecurityModel
		params := &gosnmp.UsmSecurityParameters{
			UserName:                 cred.Username,
			AuthenticationProtocol:   authProtocols[cred.AuthProtocol],
			AuthenticationPassphrase: cred.AuthPassword,
			PrivacyProtocol:          gosnmp.NoPriv,
		}
		g.MsgFlags = gosnmp.AuthNoPriv
		if cred.SecurityLevel == "authPriv" {
			g.MsgFlags = gosnmp.AuthPriv
			params.PrivacyProtocol = privProtocols[cred.PrivProtocol]
			params.PrivacyPassphrase = cred.PrivPassword
		}
		g.SecurityParameters = params
	default:
		return nil, fmt.Errorf("unsupported snmp version %q", cred.Version)
	}
	if err := g.Connect(); err != nil {
		return nil, err
	}
	return goSNMPSession{g: g}, nil
}

// collectSNMP reads the system group and, best effort, the interface, printer
// and UPS tables. Only the system group decides whether SNMP answered.
func collectSNMP(ctx context.Context, t Target) SNMPData {
	data := SNMPData{Interfaces: []Interface{}, Supplies: []Supply{}}
	sess, err := dialSNMP(ctx, t)
	if err != nil {
		data.Error = truncate("snmp: "+err.Error(), 500)
		return data
	}
	defer sess.Close()

	pdus, err := sess.Get([]string{oidSysDescr, oidSysUpTime, oidSysName})
	if err != nil {
		data.Error = truncate("snmp: "+err.Error(), 500)
		return data
	}
	answered := false
	for _, p := range pdus {
		switch normalizeOID(p.Name) {
		case oidSysDescr:
			data.SysDescr, answered = cleanString(p.Value, 2000), answered || isValue(p)
		case oidSysName:
			data.SysName, answered = cleanString(p.Value, 255), answered || isValue(p)
		case oidSysUpTime:
			if ticks, ok := toUint(p.Value); ok {
				secs := int64(ticks / 100)
				data.UptimeSeconds = &secs
				answered = true
			}
		}
	}
	if !answered {
		data.Error = "snmp: no system information returned"
		return data
	}
	data.OK = true

	var problems []string
	if ifs, err := collectInterfaces(sess); err != nil {
		problems = append(problems, "interfaces: "+err.Error())
	} else {
		data.Interfaces = ifs
	}
	if t.Kind == "printer" {
		if supplies, err := collectSupplies(sess); err != nil {
			problems = append(problems, "supplies: "+err.Error())
		} else {
			data.Supplies = supplies
		}
	}
	if t.Kind == "ups" {
		if ups, err := collectUPS(sess); err != nil {
			problems = append(problems, "ups: "+err.Error())
		} else {
			data.UPS = ups
		}
	}
	data.Error = truncate(strings.Join(problems, "; "), 500)
	return data
}

func collectInterfaces(sess snmpSession) ([]Interface, error) {
	rows := map[int]*Interface{}
	row := func(idx int) *Interface {
		if r, ok := rows[idx]; ok {
			return r
		}
		if len(rows) >= maxInterfaces {
			return nil
		}
		r := &Interface{Index: idx, OperStatus: "unknown", AdminStatus: "unknown"}
		rows[idx] = r
		return r
	}
	columns := []string{
		oidIfDescr, oidIfOperStatus, oidIfAdminStatus, oidIfSpeed, oidIfInOctets, oidIfOutOctets,
		oidIfInErrors, oidIfOutErrors, oidIfName, oidIfHCInOctets, oidIfHCOutOctets, oidIfHighSpeed,
	}
	for _, col := range columns {
		pdus, err := sess.Walk(col)
		if err != nil {
			if col == oidIfDescr {
				return nil, err // ifTable missing entirely
			}
			continue // ifXTable is optional
		}
		for _, p := range pdus {
			idx, ok := indexAfter(p.Name, col)
			if !ok || !isValue(p) {
				continue
			}
			r := row(idx)
			if r == nil {
				continue
			}
			n, _ := toUint(p.Value)
			switch col {
			case oidIfDescr:
				if r.Name == "" {
					r.Name = cleanString(p.Value, 128)
				}
			case oidIfName:
				if name := cleanString(p.Value, 128); name != "" {
					r.Name = name
				}
			case oidIfOperStatus:
				r.OperStatus = ifStatus(n)
			case oidIfAdminStatus:
				r.AdminStatus = ifStatus(n)
			case oidIfSpeed:
				if r.SpeedBps == 0 {
					r.SpeedBps = n
				}
			case oidIfHighSpeed:
				if n > 0 && n < maxHighSpeedMbps {
					r.SpeedBps = n * 1_000_000
				}
			case oidIfInOctets:
				if r.InOctets == 0 {
					r.InOctets = n
				}
			case oidIfOutOctets:
				if r.OutOctets == 0 {
					r.OutOctets = n
				}
			case oidIfHCInOctets:
				r.InOctets = n
			case oidIfHCOutOctets:
				r.OutOctets = n
			case oidIfInErrors:
				r.InErrors = n
			case oidIfOutErrors:
				r.OutErrors = n
			}
		}
	}
	out := make([]Interface, 0, len(rows))
	for _, r := range rows {
		out = append(out, *r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Index < out[j].Index })
	return out, nil
}

func collectSupplies(sess snmpSession) ([]Supply, error) {
	type supply struct {
		descr      string
		max, level int64
		hasMax     bool
		hasLevel   bool
	}
	rows := map[string]*supply{}
	get := func(key string) *supply {
		if r, ok := rows[key]; ok {
			return r
		}
		r := &supply{}
		rows[key] = r
		return r
	}
	for _, col := range []string{oidSupplyDescr, oidSupplyMax, oidSupplyLevel} {
		pdus, err := sess.Walk(col)
		if err != nil {
			return nil, err
		}
		for _, p := range pdus {
			key := strings.TrimPrefix(normalizeOID(p.Name), col+".")
			if key == normalizeOID(p.Name) || !isValue(p) {
				continue
			}
			r := get(key)
			switch col {
			case oidSupplyDescr:
				r.descr = cleanString(p.Value, 128)
			case oidSupplyMax:
				r.max, r.hasMax = toInt(p.Value)
			case oidSupplyLevel:
				r.level, r.hasLevel = toInt(p.Value)
			}
		}
	}
	keys := make([]string, 0, len(rows))
	for k := range rows {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out := []Supply{}
	for _, k := range keys {
		if len(out) >= maxSupplies {
			break
		}
		r := rows[k]
		s := Supply{Description: r.descr}
		// Negative values mean "unknown"/"some remaining" (RFC 3805).
		if r.hasMax && r.hasLevel && r.max > 0 && r.level >= 0 {
			pct := float64(r.level) * 100 / float64(r.max)
			if pct > 100 {
				pct = 100
			}
			s.LevelPercent = &pct
		}
		out = append(out, s)
	}
	return out, nil
}

func collectUPS(sess snmpSession) (*UPS, error) {
	pdus, err := sess.Get([]string{oidUpsBatteryStatus, oidUpsMinutesLeft, oidUpsChargeLeft, oidUpsOutputSource})
	if err != nil {
		return nil, err
	}
	ups := &UPS{}
	found := false
	for _, p := range pdus {
		n, ok := toInt(p.Value)
		if !ok || !isValue(p) {
			continue
		}
		found = true
		switch normalizeOID(p.Name) {
		case oidUpsBatteryStatus:
			ups.BatteryStatus = map[int64]string{1: "unknown", 2: "normal", 3: "low", 4: "depleted"}[n]
		case oidUpsMinutesLeft:
			if n >= 0 && n <= 100_000 {
				m := int(n)
				ups.RuntimeMinutes = &m
			}
		case oidUpsChargeLeft:
			c := float64(n)
			if c >= 0 && c <= 100 {
				ups.ChargePercent = &c
			}
		case oidUpsOutputSource:
			onBattery := n == 5 // battery(5)
			ups.OnBattery = &onBattery
		}
	}
	if !found {
		return nil, errors.New("UPS-MIB not available")
	}
	return ups, nil
}

func ifStatus(n uint64) string {
	switch n {
	case 1:
		return "up"
	case 2:
		return "down"
	case 3:
		return "testing"
	case 5:
		return "dormant"
	case 6:
		return "notPresent"
	case 7:
		return "lowerLayerDown"
	default:
		return "unknown"
	}
}

func normalizeOID(oid string) string {
	if !strings.HasPrefix(oid, ".") {
		return "." + oid
	}
	return oid
}

func indexAfter(name, column string) (int, bool) {
	rest := strings.TrimPrefix(normalizeOID(name), column+".")
	if rest == normalizeOID(name) || strings.Contains(rest, ".") {
		return 0, false
	}
	idx, err := strconv.Atoi(rest)
	return idx, err == nil && idx >= 0 && idx <= 1<<31
}

func isValue(p gosnmp.SnmpPDU) bool {
	switch p.Type {
	case gosnmp.NoSuchObject, gosnmp.NoSuchInstance, gosnmp.EndOfMibView, gosnmp.Null:
		return false
	}
	return p.Value != nil
}

func toUint(v any) (uint64, bool) {
	switch v.(type) {
	case nil, string, []byte:
		return 0, false
	}
	b := gosnmp.ToBigInt(v)
	if b == nil || b.Sign() < 0 || !b.IsUint64() {
		return 0, false
	}
	return b.Uint64(), true
}

func toInt(v any) (int64, bool) {
	switch v.(type) {
	case nil, string, []byte:
		return 0, false
	}
	b := gosnmp.ToBigInt(v)
	if b == nil || !b.IsInt64() {
		return 0, false
	}
	return b.Int64(), true
}

func cleanString(v any, limit int) string {
	var s string
	switch x := v.(type) {
	case []byte:
		s = string(x)
	case string:
		s = x
	default:
		return ""
	}
	s = strings.ToValidUTF8(s, "")
	s = strings.Map(func(r rune) rune {
		if r == utf8.RuneError || (r < 0x20 && r != '\t' && r != '\n') || r == 0x7f {
			return -1
		}
		return r
	}, s)
	s = strings.TrimSpace(s)
	if len(s) > limit {
		s = s[:limit]
		for !utf8.ValidString(s) {
			s = s[:len(s)-1]
		}
	}
	return s
}

// resolveIPv4 returns the first IPv4 address of host (ICMP via iphlpapi is IPv4 only).
func resolveIPv4(ctx context.Context, host string) (net.IP, error) {
	if ip := net.ParseIP(host); ip != nil {
		if v4 := ip.To4(); v4 != nil {
			return v4, nil
		}
		return nil, errors.New("IPv6 echo not supported")
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	ips, err := net.DefaultResolver.LookupIP(ctx, "ip4", host)
	if err != nil {
		return nil, err
	}
	if len(ips) == 0 {
		return nil, fmt.Errorf("no IPv4 address for %s", host)
	}
	return ips[0].To4(), nil
}
