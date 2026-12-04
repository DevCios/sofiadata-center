# Changelog — SOFIA DATA

Todos los cambios relevantes del proyecto se documentan en este archivo siguiendo [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

---

## [Unreleased]

### Fixed — Validación en vivo Docker Compose (Etapa 1) — 2026-12-03
- Añadido `.gitattributes` y convertidos saltos de línea de `infrastructure/postgres/01-init-roles.sh` a `LF` para compatibilidad con hosts Windows/Docker.
- Actualizadas dependencias Celery/Redis en `apps/api/pyproject.toml` (`celery[redis]`, `redis>=6.1.0,<8.0.0`, `packaging>=24.0,<26.0`) resolviendo arranque de `automation-worker` y `scheduler`.
- Registrados modelos `tenants`, `sites`, `departments` e `identity` en `apps/api/src/rmm_core/cli/seed.py` antes del `flush()` de auditoría.
- Corregido patrón post-commit `db.refresh()` bajo PostgreSQL RLS (`SET LOCAL`) en routers de `tenants`, `sites`, `departments` y `users` (`db.flush()` → `db.refresh()` → serialización antes de `db.commit()`).
- Añadido `@field_validator` en `AuditLogOut.ip_address` para serializar `IPv4Address`/`IPv6Address` de PostgreSQL `INET` (`psycopg3`).
- Ajustado locator estricto de tabla en `tests/e2e/stage1-console.spec.ts` (`getByRole("cell", { name: slug })`).

### Added — Etapa 1 (Core y Multi-Tenancy — Sprints 1.1 a 1.4) — 2026-12-03
- Inicializado repositorio Git en `main`, `.gitignore`, `.env.example`, `README.md` y configuración visual brand-agnostic `config/branding/default.brand.json`.
- Creada infraestructura reproducible con versiones fijadas: `docker-compose.yml`, `docker-compose.prod.yml`, PostgreSQL 16 (`01-init-roles.sh` con rol `rmm_app NOBYPASSRLS`), Redis 7.4 y NGINX 1.27 reverse proxy con rate limiting y cabeceras de seguridad.
- Implementado Core API (`apps/api/src/rmm_core/`) con FastAPI, SQLAlchemy 2.x, Alembic (`0001_stage1_core_rls` con FKs compuestas, políticas RLS fail-closed y `audit_logs` append-only), Celery/Beat y CLI `rmm_core.cli.seed`.
- Implementados dominios `identity` (Argon2id, JWT, rotación/detección de replay de refresh tokens, TOTP MFA), `tenants`, `sites`, `departments`, `users` (anti-escalada RBAC), `roles` y `audit`.
- Implementada Consola Web brand-agnostic (`apps/web/`) con Next.js 15, React 19, TypeScript estricto, Tailwind CSS, TanStack Query, React Hook Form y Zod.
- Creadas suites `tests/unit/`, `tests/security/test_postgres_rls_live.py`, `tests/e2e/stage1-console.spec.ts` y workflows CI `.github/workflows/`.

### Added — Etapa 0 (Arquitectura y preparación) — 2026-12-03
- Creado Skill maestro de ingeniería `.agents/skills/sofia-data-engineering/` (`SKILL.md` y 3 guías de referencia).
- Completada inspección inicial del repositorio y auditoría de toolchains locales.
- Creada arquitectura definitiva del sistema (`docs/architecture/system-architecture.md`) y estructura del monorepo (`docs/architecture/monorepo-structure.md`).
- Diseñado modelo de datos relacional brand-agnostic con PostgreSQL 16 + RLS (`docs/architecture/data-model.md`).
- Definidos contratos API REST v1 iniciales (`docs/api/api-contracts-v1.md`).
- Diseñado modelo de seguridad multi-tenant, RBAC, MFA y análisis STRIDE (`docs/SECURITY.md`, `docs/security/threat-model-and-rls.md`).
- Completada auditoría de dependencias y licencias comerciales (`docs/architecture/dependencies-and-licenses.md`).
- Creados 6 ADRs fundacionales (`ADR-0001` a `ADR-0006` en `docs/adr/`).
- Documentados estrategia QA de 5 niveles, plan de validación del piloto de ~100 dispositivos, CI/CD GitHub Actions, infraestructura/DR/SRE y criterios de aceptación de Etapa 1.
- Inicializados documentos de control (`docs/README.md`, `docs/PROJECT_STATUS.md`, `docs/ROADMAP.md`, `docs/KNOWN_ISSUES.md`, `docs/TESTING.md`, `docs/DEPLOYMENT.md`).
