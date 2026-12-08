# Modelo de Amenazas Inicial (STRIDE) y Especificación Técnica RLS

- **Estado:** Revisión de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Relacionado:** [SECURITY.md](../SECURITY.md), [data-model.md](../architecture/data-model.md), [ADR-0003](../adr/ADR-0003-multi-tenancy-and-postgresql-rls.md)

---

## 1. Modelo de Amenazas STRIDE (RMM Multi-Tenant)

| Categoría STRIDE | Amenaza Crítica en Plataforma RMM | Controles de Mitigación Obligatorios |
| :--- | :--- | :--- |
| **Spoofing** (Suplantación) | Suplantación de administrador MSP o clonación de agente de un cliente. | MFA obligatorio para roles privilegiados, Argon2id, tokens cortos + rotación de refresh tokens; identidad criptográfica Ed25519 única por agente y enrolamiento con token de un solo uso. |
| **Tampering** (Manipulación) | Alteración de payloads de jobs, scripts o actualizaciones del agente; modificación de registros de auditoría. | TLS 1.2/1.3 obligatorio, firma de peticiones del agente, firma de binarios/actualizaciones (Code Signing), tabla `audit_logs` sin `UPDATE/DELETE` para `rmm_app`. |
| **Repudiation** (Repudio) | Técnico niega haber iniciado sesión remota, borrado datos o ejecutado un script masivo. | Auditoría inmutable con `actor_id`, `tenant_id`, `correlation_id`, IP, timestamp UTC, aprobador y resultado. |
| **Information Disclosure** (Fuga de datos) | **Fuga cross-tenant (IDOR)** exponiendo dispositivos, usuarios o logs de Empresa A a Empresa B; fuga de secretos en logs/repo. | Validación de `tenant_id` en backend + **PostgreSQL RLS** (`FORCE ROW LEVEL SECURITY`) + FKs compuestas `(id, tenant_id)` + pruebas automáticas negativas cross-tenant + Gitleaks + sanitización de logs. |
| **Denial of Service** (Denegación) | Tormenta de heartbeats, fuerza bruta en login o jobs masivos mal configurados saturando API/DB. | Límite por usuario verificado (600/min) y por agente en la API con Redis, tope amplio por IP en NGINX contra inundaciones (ADR-0013), bloqueo progresivo de login, backoff exponencial + jitter en agente, límites de concurrencia y timeouts en Celery. |
| **Elevation of Privilege** (Escalada) | `tenant_admin` crea un `platform_superadmin`, o `technician` ejecuta scripts destructivos sin aprobación, o dispositivo revocado sigue ejecutando jobs. | Validación estricta de jerarquía de roles en servicio `Users/Roles`, `Approval Engine` (Etapa 5), allowlist de scripts y verificación obligatoria de estado `active` del agente antes de despachar/aceptar jobs. |

---

## 2. Especificación Técnica de Implementación de RLS en PostgreSQL

### 2.1 Roles de Base de Datos

En `infrastructure/postgres/init.sql` (a implementar en Etapa 1):
- `rmm_migrator`: dueño del esquema y tablas; ejecutado **solo** por `alembic upgrade head`.
- `rmm_app`: usado en tiempo de ejecución por FastAPI y Celery; **explícitamente** `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.

### 2.2 Ciclo de Vida del Contexto de Transacción

1. El middleware/dependencia de seguridad autentica el token y resuelve `SecurityContext(user_id, role_code, tenant_id, is_platform_scope, allowed_site_ids)`.
2. Si el usuario **no** tiene rol de plataforma (`platform_superadmin` / `platform_operator`), se verifica que el `tenant_id` solicitado exista en sus `user_memberships` activas; si envía un `X-Tenant-ID` ajeno, la API responde `403 TENANT_ACCESS_DENIED` y registra evento de auditoría.
3. Al abrir la transacción SQLAlchemy para el request o tarea Celery, se ejecuta `set_config(..., true)` (**transaction-local**):
   - Para requests de tenant: `app.is_platform_scope = 'false'`, `app.current_tenant_id = '<uuid>'`.
   - Para operaciones legítimas de plataforma (p. ej. listar todos los tenants como `platform_superadmin`): `app.is_platform_scope = 'true'`, `app.current_tenant_id = ''`.
   - Para operaciones anónimas (p. ej. `/auth/login`): uso de funciones/consultas restringidas sobre `users`/`user_sessions` sin habilitar `is_platform_scope` en tablas de negocio multi-tenant.

### 2.3 Criterios de Verificación de Seguridad (Tests Automatizados Obligatorios en Etapa 1)

- **Test RLS-01 (Fail-Closed):** Conectar como `rmm_app` sin setear `app.current_tenant_id` y consultar `sites` → debe retornar `0` filas; intentar `INSERT` → debe fallar por violación de política RLS.
- **Test RLS-02 (Aislamiento Cross-Tenant):** Crear Tenant A y Tenant B con sus sitios y departamentos; autenticado como `tenant_admin` de Tenant A, intentar `GET/PATCH/DELETE` sobre recursos de Tenant B (con o sin manipular `X-Tenant-ID`) → debe retornar `403` o `404` y nunca filtrar datos de Tenant B.
- **Test RLS-03 (Integridad FK Compuesta):** Intentar insertar en `departments` un registro con `tenant_id = A` y `site_id` perteneciente a `Tenant B` → rechazado por PostgreSQL.
- **Test AUD-01 (Inmutabilidad):** Intentar `UPDATE` o `DELETE` sobre `audit_logs` usando el rol `rmm_app` → rechazado por permisos SQL.
