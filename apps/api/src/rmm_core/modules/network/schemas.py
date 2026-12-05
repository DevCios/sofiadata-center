from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rmm_core.shared import netprobe

# --- Credentials --------------------------------------------------------------


class CredentialCreate(BaseModel):
    """SNMP credential. Secrets are write-only: no response ever contains them."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    snmp_version: Literal["v2c", "v3"]
    community: str = Field(default="", max_length=128)
    username: str = Field(default="", max_length=64)
    security_level: Literal["", "authNoPriv", "authPriv"] = ""
    auth_protocol: Literal["", "SHA", "SHA256", "SHA512"] = ""
    auth_password: str = Field(default="", max_length=128)
    priv_protocol: Literal["", "AES", "AES256"] = ""
    priv_password: str = Field(default="", max_length=128)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("El nombre es obligatorio.")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> CredentialCreate:
        v3_fields = (self.username, self.security_level, self.auth_protocol, self.auth_password,
                     self.priv_protocol, self.priv_password)
        if self.snmp_version == "v2c":
            if not self.community:
                raise ValueError("SNMP v2c necesita una comunidad.")
            if any(v3_fields):
                raise ValueError("Los campos de SNMP v3 no aplican a v2c.")
            return self
        if self.community:
            raise ValueError("La comunidad no aplica a SNMP v3.")
        if not self.username or not self.security_level or not self.auth_protocol:
            raise ValueError("SNMP v3 necesita usuario, nivel de seguridad y protocolo de autenticación.")
        if len(self.auth_password) < 8:
            raise ValueError("La clave de autenticación de SNMP v3 debe tener al menos 8 caracteres.")
        if self.security_level == "authPriv":
            if not self.priv_protocol or len(self.priv_password) < 8:
                raise ValueError("authPriv necesita protocolo de cifrado y una clave de al menos 8 caracteres.")
        elif self.priv_protocol or self.priv_password:
            raise ValueError("authNoPriv no usa cifrado.")
        return self

    def secret(self) -> dict[str, str]:
        if self.snmp_version == "v2c":
            return {"community": self.community}
        secret = {"auth_password": self.auth_password}
        if self.security_level == "authPriv":
            secret["priv_password"] = self.priv_password
        return secret


class CredentialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    snmp_version: str
    username: str
    security_level: str
    auth_protocol: str
    priv_protocol: str
    created_at: datetime
    updated_at: datetime
    device_count: int = 0


# --- Probes -------------------------------------------------------------------


class ProbeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: uuid.UUID


class ProbeOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    device_id: uuid.UUID
    hostname: str
    site_id: uuid.UUID
    site_name: str | None
    enabled: bool
    agent_version: str
    supported: bool
    device_status: str
    last_seen_at: datetime | None
    target_count: int
    created_at: datetime


# --- Network devices ----------------------------------------------------------


def _address(value: str) -> str:
    return netprobe.normalize_address(value)


class NetworkDeviceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site_id: uuid.UUID
    name: str = Field(min_length=1, max_length=120)
    address: str = Field(min_length=1, max_length=255)
    kind: Literal["router", "switch", "firewall", "access_point", "printer", "ups", "other"]
    credential_id: uuid.UUID | None = None
    probe_id: uuid.UUID | None = None
    poll_interval_seconds: int = Field(
        default=60, ge=netprobe.MIN_INTERVAL_SECONDS, le=netprobe.MAX_INTERVAL_SECONDS
    )

    @field_validator("address")
    @classmethod
    def _normalize(cls, value: str) -> str:
        return _address(value)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("El nombre es obligatorio.")
        return value


class NetworkDeviceUpdate(BaseModel):
    """Partial update; send `credential_id`/`probe_id` as null to clear them."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, min_length=1, max_length=255)
    kind: Literal["router", "switch", "firewall", "access_point", "printer", "ups", "other"] | None = None
    credential_id: uuid.UUID | None = None
    probe_id: uuid.UUID | None = None
    poll_interval_seconds: int | None = Field(
        default=None, ge=netprobe.MIN_INTERVAL_SECONDS, le=netprobe.MAX_INTERVAL_SECONDS
    )
    enabled: bool | None = None

    @field_validator("address")
    @classmethod
    def _normalize(cls, value: str | None) -> str | None:
        return None if value is None else _address(value)


EFFECTIVE_STATUSES = ("up", "down", "unknown", "no_probe", "disabled")


class NetworkDeviceOut(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    site_id: uuid.UUID
    site_name: str | None
    name: str
    address: str
    kind: str
    credential_id: uuid.UUID | None
    credential_name: str | None
    probe_id: uuid.UUID | None
    probe_hostname: str | None
    poll_interval_seconds: int
    enabled: bool
    status: str
    effective_status: str
    last_polled_at: datetime | None
    last_up_at: datetime | None
    latency_ms: float | None
    sys_name: str
    uptime_seconds: int | None
    open_alerts: int
    created_at: datetime


class NetworkDeviceDetailOut(NetworkDeviceOut):
    sys_descr: str
    interfaces: list[dict[str, Any]]
    supplies: list[dict[str, Any]]
    ups: dict[str, Any]
    last_error: str | None
    availability_24h: float | None


class NetworkSampleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    collected_at: datetime
    reachable: bool
    latency_ms: float | None
    snmp_ok: bool
    interfaces_up: int
    interfaces_down: int
    in_errors: int
    out_errors: int


# --- Agent contract -----------------------------------------------------------


class AgentNetworkConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    etag: str = Field(default="", max_length=128)


class AgentSnmpTarget(BaseModel):
    version: str
    community: str = ""
    username: str = ""
    security_level: str = ""
    auth_protocol: str = ""
    auth_password: str = ""
    priv_protocol: str = ""
    priv_password: str = ""


class AgentNetworkTarget(BaseModel):
    id: uuid.UUID
    address: str
    kind: str
    interval_seconds: int
    snmp: AgentSnmpTarget | None


class AgentNetworkConfigResponse(BaseModel):
    enabled: bool
    changed: bool
    etag: str
    targets: list[AgentNetworkTarget] = Field(default_factory=list)
    reason: str = ""


_OPER_STATUSES = Literal["up", "down", "testing", "unknown", "dormant", "notPresent", "lowerLayerDown"]


class AgentInterface(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0, le=2**31)
    name: str = Field(default="", max_length=128)
    oper_status: _OPER_STATUSES = "unknown"
    admin_status: _OPER_STATUSES = "unknown"
    speed_bps: int = Field(default=0, ge=0, le=2**63 - 1)
    in_octets: int = Field(default=0, ge=0, le=2**64 - 1)
    out_octets: int = Field(default=0, ge=0, le=2**64 - 1)
    in_errors: int = Field(default=0, ge=0, le=2**63 - 1)
    out_errors: int = Field(default=0, ge=0, le=2**63 - 1)


class AgentSupply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(default="", max_length=128)
    level_percent: float | None = Field(default=None, ge=0, le=100)


class AgentUps(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on_battery: bool | None = None
    charge_percent: float | None = Field(default=None, ge=0, le=100)
    runtime_minutes: int | None = Field(default=None, ge=0, le=100_000)
    battery_status: str = Field(default="", max_length=32)


class AgentSnmpData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    error: str = Field(default="", max_length=500)
    sys_name: str = Field(default="", max_length=255)
    sys_descr: str = Field(default="", max_length=2000)
    uptime_seconds: int | None = Field(default=None, ge=0, le=2**40)
    interfaces: list[AgentInterface] = Field(default_factory=list, max_length=netprobe.MAX_INTERFACES)
    supplies: list[AgentSupply] = Field(default_factory=list, max_length=netprobe.MAX_SUPPLIES)
    ups: AgentUps | None = None


class AgentNetworkSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network_device_id: uuid.UUID
    collected_at: datetime
    reachable: bool
    latency_ms: float | None = Field(default=None, ge=0, le=60_000)
    error: str = Field(default="", max_length=500)
    snmp: AgentSnmpData | None = None


class AgentNetworkSamplesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    samples: list[AgentNetworkSample] = Field(max_length=netprobe.MAX_SAMPLES_PER_REQUEST)


class AgentNetworkSamplesResponse(BaseModel):
    accepted: int
    rejected: int
    alerts_triggered: int
    alerts_resolved: int
