# Contratos API REST v1 — SOFIA DATA

- **Estado:** Propuesta de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Prefijo base:** `/api/v1`
- **Documentación OpenAPI:** Generada automáticamente por FastAPI en `/api/v1/openapi.json` (deshabilitable en producción pública si la política de despliegue lo requiere).

---

## 1. Convenciones Globales

### 1.1 Encabezados Estándar

| Header | Dirección | Descripción |
| :--- | :---: | :--- |
| `Authorization` | Request | `Bearer <access_token_jwt>` para usuarios de consola/API. |
| `X-Tenant-ID` | Request | UUID de tenant activo (obligatorio para roles de plataforma que operan sobre un tenant concreto; para usuarios single-tenant se valida estrictamente contra sus `user_memberships`). |
| `X-Correlation-ID` | Request / Response | UUID de trazabilidad propagado de NGINX → FastAPI → Logs → Celery. Si no viene en el request, la API genera uno. |
| `Idempotency-Key` | Request | Obligatorio en mutaciones críticas reintentables (creación de jobs, enrolamientos, revocaciones críticas). |
| `X-RateLimit-Limit` / `Remaining` / `Reset` | Response | Metadatos de rate limiting respaldados por Redis. |

### 1.2 Formato de Respuesta y Paginación

Todas las colecciones usan paginación explícita y acotada (`page_size` por defecto `25`, máximo `100`):

```json
{
  "items": [],
  "meta": {
    "page": 1,
    "page_size": 25,
    "total_items": 120,
    "total_pages": 5,
    "correlation_id": "0193f1a2-7b3c-7d1e-8f2a-1234567890ab"
  }
}
```

### 1.3 Formato Estándar de Errores (Consistente en toda la API)

```json
{
  "error": {
    "code": "TENANT_ACCESS_DENIED",
    "message": "No tiene permisos para acceder al recurso solicitado en este tenant.",
    "details": [],
    "correlation_id": "0193f1a2-7b3c-7d1e-8f2a-1234567890ab"
  }
}
```

Códigos HTTP estandarizados: `200`, `201`, `204`, `400` (validación negocio), `401` (no autenticado / token inválido), `403` (RBAC o tenant denegado), `404` (no encontrado o aislado por tenant para evitar enumeración), `409` (conflicto/unicidad/idempotencia), `422` (validación Pydantic), `429` (rate limit, con `Retry-After`; por usuario en la API y por IP en NGINX, ADR-0013), `500` (error interno sin filtrar stacktrace).

---

## 2. Contratos de Etapa 1 — Core y Multi-Tenancy

### 2.1 Salud y Configuración Pública (Branding)

| Método | Ruta | Auth | Propósito |
| :--- | :--- | :---: | :--- |
| `GET` | `/api/v1/health/live` | Pública | Liveness probe (proceso vivo). |
| `GET` | `/api/v1/health/ready` | Pública (interna) | Readiness probe (verifica conexión a PostgreSQL y Redis). |
| `GET` | `/api/v1/branding` | Pública | Devuelve configuración visual brand-agnostic (nombre comercial, logo URL, paleta, tema). |

### 2.2 Autenticación, Sesiones y MFA (`Identity`)

| Método | Ruta | Auth / Permiso | Propósito |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/auth/login` | Pública (Rate limited) | Valida email + password (Argon2id). Si MFA requerido/activo devuelve `mfa_challenge_token`; si no, emite access JWT + refresh cookie/token. |
| `POST` | `/api/v1/auth/mfa/verify` | `mfa_challenge_token` | Verifica código TOTP y completa emisión de sesión. |
| `POST` | `/api/v1/auth/mfa/setup` | Autenticado | Genera secreto TOTP y URI `otpauth://` (brand-agnostic). |
| `POST` | `/api/v1/auth/mfa/confirm` | Autenticado | Confirma primer código TOTP y activa MFA + genera códigos de recuperación. |
| `POST` | `/api/v1/auth/refresh` | Refresh Token | Rota refresh token (detección de reutilización revoca toda la `token_family_id`). |
| `POST` | `/api/v1/auth/logout` | Autenticado | Revoca la sesión actual en `user_sessions`. |
| `POST` | `/api/v1/auth/logout-all` | Autenticado | Revoca todas las sesiones activas del usuario. |
| `GET` | `/api/v1/auth/me` | Autenticado | Perfil del usuario, membresías de tenant activas, roles y permisos efectivos. |

### 2.3 Tenants / Empresas (`Tenants` & `Organizations`)

| Método | Ruta | Permiso Requerido | Propósito |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/tenants` | `tenants:read` | Lista tenants (plataforma ve todos o asignados; usuario tenant ve solo el suyo). |
| `POST` | `/api/v1/tenants` | `tenants:create` (Platform Superadmin) | Crea nueva empresa cliente + registra auditoría. |
| `GET` | `/api/v1/tenants/{tenant_id}` | `tenants:read` | Obtiene detalle de un tenant autorizado. |
| `PATCH` | `/api/v1/tenants/{tenant_id}` | `tenants:update` | Actualiza datos, estado (`active`/`suspended`) o `settings`. |

### 2.4 Sucursales y Departamentos (`Sites` & `Departments`)

Todas las rutas requieren contexto de tenant válido (resuelto y verificado en backend):

| Método | Ruta | Permiso Requerido | Propósito |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/sites` | `sites:read` | Lista sucursales del tenant activo (paginado, filtro por `status` y búsqueda `q`). |
| `POST` | `/api/v1/sites` | `sites:create` | Crea sucursal dentro del tenant activo. |
| `GET` | `/api/v1/sites/{site_id}` | `sites:read` | Detalle de sucursal (404 si pertenece a otro tenant). |
| `PATCH` | `/api/v1/sites/{site_id}` | `sites:update` | Actualiza sucursal. |
| `DELETE` | `/api/v1/sites/{site_id}` | `sites:delete` | Baja lógica controlada (rechaza si tiene departamentos/dispositivos activos). |
| `GET` | `/api/v1/sites/{site_id}/departments` | `departments:read` | Lista departamentos de una sucursal del tenant activo. |
| `POST` | `/api/v1/sites/{site_id}/departments` | `departments:create` | Crea departamento dentro de la sucursal. |
| `PATCH` | `/api/v1/departments/{department_id}` | `departments:update` | Actualiza departamento. |
| `DELETE` | `/api/v1/departments/{department_id}` | `departments:delete` | Baja lógica controlada. |

### 2.5 Usuarios, Roles y Permisos (`Users`, `Roles`, `Permissions`)

| Método | Ruta | Permiso Requerido | Propósito |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/users` | `users:read` | Lista usuarios del tenant activo (o globales para Platform Superadmin). |
| `POST` | `/api/v1/users` | `users:create` | Crea usuario y asigna membresía + rol dentro de los límites de privilegio del creador (impide escalada de privilegios). |
| `GET` | `/api/v1/users/{user_id}` | `users:read` | Detalle del usuario y membresías visibles. |
| `PATCH` | `/api/v1/users/{user_id}` | `users:update` | Actualiza estado, rol o sitios permitidos. |
| `POST` | `/api/v1/users/{user_id}/revoke-sessions` | `users:update` | Revoca inmediatamente todas las sesiones del usuario. |
| `GET` | `/api/v1/roles` | `roles:read` | Lista roles disponibles y sus permisos asociados. |
| `GET` | `/api/v1/permissions` | `roles:read` | Catálogo de permisos del sistema. |

### 2.6 Auditoría (`Audit`)

| Método | Ruta | Permiso Requerido | Propósito |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/audit-logs` | `audit:read` | Consulta paginada de eventos de auditoría filtrables por fecha, `action`, `actor_id`, `resource_type`, `outcome`, `correlation_id`. Strictly scoped al tenant (o global para Platform Superadmin). |

---

## 3. Contratos Preliminares de Etapa 2 — Endpoint Agent (Referencia de Continuidad)

Definidos en Etapa 0 para alinear el diseño del agente Go y los modelos de datos (a implementar en **Etapa 2**):

| Método | Ruta | Autenticación | Propósito |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/enrollment-tokens` | Usuario (`agents:enroll_token`) | Emite token de enrolamiento de un solo uso con TTL corto para `(tenant_id, site_id, department_id)`. |
| `POST` | `/api/v1/agents/enroll` | Enrollment Token (Rate limited) | Registra endpoint, vincula clave pública Ed25519 del agente y devuelve `agent_id` + configuración inicial. |
| `POST` | `/api/v1/agents/heartbeat` | Firma Ed25519 (`X-Agent-ID`, `X-Timestamp`, `X-Nonce`, `X-Signature`) | Reporta estado del agente, subcomponentes supervisados y métricas básicas; recibe señal de jobs pendientes o `403 AGENT_REVOKED`. |
| `GET` | `/api/v1/devices` | Usuario (`devices:read`) | Lista dispositivos del tenant con filtros por sitio, departamento, estado online/offline y tags. |
| `POST` | `/api/v1/devices/{device_id}/revoke` | Usuario (`devices:revoke`) | Revoca inmediatamente la identidad criptográfica del agente y registra evento crítico en auditoría. |
