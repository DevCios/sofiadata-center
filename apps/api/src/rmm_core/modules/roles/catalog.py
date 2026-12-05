from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PermissionSeed:
    code: str
    domain: str
    description: str


@dataclass(frozen=True)
class RoleSeed:
    code: str
    name: str
    scope: str
    requires_mfa: bool
    permissions: tuple[str, ...]


SYSTEM_PERMISSIONS: tuple[PermissionSeed, ...] = (
    PermissionSeed("tenants:read", "tenants", "Consultar empresas cliente autorizadas"),
    PermissionSeed("tenants:create", "tenants", "Crear nuevas empresas cliente"),
    PermissionSeed("tenants:update", "tenants", "Actualizar configuración y estado de empresas"),
    PermissionSeed("sites:read", "sites", "Consultar sucursales del tenant"),
    PermissionSeed("sites:create", "sites", "Crear sucursales en el tenant"),
    PermissionSeed("sites:update", "sites", "Actualizar sucursales del tenant"),
    PermissionSeed("sites:delete", "sites", "Desactivar o dar de baja sucursales"),
    PermissionSeed("departments:read", "departments", "Consultar departamentos"),
    PermissionSeed("departments:create", "departments", "Crear departamentos"),
    PermissionSeed("departments:update", "departments", "Actualizar departamentos"),
    PermissionSeed("departments:delete", "departments", "Desactivar o dar de baja departamentos"),
    PermissionSeed("users:read", "users", "Consultar usuarios"),
    PermissionSeed("users:create", "users", "Crear usuarios y asignar membresías"),
    PermissionSeed("users:update", "users", "Actualizar usuarios, roles y revocar sesiones"),
    PermissionSeed("roles:read", "roles", "Consultar catálogo de roles y permisos"),
    PermissionSeed("audit:read", "audit", "Consultar registros de auditoría"),
    PermissionSeed("devices:read", "devices", "Consultar dispositivos enrolados y su estado"),
    PermissionSeed("devices:enroll", "devices", "Emitir y revocar tokens de enrolamiento de agentes"),
    PermissionSeed("devices:update", "devices", "Actualizar asignación de sucursal, departamento y metadatos de dispositivos"),
    PermissionSeed("devices:revoke", "devices", "Revocar la identidad criptográfica de dispositivos"),
    PermissionSeed("monitoring:read", "monitoring", "Consultar inventario HW/SW y métricas históricas de endpoints"),
    PermissionSeed("alerts:read", "alerts", "Consultar alertas generadas por monitoreo"),
    PermissionSeed("alerts:manage", "alerts", "Reconocer y resolver alertas de monitoreo"),
    PermissionSeed("remote:connect", "remote_access", "Solicitar y abrir sesiones de soporte remoto autorizadas"),
    PermissionSeed("remote:manage", "remote_access", "Consultar, finalizar y revocar sesiones de acceso remoto"),
    PermissionSeed("remote:policy_write", "remote_access", "Configurar políticas de consentimiento y acceso desatendido por tenant"),
    PermissionSeed("automation:read", "automation", "Consultar biblioteca de scripts, jobs y resultados de ejecución"),
    PermissionSeed("automation:write", "automation", "Crear scripts y programar/ejecutar tareas de automatización"),
    PermissionSeed("automation:approve", "automation", "Aprobar o rechazar tareas críticas y masivas de automatización"),
    PermissionSeed("network:read", "network", "Consultar dispositivos de red, sondas y su estado"),
    PermissionSeed("network:write", "network", "Gestionar dispositivos de red, sondas y credenciales SNMP"),
    PermissionSeed("tickets:read", "tickets", "Consultar tickets del Service Desk y su SLA"),
    PermissionSeed("tickets:write", "tickets", "Crear, asignar, comentar y cambiar el estado de tickets"),
    PermissionSeed("tickets:manage", "tickets", "Configurar el calendario laboral, los SLA y la automatización del Service Desk"),
)

ALL_PERMISSION_CODES = tuple(p.code for p in SYSTEM_PERMISSIONS)

SYSTEM_ROLES: tuple[RoleSeed, ...] = (
    RoleSeed(
        code="platform_superadmin",
        name="Platform Superadmin",
        scope="platform",
        requires_mfa=True,
        permissions=ALL_PERMISSION_CODES,
    ),
    RoleSeed(
        code="platform_operator",
        name="Platform Operator",
        scope="platform",
        requires_mfa=True,
        permissions=(
            "tenants:read",
            "sites:read",
            "sites:create",
            "sites:update",
            "departments:read",
            "departments:create",
            "departments:update",
            "users:read",
            "roles:read",
            "audit:read",
            "devices:read",
            "devices:enroll",
            "devices:update",
            "devices:revoke",
            "monitoring:read",
            "alerts:read",
            "alerts:manage",
            "remote:connect",
            "remote:manage",
            "remote:policy_write",
            "automation:read",
            "automation:write",
            "automation:approve",
            "network:read",
            "network:write",
            "tickets:read",
            "tickets:write",
            "tickets:manage",
        ),
    ),
    RoleSeed(
        code="tenant_admin",
        name="Tenant Administrator",
        scope="tenant",
        requires_mfa=True,
        permissions=(
            "tenants:read",
            "sites:read",
            "sites:create",
            "sites:update",
            "sites:delete",
            "departments:read",
            "departments:create",
            "departments:update",
            "departments:delete",
            "users:read",
            "users:create",
            "users:update",
            "roles:read",
            "audit:read",
            "devices:read",
            "devices:enroll",
            "devices:update",
            "devices:revoke",
            "monitoring:read",
            "alerts:read",
            "alerts:manage",
            "remote:connect",
            "remote:manage",
            "remote:policy_write",
            "automation:read",
            "automation:write",
            "automation:approve",
            "network:read",
            "network:write",
            "tickets:read",
            "tickets:write",
            "tickets:manage",
        ),
    ),
    RoleSeed(
        code="technician",
        name="Technician",
        scope="tenant",
        requires_mfa=False,
        permissions=(
            "tenants:read",
            "sites:read",
            "departments:read",
            "users:read",
            "roles:read",
            "devices:read",
            "devices:enroll",
            "monitoring:read",
            "alerts:read",
            "alerts:manage",
            "remote:connect",
            "remote:manage",
            "automation:read",
            "automation:write",
            "network:read",
            "tickets:read",
            "tickets:write",
        ),
    ),
    RoleSeed(
        code="read_only",
        name="Read Only User",
        scope="tenant",
        requires_mfa=False,
        permissions=(
            "tenants:read",
            "sites:read",
            "departments:read",
            "roles:read",
            "devices:read",
            "monitoring:read",
            "alerts:read",
            "automation:read",
            "network:read",
            "tickets:read",
        ),
    ),
)
