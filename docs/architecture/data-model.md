# Modelo de Datos Relacional — SOFIA DATA

- **Estado:** Propuesta de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Motor:** PostgreSQL 16 LTS + Alembic
- **Referencia:** [ADR-0002](../adr/ADR-0002-brand-agnostic-architecture.md), [ADR-0003](../adr/ADR-0003-multi-tenancy-and-postgresql-rls.md), [ADR-0004](../adr/ADR-0004-authentication-rbac-and-mfa.md)

---

## 1. Convenciones de Diseño de Base de Datos

1. **Brand-Agnostic:** Ninguna tabla, columna, esquema, índice, rol o función SQL contiene `sofia_data`. El esquema por defecto es `public` (o esquemas lógicos genéricos si se justificara en el futuro).
2. **Claves Primarias:** `UUID` (generación **UUIDv7** en aplicación para localidad de índices B-Tree y orden cronológico natural, almacenado como tipo nativo `uuid` en PostgreSQL).
3. **Timestamps:** Todas las columnas temporales usan `TIMESTAMPTZ` (siempre en UTC): `created_at`, `updated_at`, y `deleted_at` solo en entidades con baja lógica controlada.
4. **Multi-Tenancy Obligatorio:** Toda tabla con datos pertenecientes a una empresa incluye `tenant_id UUID NOT NULL REFERENCES tenants(id)` y cuenta con política **Row-Level Security (RLS)** habilitada (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`).
5. **Índices Compuestos:** En tablas multi-tenant, `tenant_id` lidera los índices compuestos principales `(tenant_id, ...)` para consultas eficientes y aislamiento predecible.
6. **Integridad Estricta:** Foreign keys explícitas, restricciones `CHECK` para enumeraciones y estados, y restricciones `UNIQUE` compuestas por tenant (p. ej. `(tenant_id, slug)` o `(tenant_id, code)`).

---

## 2. Diagrama Entidad-Relación (Etapa 1 + Base de Etapa 2)

```mermaid
erDiagram
    TENANTS ||--o{ SITES : "has"
    SITES ||--o{ DEPARTMENTS : "has"
    TENANTS ||--o{ DEPARTMENTS : "scopes"
    TENANTS ||--o{ USER_MEMBERSHIPS : "grants"
    USERS ||--o{ USER_MEMBERSHIPS : "belongs"
    ROLES ||--o{ USER_MEMBERSHIPS : "assigned_as"
    ROLES ||--o{ ROLE_PERMISSIONS : "includes"
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : "granted_by"
    USERS ||--o{ USER_SESSIONS : "opens"
    USERS ||--o{ USER_MFA_METHODS : "configures"
    TENANTS ||--o{ AUDIT_LOGS : "records"
    USERS ||--o{ AUDIT_LOGS : "performs"

    TENANTS ||--o{ DEVICES : "owns (Etapa 2)"
    SITES ||--o{ DEVICES : "locates (Etapa 2)"
    DEPARTMENTS ||--o{ DEVICES : "groups (Etapa 2)"
    DEVICES ||--o| AGENTS : "managed_by (Etapa 2)"
    TENANTS ||--o{ ENROLLMENT_TOKENS : "issues (Etapa 2)"
```

---

## 3. Tablas de Etapa 1 — Core, Identidad, Multi-Tenancy y Auditoría

### 3.1 Estructura Multiempresa (`Tenants`, `Organizations`, `Sites`, `Departments`)

- **`tenants`** *(alcance plataforma; RLS filtra a `id = current_tenant_id` para usuarios no-plataforma)*
  - `id` (`UUID`, PK)
  - `slug` (`VARCHAR(63)`, `UNIQUE NOT NULL`, formato lowercase-hyphen)
  - `name` (`VARCHAR(200)`, `NOT NULL`) — nombre comercial/operativo de la empresa cliente
  - `legal_name` (`VARCHAR(255)`, nullable) — razón social / organización legal
  - `tax_id` (`VARCHAR(64)`, nullable) — identificador fiscal opcional
  - `status` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('active','suspended','archived')`)
  - `settings` (`JSONB`, `NOT NULL DEFAULT '{}'`) — límites, zona horaria, preferencias operativas
  - `branding_overrides` (`JSONB`, `NOT NULL DEFAULT '{}'`) — personalización visual opcional por tenant
  - `created_at`, `updated_at`, `deleted_at` (`TIMESTAMPTZ`)

- **`sites`** *(RLS obligatorio por `tenant_id`)*
  - `id` (`UUID`, PK)
  - `tenant_id` (`UUID`, `NOT NULL`, FK → `tenants.id`)
  - `code` (`VARCHAR(50)`, `NOT NULL`) — `UNIQUE(tenant_id, code)`
  - `name` (`VARCHAR(150)`, `NOT NULL`)
  - `address` (`TEXT`, nullable)
  - `timezone` (`VARCHAR(64)`, `NOT NULL DEFAULT 'UTC'`)
  - `status` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('active','inactive')`)
  - `created_at`, `updated_at`, `deleted_at` (`TIMESTAMPTZ`)
  - Índices: `(tenant_id, status)`, `UNIQUE(tenant_id, code)`

- **`departments`** *(RLS obligatorio por `tenant_id`)*
  - `id` (`UUID`, PK)
  - `tenant_id` (`UUID`, `NOT NULL`, FK → `tenants.id`)
  - `site_id` (`UUID`, `NOT NULL`, FK → `sites.id`) — consistencia reforzada mediante FK compuesta `(site_id, tenant_id) → sites(id, tenant_id)`
  - `name` (`VARCHAR(150)`, `NOT NULL`)
  - `code` (`VARCHAR(50)`, `NOT NULL`)
  - `status` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('active','inactive')`)
  - `created_at`, `updated_at`, `deleted_at` (`TIMESTAMPTZ`)
  - Índices: `UNIQUE(tenant_id, site_id, code)`, `(tenant_id, site_id)`

> **Nota de integridad cross-tenant en PostgreSQL:** Usar llaves únicas compuestas `(id, tenant_id)` en tablas padre (`sites`, `departments`, `devices`) y foreign keys compuestas `(site_id, tenant_id)` en tablas hijas garantiza a nivel de motor de base de datos que un `Department` o `Device` de un Tenant **nunca** pueda apuntar a un `Site` de otro Tenant.

### 3.2 Identidad, RBAC y Sesiones (`Identity`, `Users`, `Roles`, `Permissions`)

- **`users`** *(identidad global de persona; acceso a tenants controlado por `user_memberships`)*
  - `id` (`UUID`, PK)
  - `email` (`CITEXT` o `VARCHAR(255)` normalizado lowercase, `UNIQUE NOT NULL`)
  - `full_name` (`VARCHAR(200)`, `NOT NULL`)
  - `password_hash` (`TEXT`, `NOT NULL`) — Argon2id
  - `is_active` (`BOOLEAN`, `NOT NULL DEFAULT TRUE`)
  - `is_mfa_enabled` (`BOOLEAN`, `NOT NULL DEFAULT FALSE`)
  - `mfa_required` (`BOOLEAN`, `NOT NULL DEFAULT FALSE`) — derivado/forzado para roles privilegiados
  - `failed_login_attempts` (`SMALLINT`, `NOT NULL DEFAULT 0`)
  - `locked_until` (`TIMESTAMPTZ`, nullable)
  - `last_login_at` (`TIMESTAMPTZ`, nullable)
  - `created_at`, `updated_at`, `deleted_at` (`TIMESTAMPTZ`)

- **`roles`**
  - `id` (`UUID`, PK)
  - `code` (`VARCHAR(64)`, `UNIQUE NOT NULL`) — `platform_superadmin`, `platform_operator`, `tenant_admin`, `technician`, `read_only`
  - `name` (`VARCHAR(120)`, `NOT NULL`)
  - `scope` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('platform','tenant')`)
  - `is_system` (`BOOLEAN`, `NOT NULL DEFAULT TRUE`)
  - `requires_mfa` (`BOOLEAN`, `NOT NULL DEFAULT FALSE`)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`)

- **`permissions`**
  - `id` (`UUID`, PK)
  - `code` (`VARCHAR(100)`, `UNIQUE NOT NULL`) — formato `<domain>:<action>` (p. ej. `tenants:create`, `sites:read`, `users:manage`, `audit:read`, `devices:revoke`)
  - `domain` (`VARCHAR(50)`, `NOT NULL`)
  - `description` (`TEXT`, `NOT NULL`)

- **`role_permissions`**
  - `role_id` (`UUID`, FK → `roles.id` ON DELETE CASCADE)
  - `permission_id` (`UUID`, FK → `permissions.id` ON DELETE CASCADE)
  - PK compuesta: `(role_id, permission_id)`

- **`user_memberships`** *(asigna un usuario a un rol de plataforma o a un tenant específico, opcionalmente acotado a sitios)*
  - `id` (`UUID`, PK)
  - `user_id` (`UUID`, `NOT NULL`, FK → `users.id`)
  - `tenant_id` (`UUID`, nullable, FK → `tenants.id`) — `NULL` solo para `platform_superadmin` / `platform_operator` global; `NOT NULL` para roles de tenant (forzado vía `CHECK` + trigger/service)
  - `role_id` (`UUID`, `NOT NULL`, FK → `roles.id`)
  - `allowed_site_ids` (`UUID[]`, nullable) — `NULL` = todos los sitios del tenant; array = restricción opcional por sitios
  - `status` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('active','suspended','revoked')`)
  - `created_at`, `updated_at` (`TIMESTAMPTZ`)
  - Índices: `UNIQUE(user_id, tenant_id, role_id)` (con índice único parcial para `tenant_id IS NULL`), `(tenant_id, status)`

- **`user_sessions`** *(control de refresh tokens, rotación y revocación inmediata)*
  - `id` (`UUID`, PK)
  - `user_id` (`UUID`, `NOT NULL`, FK → `users.id`)
  - `refresh_token_hash` (`VARCHAR(128)`, `UNIQUE NOT NULL`) — SHA-256 del token opaco
  - `token_family_id` (`UUID`, `NOT NULL`) — para detectar reutilización de refresh token (replay/robo) y revocar toda la familia
  - `ip_address` (`INET`, nullable)
  - `user_agent` (`TEXT`, nullable)
  - `expires_at` (`TIMESTAMPTZ`, `NOT NULL`)
  - `revoked_at` (`TIMESTAMPTZ`, nullable)
  - `revoke_reason` (`VARCHAR(100)`, nullable)
  - `created_at` (`TIMESTAMPTZ`, `NOT NULL`)
  - Índices: `(user_id, revoked_at)`, `(token_family_id)`

- **`user_mfa_methods`**
  - `id` (`UUID`, PK)
  - `user_id` (`UUID`, `NOT NULL`, FK → `users.id`)
  - `method_type` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('totp','recovery_codes')`)
  - `secret_encrypted` (`BYTEA`, `NOT NULL`) — cifrado en aplicación (AES-256-GCM / Fernet con clave en env/secret manager)
  - `is_verified` (`BOOLEAN`, `NOT NULL DEFAULT FALSE`)
  - `last_used_at` (`TIMESTAMPTZ`, nullable)
  - `created_at`, `revoked_at` (`TIMESTAMPTZ`)

### 3.3 Auditoría Inmutable (`Audit`)

- **`audit_logs`** *(append-only; rol de aplicación solo tiene `INSERT` y `SELECT`, sin `UPDATE` ni `DELETE`; RLS por `tenant_id`)*
  - `id` (`UUID`, PK)
  - `tenant_id` (`UUID`, nullable, FK → `tenants.id`) — `NULL` solo para eventos estrictamente de plataforma
  - `actor_type` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('user','agent','system')`)
  - `actor_id` (`UUID`, nullable)
  - `action` (`VARCHAR(100)`, `NOT NULL`) — p. ej. `tenant.created`, `user.login_failed`, `device.revoked`
  - `resource_type` (`VARCHAR(64)`, `NOT NULL`)
  - `resource_id` (`UUID`, nullable)
  - `outcome` (`VARCHAR(20)`, `NOT NULL`, `CHECK IN ('success','denied','failure')`)
  - `correlation_id` (`UUID`, `NOT NULL`)
  - `ip_address` (`INET`, nullable)
  - `metadata` (`JSONB`, `NOT NULL DEFAULT '{}'`) — nunca incluir contraseñas, tokens ni secretos
  - `created_at` (`TIMESTAMPTZ`, `NOT NULL DEFAULT NOW()`)
  - Índices: `(tenant_id, created_at DESC)`, `(actor_id, created_at DESC)`, `(resource_type, resource_id)`, `(correlation_id)`

---

## 4. Base Relacional Planificada para Etapas 2–6 (Diseño de Continuidad)

Estas tablas **no se implementan en Etapa 1**, pero se diseñan en Etapa 0 para asegurar compatibilidad sin reescrituras:

- **Etapa 2 (`Devices`, `Agents`):**
  - `enrollment_tokens`: `(id, tenant_id, site_id, department_id, token_hash, max_uses, used_count, expires_at, created_by, revoked_at)`
  - `devices`: `(id, tenant_id, site_id, department_id, hostname, fqdn, os_family, os_name, os_version, architecture, serial_number, hardware_fingerprint, status ['pending','online','offline','revoked'], last_seen_at, tags JSONB)`
  - `agents`: `(id, tenant_id, device_id UNIQUE, agent_version, public_key_ed25519, key_fingerprint, status ['active','revoked'], enrolled_at, revoked_at, revoked_by, last_heartbeat_at, last_ip)`
- **Etapa 3 (`Inventory`, `Monitoring`, `Alerts`):**
  - `device_inventory_snapshots`, `device_software_items`, `metric_series` / `metric_samples` (evaluar particionamiento mensual), `alert_rules`, `alerts`.
- **Etapa 4 (`Remote Access`):**
  - `remote_sessions`: `(id, tenant_id, device_id, initiated_by, provider ['meshcentral'], session_type ['desktop','terminal','files'], external_session_ref, consent_status, started_at, ended_at, audit_metadata)`.
- **Etapa 5–6 (`Automation`, `Jobs`, `Policies`):**
  - `scripts`, `script_versions`, `policies`, `job_batches`, `jobs`, `job_executions`, `job_approvals`, `patch_campaigns`.

---

## 5. Estrategia de PostgreSQL Row-Level Security (RLS)

1. La base de datos define dos roles separados:
   - `rmm_migrator`: propietario de tablas, usado exclusivamente por Alembic en despliegues.
   - `rmm_app`: usado por FastAPI y Celery; **sin** `SUPERUSER` y **sin** `BYPASSRLS`, con permisos mínimos (`SELECT/INSERT/UPDATE/DELETE` por tabla; solo `SELECT/INSERT` en `audit_logs`).
2. Al iniciar cada transacción en `rmm_app`, el middleware/dependencia de DB ejecuta:
   ```sql
   SELECT set_config('app.current_tenant_id', :tenant_id, true);
   SELECT set_config('app.is_platform_scope', :is_platform_scope, true);
   ```
   El tercer parámetro `true` (`LOCAL`) garantiza que el contexto expire automáticamente al cerrar la transacción, eliminando fugas entre conexiones del pool.
3. Ejemplo de política RLS en tablas multi-tenant (`sites`, `departments`, `devices`, etc.):
   ```sql
   ALTER TABLE sites ENABLE ROW LEVEL SECURITY;
   ALTER TABLE sites FORCE ROW LEVEL SECURITY;

   CREATE POLICY sites_tenant_isolation ON sites
     USING (
       current_setting('app.is_platform_scope', true) = 'true'
       OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
     )
     WITH CHECK (
       current_setting('app.is_platform_scope', true) = 'true'
       OR tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
     );
   ```
4. **Fail-Closed por defecto:** Si `app.current_tenant_id` no fue establecido y `app.is_platform_scope` no es `'true'`, la política evalúa a `FALSE` y PostgreSQL no devuelve ni permite escribir ninguna fila.
