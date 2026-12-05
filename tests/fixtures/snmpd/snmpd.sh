apk add -q net-snmp >/dev/null
mkdir -p /var/lib/net-snmp
cat > /etc/snmp/snmpd.conf <<CONF
agentAddress udp:161
rocommunity e2e-community default
createUser e2euser SHA authpass123 AES privpass123
rouser e2euser priv
sysName probe-lab
CONF
exec snmpd -f -Lo -C -c /etc/snmp/snmpd.conf
