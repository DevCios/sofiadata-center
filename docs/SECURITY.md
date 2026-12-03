# Modelo de Seguridad — SOFIA DATA

- **Estado:** Diseño Base de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Documentos detallados:** [threat-model-and-rls.md](./security/threat-model-and-rls.md), [ADR-0003](./adr/ADR-0003-multi-tenancy-and-postgresql-rls.md), [ADR-0004](./adr/ADR-0004-authentication-rbac-and-mfa.md), [ADR-0005](./adr/ADR-0005-endpoint-agent-supervisor-isolation.md)

---

## 1. Principios de Seguridad No Negociables

1. **Secure by Design & Fail-Closed:** Cualquier fallo de validación de identidad, tenant o autorización deniega el acceso por defecto.
2. **Backend-Enforced Authorization:** Nunca confiar en el navegador, en la visibilidad de la UI ni en el `tenant_id` enviado por un cliente o agente.
3. **Defense in Depth Multi-Tenant:** Doble barrera obligatoria: validación en capa de aplicación + **PostgreSQL Row-Level Security (RLS)** con rol sin `BYPASSRLS` + FKs compuestas `(id, tenant_id)`.
4. **Least Privilege:** Roles de usuario granulares, rol de base de datos acotado (`rmm_app` separado de `rmm_migrator`), contenedores con usuario no root y ejecución de scripts con privilegios mínimos y aprobaciones.
5. **Zero Inbound Exposure en Endpoints:** Comunicación estrictamente saliente sobre TLS 1.2/1.3 sin exponer RDP, WinRM ni SSH a Internet.
6. **Ética Operativa en Endpoints:** Respeto absoluto al control legítimo del administrador local; prohibida la persistencia oculta o evasión de desinstalación legítima.

---

## 2. Jerarquía Multi-Tenant y Matriz RBAC Base

```text
Platform → Tenant → Site → Department → Device
```

| Rol (`roles.code`) | Alcance | MFA | Capacidades Principales |
| :--- | :--- | :---: | :--- |
| `platform_superadmin` | Plataforma global | **Obligatorio** | CRUD tenants, gestión global de usuarios/roles, configuración global, lectura de auditoría global. |
| `platform_operator` | Tenants asignados | **Obligatorio** | Operación y soporte en tenants explícitamente asignados; sin capacidad de alterar configuración global crítica ni escalar a superadmin. |
| `tenant_admin` | Su Tenant | **Obligatorio** | Gestión de sitios, departamentos, usuarios del tenant (solo roles ≤ `tenant_admin`), políticas, aprobaciones y auditoría del tenant. |
| `technician` | Su Tenant (o sitios asignados) | Recomendado / configurable | Operación de dispositivos, monitoreo, alertas, soporte remoto y ejecución de tareas autorizadas (operaciones críticas requieren aprobación). |
| `read_only` | Su Tenant (o sitios asignados) | Recomendado / configurable | Solo lectura sobre dashboards, inventario, alertas y reportes. Sin permisos de mutación ni ejecución. |

---

## 3. Autenticación, Sesiones y Protección de Secretos

- **Contraseñas:** Hash **Argon2id** con parámetros modernos (memoria ≥ 64 MiB, iteraciones ≥ 3, paralelismo ≥ 1). Política mínima de longitud ≥ 12 caracteres y bloqueo temporal progresivo ante fuerza bruta.
- **Access Token (JWT):** Corta duración (`15 minutos`), firmado con **EdDSA / RS256** (o HS256 rotatorio solo en desarrollo; asimétrico recomendado en producción), claims mínimos (`sub`, `sid`, `jti`, `iat`, `exp`). **No** cachear permisos permanentes sin mecanismo de revocación de sesión.
- **Refresh Token:** Token opaco criptográficamente aleatorio almacenado como hash SHA-256 en `user_sessions`, transmitido en cookie `HttpOnly`, `Secure`, `SameSite=Lax/Strict`. **Rotación obligatoria en cada uso** con detección de reutilización por `token_family_id` (si un refresh token ya rotado vuelve a presentarse, se revoca toda la familia y se audita incidente).
- **MFA (TOTP RFC 6238):** Obligatorio para `platform_superadmin`, `platform_operator` y `tenant_admin`; secretos TOTP almacenados cifrados con AES-256-GCM; códigos de recuperación de un solo uso almacenados como hash.
- **Gestión de Secretos:** Prohibido almacenar credenciales, llaves privadas o `.env` reales en Git. Escaneo obligatorio con **Gitleaks** en CI.

---

## 4. Seguridad del Agente Endpoint y Automatización (Etapas 2 y 5)

- **Identidad criptográfica única por dispositivo:** Par de claves **Ed25519** generado localmente en el endpoint durante el enrolamiento con token de un solo uso y TTL corto.
- **Protección contra Replay:** Cada petición del agente firma `method + path + timestamp + nonce + sha256(body)`; la API valida ventana temporal (`±60s`) y unicidad de `nonce` en Redis con TTL.
- **Revocación inmediata:** Un dispositivo en estado `revoked` es rechazado en el endpoint de heartbeat y jobs con `403 AGENT_REVOKED`, impidiendo la recepción o ejecución de cualquier trabajo.
- **Actualizaciones firmadas:** Los paquetes del agente Go y el instalador MSI deben llevar firma digital verificable (Code Signing) y verificación criptográfica antes de aplicarse.
- **Control de automatización:** Catálogo controlado (`Script Library`), allowlist de scripts/comandos, validación estricta de parámetros, aprobación previa (`Approval Engine`) para operaciones críticas o masivas, y registro completo en `audit_logs`.

---

## 5. Auditoría Inmutable y Rate Limiting

- **Auditoría:** La tabla `audit_logs` opera en modo *append-only* para el rol `rmm_app` (sin permisos SQL `UPDATE` ni `DELETE`). Registra todos los eventos de autenticación (éxito/fallo), cambios RBAC, operaciones sobre tenants/sitios/usuarios, enrolamientos, revocaciones, sesiones remotas y ejecución de jobs.
- **Rate Limiting:** Aplicado en doble capa: perimetral en **NGINX** (protección DoS/flood) y aplicativo en **FastAPI + Redis** por IP, usuario y endpoint (especialmente `/auth/login`, `/auth/mfa/verify`, `/auth/refresh` y `/agents/enroll`).
