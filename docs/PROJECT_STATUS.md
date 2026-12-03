# Estado del Proyecto — SOFIA DATA

- **Última actualización:** 2026-12-03
- **Etapa activa:** Etapa 1 — Core y Multi-Tenancy
- **Estado de Etapa 1:** `IN_PROGRESS` *(implementación completa de S1.1–S1.4 + pruebas unitarias/seguridad/lint/mypy/bandit/build verificadas localmente; pendiente únicamente validación en vivo contra PostgreSQL 16 + Redis 7.4 + Playwright E2E cuando Docker esté disponible)*
- **Skill maestro activo:** `sofia-data-engineering`

---

## 1. Tablero de Etapas Oficiales

| Etapa | Nombre | Estado | Sprint Actual | Observaciones |
| :---: | :--- | :---: | :---: | :--- |
| **0** | Arquitectura y preparación | `COMPLETED` | S0.1 (Cerrado) | Aprobada explícitamente por el usuario el 2026-12-03. ADRs `0001`–`0006` aceptados. |
| **1** | Core y Multi-Tenancy | `IN_PROGRESS` | S1.1–S1.4 (Implementados) | Código Core API (`rmm_core`), migración Alembic + RLS, Consola Next.js, Docker Compose, NGINX y CI listos y verificados localmente. Pendiente ejecución en vivo de `tests/security/test_postgres_rls_live.py` y `tests/e2e/stage1-console.spec.ts` al contar con Docker/PostgreSQL. |
| **2** | Endpoint Agent | `PENDING` | — | Bloqueada hasta cierre verificado y aprobación de Etapa 1. Requiere Go `1.24+`. |
| **3** | Inventario y Monitoreo | `PENDING` | — | Integración Zabbix Agent 2 (pendiente). |
| **4** | Remote Access | `PENDING` | — | Integración MeshCentral (pendiente). |
| **5** | Automation Engine | `PENDING` | — | PowerShell 7 controlado, Policy & Approval Engine. |
| **6** | Software y Patch Management | `PENDING` | — | WinGet + Windows Update. |
| **7** | Gestión avanzada | `PENDING` | — | Network Monitoring (SNMP), tickets/SLA, reporting, Ansible. |
| **8** | SOFIA DATA SECURITY | `PENDING` | — | Wazuh + Microsoft Defender (excluido del MVP RMM). |

---

## 2. Entregables Implementados y Verificados en Etapa 1

- [x] Repositorio Git inicializado en `main` + `.gitignore`, `.env.example`, `README.md`, `config/branding/default.brand.json`.
- [x] Infraestructura reproducible: `docker-compose.yml`, `docker-compose.prod.yml`, `infrastructure/postgres/01-init-roles.sh` (`rmm_app` sin `BYPASSRLS`), `infrastructure/redis/redis.conf`, `infrastructure/nginx/nginx.conf`.
- [x] Core API Modular Monolith (`apps/api/src/rmm_core/`):
  - `shared/`: UUIDv7, SQLAlchemy 2.x, RLS transaction-local (`SET LOCAL`), Argon2id, JWT + Refresh Token rotation con detección de reutilización por familia, TOTP MFA cifrado (Fernet), rate limiting/revocación Redis, logging JSON con `X-Correlation-ID`, paginación y manejo centralizado de errores.
  - Dominios: `identity`, `tenants`, `sites`, `departments`, `users`, `roles`, `audit`, más `cli/seed.py` y `celery_app.py`.
  - Migración Alembic `0001_stage1_core_rls` con FKs compuestas `(site_id, tenant_id)`, políticas RLS fail-closed y `REVOKE UPDATE, DELETE ON audit_logs FROM rmm_app`.
- [x] Consola Web brand-agnostic (`apps/web/`): Next.js 15 + React 19 + TypeScript estricto + Tailwind CSS + TanStack Query + React Hook Form + Zod; login + reto MFA, selector de tenant, dashboard y vistas de Empresas, Sucursales, Usuarios/RBAC y Auditoría.
- [x] Pipelines CI/CD GitHub Actions (`.github/workflows/ci-backend.yml`, `ci-frontend.yml`, `ci-security.yml`).
- [x] Verificación local ejecutada con éxito: `pytest tests/unit -v` (5/5), `ruff check` (0 errores), `mypy` (0 errores en 48 archivos), `bandit -ll` (0 hallazgos), `tsc --noEmit` (0 errores) y `next build` (exitoso).

---

## 3. Bloqueo Restante para Cerrar Etapa 1 (`COMPLETED`)

Conforme a la regla de veracidad técnica, la Etapa 1 **permanece `IN_PROGRESS`** hasta ejecutar en entorno real (Docker local o GitHub Actions / servidor Ubuntu):
1. `docker compose up -d --build` + `alembic upgrade head` + `python -m rmm_core.cli.seed`.
2. `pytest tests/security/test_postgres_rls_live.py -v` contra PostgreSQL 16 real (rol `rmm_app` con `NOBYPASSRLS`).
3. `npx playwright test tests/e2e/stage1-console.spec.ts` contra el stack completo en ejecución.
