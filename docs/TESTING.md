# Estrategia de Pruebas y Calidad (QA) — SOFIA DATA

- **Estado:** Plan de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Complemento:** [pilot-100-validation-plan.md](./testing/pilot-100-validation-plan.md)

---

## 1. Pirámide de Pruebas en 5 Niveles

| Nivel | Qué se verifica | Herramientas | Ejecución |
| :--- | :--- | :--- | :--- |
| **1. Unitarias** | Servicios de dominio, validadores Pydantic/Zod, cálculos RBAC, lógica modular del agente Go. | `pytest`, Vitest/Jest (FE), `go test -race` | En cada commit y PR (CI obligatorio). |
| **2. Integración** | API FastAPI + PostgreSQL 16 real (migraciones Alembic + **políticas RLS**), Redis, Celery workers, Agente Go + API, adaptadores RMM. | `pytest` + servicios Docker efímeros | En cada PR y antes de merge a `main`. |
| **3. End-to-End (E2E)** | Flujos críticos reales de la consola Next.js contra API + DB reales (login, MFA, cambio de tenant, CRUD sitios/usuarios, auditoría). | **Playwright** | En PRs de frontend/flujos críticos y nightly/release. |
| **4. Seguridad** | Pruebas negativas cross-tenant (IDOR), escalada de privilegios RBAC, fail-closed RLS, rotación/reutilización de refresh tokens, revocación de agentes, SAST, secretos y CVEs. | `pytest` (`tests/security/`), Bandit, Semgrep, Gitleaks, `pip-audit`, Trivy | Obligatorio en CI; bloquea merge ante fallos críticos. |
| **5. Rendimiento** | Latencia P95/P99 de API, planes `EXPLAIN ANALYZE`, concurrencia de heartbeats, uso de CPU/RAM del agente Go y throughput de workers Celery. | Benchmarks reproducibles + `EXPLAIN ANALYZE` + profiling | Al cerrar hitos clave y previo al piloto de ~100 dispositivos. |

---

## 2. Reglas Obligatorias de Calidad

1. **Cero falsos verdes:** Un pipeline o prueba fallida bloquea la integración; prohibido omitir (`skip`) pruebas rotas para pasar CI.
2. **Veracidad técnica:** Ninguna funcionalidad se declara operativa sin evidencia real de ejecución de pruebas.
3. **Aislamiento de Mocks:** Los mocks están permitidos únicamente en pruebas unitarias; **nunca** en código de producción ni para falsear integraciones externas.
4. **Regresión obligatoria:** Toda corrección de bug o refactorización debe incluir un test de regresión que falle antes del fix y pase después.

---

## 3. Cobertura y Suite Mínima Requerida para Etapa 1

- **Autenticación y MFA:** Login correcto/fallido, bloqueo por fuerza bruta, setup/verificación TOTP, rotación de refresh token, detección de replay de refresh token (revocación de familia), `logout` y `logout-all`.
- **Multi-Tenancy y RLS:**
  - Acceso fail-closed sin `app.current_tenant_id`.
  - Aislamiento completo entre Tenant A y Tenant B (lectura, escritura, actualización, borrado y manipulación de `X-Tenant-ID`).
  - Rechazo de referencias cross-tenant por FK compuesta (`department.site_id` de otro tenant).
- **RBAC:** Matriz verificada para los 5 roles (`platform_superadmin`, `platform_operator`, `tenant_admin`, `technician`, `read_only`) incluyendo prevención de escalada de privilegios.
- **Auditoría:** Generación verificada de eventos en mutaciones y accesos denegados; rechazo SQL de `UPDATE`/`DELETE` sobre `audit_logs` con rol `rmm_app`.
- **E2E (Playwright):** Login en consola → creación de empresa (Superadmin) → alta de sucursal/departamento/usuario → login con usuario del tenant verificando aislamiento visual y de datos → consulta de auditoría.

## 4. Resultados de Ejecución Verificados (2026-12-03 — Etapa 1)

| Suite / Herramienta | Comando | Resultado Real | Estado |
| :--- | :--- | :--- | :---: |
| **Backend Unit & API Security** | `pytest tests/unit -v` | `5 passed` (login, MFA TOTP, refresh rotation & replay family revocation, logout revocation, aislamiento multi-tenant, rechazo `X-Tenant-ID` forjado, RBAC y anti-escalada, auditoría) | `PASS` |
| **Backend Lint (Ruff)** | `ruff check --config apps/api/pyproject.toml apps/api/src tests` | `0 errors` | `PASS` |
| **Backend Types (Mypy)** | `mypy --config-file apps/api/pyproject.toml apps/api/src/rmm_core` | `Success: no issues found in 48 source files` | `PASS` |
| **Backend SAST (Bandit)** | `bandit -r apps/api/src/rmm_core -ll` | `0 Low / 0 Medium / 0 High` (3.068 LOC) | `PASS` |
| **Frontend Types (`tsc`)** | `npm run typecheck` (`apps/web`) | `0 errors` | `PASS` |
| **Frontend Build (`next build`)** | `npm run build` (`apps/web`) | Compilación standalone exitosa (`/`, `/login`) | `PASS` |
| **Live PostgreSQL 16 RLS & Audit** | `pytest tests/security/test_postgres_rls_live.py tests/unit -v` (en Docker Compose contra PG 16 real) | `6 passed` (fail-closed `rmm_app NOBYPASSRLS`, aislamiento cross-tenant, FK compuesta, `audit_logs` append-only + 5 unitarias) | `PASS` |
| **Playwright E2E Console** | `tests/e2e/stage1-console.spec.ts` contra `http://localhost:8080` | `1 passed` (login Superadmin, creación de tenant, verificación en tabla/selector y rastro `tenant.created` en Auditoría) | `PASS` |
| **Stage 2 Backend + Live PG16 RLS (`devices`)** | `pytest tests/security/test_postgres_rls_live.py tests/unit -v` | `8 passed` (RLS live en `devices`, enrolamiento Ed25519, agotamiento de token, heartbeat firmado, rechazo replay/firma inválida, revocación y aislamiento cross-tenant) | `PASS` |
| **Stage 2 Go Endpoint Agent (`-race` + Windows build)** | `go test -race -v ./...` + `GOOS=windows GOARCH=amd64 go build` | `PASS` en `identity`, `client`, `supervisor`; binario `endpoint-agent.exe` (5.9 MB) compilado sin errores | `PASS` |
| **Stage 2 Live Go Agent E2E** | Binario Go contra `http://nginx:8080` (Docker Compose) | `PASS` (enrolamiento real → heartbeat Ed25519 → `status=online` en API → revocación → rechazo `401 DEVICE_REVOKED`) | `PASS` |
| **Stage 3 Backend + Live PG16 RLS (`monitoring`/`alerts`)** | `pytest tests/security/test_postgres_rls_live.py tests/unit -v` | `10 passed` (RLS live en `alerts`/`monitoring`, inventario HW/SW/servicios/procesos/eventos, adaptador `ZabbixAgent2Adapter`, umbrales críticos, auto-resolución, reconocimiento y aislamiento cross-tenant) | `PASS` |
| **Stage 3 Go Agent Telemetry (`-race` + Windows build)** | `go test -race -v ./...` + `GOOS=windows GOARCH=amd64 go build` | `PASS` en `client`, `identity`, `supervisor`, `telemetry`; binario `endpoint-agent.exe` (`5.9 MB`) + envío en vivo de inventario/métricas verificado | `PASS` |
| **Stage 4 Remote Access + Live PG16 RLS (`remote_access`)** | `pytest tests/security/test_postgres_rls_live.py tests/unit -v` | `12 passed` (4 suites RLS live en PostgreSQL 16 + políticas de consentimiento/desatendido, URL firmada MeshCentral, bloqueo de equipos revocados, revocación de sesión y aislamiento cross-tenant) | `PASS` |
| **Stage 5 Automation Engine + Live PG16 RLS (`automation`)** | `pytest tests/security/test_postgres_rls_live.py tests/unit -v` | `14 passed` (5 suites RLS live en PostgreSQL 16 + Script Library SHA-256, validación de parámetros, bloqueo pre-aprobación, aprobación, poll/result Ed25519, cancelación y aislamiento cross-tenant) | `PASS` |
| **Stage 5 Go Agent Executor (`-race` + Windows build)** | `go test -race -v ./...` + `GOOS=windows GOARCH=amd64 go build` | `PASS` en 5/5 paquetes (`client`, `executor`, `identity`, `supervisor`, `telemetry`); rechazo de scripts alterados SHA-256 + ejecución verificada + `endpoint-agent.exe` (`6.0 MB`) | `PASS` |
| **Stage 6 Software & Patches (2026-12-05)** | `pytest tests` + RLS live + `go test ./...` + consola `lint`/`tsc`/`next build` | `30 passed`, RLS `8 passed`; cumplimiento probado con técnico restringido por sucursal | `PASS` |
| **Stage 6 Playwright E2E** | `tests/e2e/stage6-software-patches.spec.ts` (agente Windows simulado firmado) | Compila con `tsc --strict`; **no ejecutado** (ver `S6-007`) | `PENDING` |
