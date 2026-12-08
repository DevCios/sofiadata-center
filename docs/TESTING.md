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
| **Stage 7 S7.1 Red (2026-12-05)** | `pytest tests` + RLS live + `go test ./...` (incluida carga de 200 objetivos) + SNMP real contra net-snmp | `32 passed`, RLS `9 passed`; v2c y v3 authPriv contra net-snmp 5.9.4 | `PASS` |
| **Stage 7 Playwright E2E (2026-12-05)** | `npx playwright test` con `E2E_AGENT_BIN` y `E2E_SNMP_TARGET` | `3 passed`; la spec de red usa el agente real (Linux) como sonda | `PASS` |
| **Stage 7 S7.2 Service Desk (2026-12-05)** | `pytest tests` + RLS live (PostgreSQL 16, migraciones arriba/abajo/arriba) | `48 passed`, RLS `10 passed`; SLA con fines de semana, feriados, horario de verano y 24x7 | `PASS` |
| **Stage 7 S7.2 Playwright E2E (2026-12-05)** | `npx playwright test` con worker de Celery y Beat en el stack | `4 passed`; ticket desde alerta, ticket automático por Beat y ciclo de vida completo | `PASS` |
| **Stage 7 S7.3 Reportes (2026-12-06)** | `pytest tests` + RLS live (PostgreSQL 16, migraciones arriba/abajo/arriba) | `56 passed, 11 skipped`, RLS `11 passed`; generadores, alcance, límites, programación una vez por periodo y purga | `PASS` |
| **Stage 7 S7.3 Playwright E2E (2026-12-06)** | `npx playwright test` con worker de Celery y Beat en el stack | `5 passed`; reportes CSV y HTML generados, descargados y comprobados, y programación semanal | `PASS` |
| **Stage 7 S7.4 Activos (2026-12-06)** | `pytest tests` + RLS live (PostgreSQL 16, migraciones arriba/abajo/arriba) | `60 passed, 11 skipped`, RLS `12 passed`; ciclo de vida, enlaces, avisos de garantía con reloj adelantado, alcance y aislamiento | `PASS` |
| **Stage 7 S7.4 Playwright E2E (2026-12-06)** | `npx playwright test` con worker de Celery y Beat en el stack | `6 passed`; activos con y sin agente, reparación, edición, retiro y filtro de garantía | `PASS` |
| **Stage 7 S7.5 Ansible (2026-12-06)** | `pytest tests` + RLS live (PostgreSQL 16, migraciones arriba/abajo/arriba) + `go test ./...` + `GOOS=windows go build` + consola `lint`/`tsc`/`next build` | `62 passed, 13 skipped`, RLS `13 passed`; reglas del playbook, solo Linux, aprobación de otra persona, payload firmado, agente antiguo fallando cerrado y resultado falsificado rechazado | `PASS` |
| **Stage 7 S7.5 agente con ansible-core real (2026-12-06)** | `RMM_ANSIBLE_INTEGRATION=1 go test -run Real ./internal/executor/` en `golang:1.24` con `apt-get install ansible-core` | ansible-core 2.19.11: simulación sin escritura, ejecución real, variables con metacaracteres intactas, fallo en bucle y fallo ignorado | `PASS` |
| **Stage 7 S7.5 Playwright E2E (2026-12-06)** | `npx playwright test` con `E2E_AGENT_BIN` y ansible-core 2.16.3 (`--no-install-recommends`) en el contenedor de Playwright | `stage7-ansible.spec.ts` pasa con el agente y Ansible reales. La suite completa: `5 passed, 2 failed` en la mejor pasada; los fallos (Red y Tickets) son `503` del límite de nginx (`S7-031`) | `PARCIAL` |
| **Límite por usuario, ADR-0013 (2026-12-07)** | `pytest tests` + `nginx -t` + `npx playwright test` (7 suites, stack limpio) | `64 passed, 13 skipped`; cupos por usuario, `429` con `Retry-After`, token falso sin cupo, MFA solo cuenta fallos; E2E `7 passed` sin `429` ni `503` | `PASS` |
| **Stage 6 Playwright E2E (2026-12-05)** | `npx playwright test` en `tests/e2e` contra el stack desechable `sofia-e2e` (agente Windows simulado firmado) | `2 passed` (Etapa 1: login con enrolamiento MFA, empresa y auditoría; Etapa 6: cumplimiento, catálogo WinGet, ventana, despliegue de parches y bloqueo de autoaprobación) | `PASS` |

## 5. Cómo ejecutar el E2E de la consola (Playwright)

Las specs están en `tests/e2e/`, con su propio `package.json`, `playwright.config.ts` y los helpers compartidos en `helpers.ts`. Se ejecutan contra un stack **desechable**. Ese stack:

- usa el proyecto Compose `sofia-e2e`, con volúmenes propios, así que no toca el stack de desarrollo;
- publica nginx sin puerto en el host;
- crea un superadmin de prueba, `e2e-admin@example.com`, con la contraseña de `E2E_ADMIN_PASSWORD`.

Pasos:

1. Levantar el stack con la contraseña del superadmin de prueba:

   ```bash
   export E2E_ADMIN_PASSWORD="<contraseña de prueba de 12+ caracteres>"
   COMPOSE="docker compose -p sofia-e2e -f docker-compose.yml -f docker-compose.e2e.yml"
   $COMPOSE up -d --build --wait nginx automation-worker scheduler  # worker y Beat: tareas programadas (S7.2)
   $COMPOSE exec -T api alembic upgrade head
   $COMPOSE exec -T api python -m rmm_core.cli.seed
   ```

2. Ejecutar Playwright dentro de la red de nginx, para que `http://localhost:8080` (la URL compilada en la consola) apunte al stack E2E:

   ```bash
   docker run --rm --ipc=host --network "container:$($COMPOSE ps -q nginx)" \
     -v "$PWD/tests/e2e:/e2e" -w /e2e \
     -e E2E_ADMIN_EMAIL=e2e-admin@example.com -e E2E_ADMIN_PASSWORD \
     mcr.microsoft.com/playwright:v1.49.1-noble \
     sh -c "npm ci && npx playwright test"
   ```

   La spec de Etapa 7 (`stage7-network.spec.ts`) usa el agente real como sonda. Se omite si faltan sus variables. Para ejecutarla:

   ```bash
   # Binario Linux del agente
   docker run --rm -v "$PWD/agent:/src" -w /src -e CGO_ENABLED=0 golang:1.24-alpine \
     go build -trimpath -o /src/endpoint-agent-linux ./cmd/endpoint-agent
   mkdir -p tests/e2e/.bin && mv agent/endpoint-agent-linux tests/e2e/.bin/endpoint-agent
   # Simulador SNMP (net-snmp) en la red de nginx
   docker run -d --name snmpd-e2e --network sofia-e2e_edge_net \
     -v "$PWD/tests/fixtures/snmpd/snmpd.sh:/snmpd.sh:ro" alpine:3.20 sh /snmpd.sh
   export E2E_SNMP_TARGET=$(docker inspect -f '{{(index .NetworkSettings.Networks "sofia-e2e_edge_net").IPAddress}}' snmpd-e2e)
   ```

   y añadir `-e E2E_AGENT_BIN=/e2e/.bin/endpoint-agent -e E2E_SNMP_TARGET` al `docker run` de Playwright. Al terminar, `docker rm -f snmpd-e2e`.

   La prueba de integración SNMP del agente usa el mismo simulador: `NETPROBE_SNMP_TARGET=<ip> NETPROBE_SNMP_COMMUNITY=e2e-community NETPROBE_SNMP_V3_USER=e2euser NETPROBE_SNMP_V3_AUTH=authpass123 NETPROBE_SNMP_V3_PRIV=privpass123 go test ./internal/netprobe -run TestRealSNMPAgent` (credenciales de laboratorio de `tests/fixtures/snmpd/snmpd.sh`).

3. Destruir el stack (en la misma shell: Compose exige `E2E_ADMIN_PASSWORD` también para `down`):

   ```bash
   $COMPOSE down -v
   ```

El primer login enrola el MFA del superadmin de prueba, así que cada ejecución necesita un stack recién creado. El secreto y el último paso TOTP usado se guardan en un archivo temporal, porque la API acepta cada código una sola vez. En CI lo ejecuta `.github/workflows/ci-e2e.yml`, que genera secretos desechables en cada ejecución.
