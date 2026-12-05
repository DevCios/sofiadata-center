package netprobe

import (
	"context"
	"os"
	"testing"
)

// TestRealSNMPAgent polls a real snmpd when NETPROBE_SNMP_TARGET is set
// (docs/TESTING.md describes the disposable net-snmp container). It checks the
// v2c path and, when NETPROBE_SNMP_V3_USER is set, the v3 authPriv path.
func TestRealSNMPAgent(t *testing.T) {
	host := os.Getenv("NETPROBE_SNMP_TARGET")
	if host == "" {
		t.Skip("NETPROBE_SNMP_TARGET not set")
	}
	creds := map[string]*SNMPCredential{
		"v2c": {Version: "v2c", Community: os.Getenv("NETPROBE_SNMP_COMMUNITY")},
	}
	if user := os.Getenv("NETPROBE_SNMP_V3_USER"); user != "" {
		creds["v3"] = &SNMPCredential{
			Version: "v3", Username: user, SecurityLevel: "authPriv",
			AuthProtocol: "SHA", AuthPassword: os.Getenv("NETPROBE_SNMP_V3_AUTH"),
			PrivProtocol: "AES", PrivPassword: os.Getenv("NETPROBE_SNMP_V3_PRIV"),
		}
	}
	for name, cred := range creds {
		t.Run(name, func(t *testing.T) {
			target := Target{ID: "real", Address: host, Kind: "switch", SNMP: cred}
			if err := ValidateTarget(target); err != nil {
				t.Fatal(err)
			}
			data := collectSNMP(context.Background(), target)
			if !data.OK || data.SysDescr == "" || data.UptimeSeconds == nil {
				t.Fatalf("snmp data %+v", data)
			}
			if len(data.Interfaces) == 0 {
				t.Fatalf("no interfaces: %s", data.Error)
			}
			t.Logf("sysName=%q interfaces=%d first=%+v", data.SysName, len(data.Interfaces), data.Interfaces[0])
		})
	}
	t.Run("wrong community", func(t *testing.T) {
		data := collectSNMP(context.Background(), Target{ID: "real", Address: host, SNMP: &SNMPCredential{Version: "v2c", Community: "wrong-community"}})
		if data.OK || data.Error == "" {
			t.Fatalf("wrong community must fail: %+v", data)
		}
	})
}
