# ADR-0003: Estrategia Multi-Tenant con PostgreSQL Row-Level Security (RLS)

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** Database Architect, Product Security Architect, Principal Software Architect

## Contexto
SOFIA DATA administrará simultáneamente múltiples empresas cliente (tenants) desde una consola central. Un fallo de aislamiento de datos entre empresas representa un incidente de seguridad crítico e inaceptable en un RMM empresarial.

## Problema
Seleccionar el modelo de persistencia multi-tenant en PostgreSQL que proporcione el máximo aislamiento de datos con coste operativo y complejidad adecuados para el piloto inicial de 100 dispositivos y su crecimiento posterior.

## Alternativas Evaluadas
1. **Base de datos separada por Tenant (Database-per-Tenant):**
   - *Pros:* Aislamiento físico fuerte.
   - *Contras:* Complejidad extrema en migraciones Alembic para decenas/cientos de clientes, agotamiento de connection pools, sobrecoste de backups y monitoreo desde Etapa 1.
2. **Esquema separado por Tenant (Schema-per-Tenant):**
   - *Pros:* Separación lógica por esquema.
   - *Contras:* Degradación del catálogo de PostgreSQL y migraciones lentas al escalar número de tenants; sigue siendo complejo con SQLAlchemy/Alembic.
3. **Esquema compartido con `tenant_id` obligatorio + FKs compuestas + PostgreSQL Row-Level Security (RLS) en modo Fail-Closed:**
   - *Pros:* Migraciones únicas y atómicas, connection pooling eficiente, consultas cross-tenant controladas para roles de plataforma, y **doble capa de defensa** (aplicación + motor PostgreSQL con `FORCE ROW LEVEL SECURITY` y rol `NOBYPASSRLS`).
   - *Contras:* Exige disciplina estricta para inicializar `SET LOCAL app.current_tenant_id` en toda transacción (API y Celery workers) y mantener políticas RLS en cada nueva tabla multi-tenant.

## Decisión
Adoptar **esquema compartido con `tenant_id` obligatorio**, reforzado por:
1. **PostgreSQL RLS** (`ENABLE` + `FORCE ROW LEVEL SECURITY`) en modo *fail-closed* sobre todas las tablas multi-tenant.
2. **Separación de roles DB:** `rmm_migrator` (dueño de tablas, solo migraciones) vs `rmm_app` (`NOBYPASSRLS`, usado por API y Celery).
3. **Llaves foráneas compuestas `(parent_id, tenant_id)`** para impedir relaciones cross-tenant a nivel de motor SQL.
4. **Validación obligatoria en backend:** Nunca confiar en el `tenant_id` enviado por el cliente/agente; resolver y verificar contra `user_memberships` o identidad criptográfica del agente antes de abrir la transacción.

## Justificación
Ofrece la mejor relación entre seguridad real (*Defense in Depth*), mantenibilidad y coste operativo para un SaaS RMM empresarial sobre PostgreSQL 16.

## Consecuencias
- **Positivas:** Incluso si un bug en un repositorio omitiera un filtro `WHERE tenant_id = ...`, PostgreSQL impide la fuga o mutación de filas ajenas.
- **Negativas / Trade-offs:** Toda nueva migración que cree una tabla multi-tenant debe incluir su política RLS y su prueba negativa correspondiente en `tests/security/`.

## Riesgos y Mitigación
- **Riesgo:** Fuga de configuración de sesión entre conexiones reutilizadas del pool (PgBouncer/SQLAlchemy).
- **Mitigación:** Usar exclusivamente `set_config(..., true)` (`SET LOCAL`, acotado a la transacción) y validar con pruebas de integración concurrentes en Etapa 1.
