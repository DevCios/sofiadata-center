# Estado del Proyecto — SOFIA DATA

- **Última actualización:** 2026-12-06
- **Etapa activa:** Etapa 7 — Gestión Avanzada (`IN_PROGRESS`; iniciada por el usuario el 2026-12-05)
- **Plan de etapa:** [stage-7-plan.md](./development/stage-7-plan.md) · [ADR-0009](./adr/ADR-0009-network-monitoring-agent-probe.md) **Aceptado**, [ADR-0010](./adr/ADR-0010-reports-storage-and-scheduled-scope.md) **Aceptado**, [ADR-0011](./adr/ADR-0011-asset-lifecycle-and-warranty-notices.md) **Aceptado**, [ADR-0012](./adr/ADR-0012-linux-automation-with-ansible.md) **Aceptado**
- **Sprint actual:** S7.5 (Ansible en Linux) implementado (ADR-0012 aprobado el 2026-12-06): pytest, RLS live 13/13, `go test` y E2E de Ansible con ansible-core real en verde; suite E2E completa 7/7 tras el límite por usuario (ADR-0013, 2026-12-07); sin probar en un Linux real (`S7-025`). S7.1 sigue pendiente de probarse en un Windows real (`S7-001`).
- **Estado de Etapa 6:** `COMPLETED` con pendientes declarados: WinGet y parches en Windows real, `S6-004` y `S6-005`. Ver el [informe de cierre](./development/stage-6-closure-report.md).
- **Estado de Etapa 5:** `COMPLETED` *(cierre aprobado por el usuario el 2026-12-04; ver [informe de cierre](./development/stage-5-closure-report.md))*
- **Skill maestro activo:** `sofia-data-engineering`

---

## 1. Tablero de Etapas Oficiales

| Etapa | Nombre | Estado | Sprint Actual | Observaciones |
| :---: | :--- | :---: | :---: | :--- |
| **0** | Arquitectura y preparación | `COMPLETED` | S0.1 (Cerrado) | Aprobada explícitamente por el usuario el 2026-12-03. ADRs `0001`–`0006` aceptados. |
| **1** | Core y Multi-Tenancy | `COMPLETED` | S1.1–S1.4 (Cerrados) | Aprobada por el usuario el 2026-12-03 (`0a3a333`). |
| **2** | Endpoint Agent | `COMPLETED` | S2.1–S2.4 (Cerrados) | Aprobada por el usuario el 2026-12-03 (`70a8efb`). |
| **3** | Inventario y Monitoreo | `COMPLETED` | S3.1–S3.4 (Cerrados) | Aprobada por el usuario el 2026-12-03 (`e2c3d6b`). |
| **4** | Remote Access | `COMPLETED` | S4.1–S4.4 (Cerrados) | Aprobada por el usuario el 2026-12-03 (`914cb52`). |
| **5** | Automation Engine | `COMPLETED` | S5.1–S5.4 (Cerrados) | Aprobada por el usuario el 2026-12-04 (`c5b4d3f`). ADR-0007 sigue Propuesto. [Informe de cierre](./development/stage-5-closure-report.md). |
| **6** | Software y Patch Management | `COMPLETED` | S6.1–S6.4 (Cerrados) | S6.1: inventario de software y Windows Update. S6.2: catálogo y despliegues WinGet (agente 0.5.0, migración `0007`). S6.3: despliegues de parches por KB/clasificación y sucursal, ventanas de mantenimiento y reinicio con aviso (agente 0.6.0, migración `0008`). S6.4: informe de cumplimiento por empresa/sucursal/equipo con CSV. Inventario verificado en Windows real; WinGet y parches pendientes de Windows real. Cerrada el 2026-12-05 al autorizar la Etapa 7, con los criterios 2 y 5 pendientes de Windows real. [Informe de cierre](./development/stage-6-closure-report.md). |
| **7** | Gestión avanzada | `IN_PROGRESS` | S7.1 a S7.5 (Implementados) | [Plan](./development/stage-7-plan.md): S7.1 red (SNMP con el agente 0.7.0 como sonda, ADR-0009 Aceptado, migración `0009`), S7.2 tickets/SLA (migración `0010`), S7.3 reportes (ADR-0010, migración `0011`), S7.4 activos (ADR-0011, migración `0012`), S7.5 Ansible (ADR-0012, migración `0013`, agente 0.8.0), S7.6 SRE. |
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

## 3. Validación en Vivo Completada (Docker Compose Local)

Todos los bloqueos previos para cerrar la Etapa 1 fueron ejecutados y verificados en entorno real:
1. [x] `docker compose up -d --build` (7/7 contenedores activos y saludables: `postgres`, `redis`, `api`, `automation-worker`, `scheduler`, `web`, `nginx` en `http://localhost:8080`) + `alembic upgrade head` (`0001_stage1_core_rls`) + `python -m rmm_core.cli.seed` + `GET /api/v1/health/ready` (`200 OK`, `database: ok`, `redis: ok`).
2. [x] `pytest tests/security/test_postgres_rls_live.py tests/unit -v` → **6/6 PASSED** contra PostgreSQL 16 real (rol `rmm_app` con `NOBYPASSRLS`, fail-closed, aislamiento cross-tenant, FK compuesta y `audit_logs` append-only).
3. [x] Playwright E2E `tests/e2e/stage1-console.spec.ts` → **1/1 PASSED** contra `http://localhost:8080` (login Superadmin, creación de empresa y verificación en auditoría).

> **Próximo paso:** Esperar autorización explícita del usuario para iniciar **Etapa 2 (Endpoint Agent en Go)**.

---

## Correcciones de seguridad — 2026-12-04 (ADR-0007)

Etapa 5 cerrada como `COMPLETED` el 2026-12-04 tras estas correcciones.

- Verificado: `pytest tests/unit` 10/10; consola `tsc --noEmit` y `next build`; `go test ./...`; `go vet` y build `windows/amd64`; `nginx -t` (dev y prod); `ruff`, `mypy`, `bandit -ll`; RLS live 5/5 (PostgreSQL 16).
- No verificado: Playwright E2E, `go test -race`, diálogo de consentimiento en Windows real.
- Hallazgos altos corregidos el 2026-12-04 (`pytest tests/unit` 15/15, RLS live 5/5, `ruff`, `mypy`, `bandit`).
- Hallazgos menores corregidos el 2026-12-04: selector de empresas completo, códigos TOTP de un solo uso y heartbeat del agente independiente de los jobs (`pytest tests/unit` 15/15, `ruff`, `mypy`, `bandit`, `go vet`/`go test` + build `windows/amd64`, consola `tsc` y `next build`).
- `npm run lint` de la consola restaurado con `eslint.config.mjs` (ESLint 9, configuración plana de Next.js): 0 errores, 0 avisos.
- Pendiente: no se probó el agente en Windows con un job largo real.

## Etapa 6 — Sprint S6.1 (2026-12-04)

- Agente 0.4.0: software instalado desde el registro (`Uninstall` 64 y 32 bits), escaneo de Windows Update cada 6 h en segundo plano (script embebido, solo lectura) e inventario enviado solo si cambia (o cada 6 h).
- Backend: `SoftwareItem` validado en `/agent/inventory`; módulo `software` con `/agent/patches` y `GET /devices/{id}/patches`; migración `0006_stage6_patch_state_rls`.
- Consola: sección **Software y Parches** por equipo.
- Verificado: `go vet` (Linux y Windows), `go test ./...`, build `windows/amd64`; `pytest tests/unit` 18/18; RLS live 6/6 y migración `0006` arriba/abajo/arriba en PostgreSQL 16; `ruff`, `mypy`, `bandit`; consola `lint`, `tsc`, `next build`; migración aplicada en el stack local.
- No verificado: colector de registro y escaneo de Windows Update en un Windows real; flujo completo en navegador; Playwright E2E.

## Etapa 6 — Sprint S6.2 (2026-12-04)

- Jobs tipados (ADR-0008): `automation_jobs.kind` (`script` | `software`) y `action` estructurada; los jobs de software no llevan script. Resultado estructurado en `automation_job_runs.result`.
- Backend: catálogo WinGet por empresa (`/software/catalog`) y despliegues (`/software/deployments`) que crean jobs `software` siempre pendientes de aprobación de otra persona; solo equipos Windows; alcance por sucursal; un agente anterior a 0.5.0 nunca recibe la acción (la ejecución falla cerrada). Migración `0007_stage6_software_rls` con RLS.
- Estado por equipo: `verified` solo si la comprobación posterior del agente (`winget list`) muestra el estado deseado (y la versión fijada); un código de salida 0 sin comprobación queda como `succeeded` (sin verificar).
- Agente 0.5.0: ejecutor `software` con `winget.exe` y argv fijo (sin shell), revalidación de argumentos, localización de WinGet bajo `LocalSystem` y `kind` desconocido rechazado.
- Corregido: `_ensure_job_in_scope` se llamaba a sí mismo sin fin para usuarios restringidos por sucursal cuando el job estaba dentro de sus sucursales (ahora en `automation/service.py`, con prueba de regresión).
- Consola: catálogo, nuevo despliegue, aprobación/cancelación y estado por equipo en **Software y Parches**.
- Verificado: `pytest tests/unit` 24/24; RLS live 7/7 y migración `0007` arriba/abajo/arriba en PostgreSQL 16; `ruff`, `mypy`; `gofmt`, `go vet`, `go test ./...`, build `windows/amd64`.
- No verificado: consola (`lint`, `tsc`, `next build`) tras S6.2; WinGet real bajo `LocalSystem` en Windows; flujo en navegador; Playwright E2E.

## Etapa 6 — Sprint S6.3 (2026-12-05)

- Ventanas de mantenimiento por empresa (zona horaria IANA, días, hora de inicio, 30 min a 12 h; pueden cruzar la medianoche).
- Despliegues de parches como jobs tipados `patch`: aprobación por KB y/o clasificación (Críticas, Seguridad, Definiciones, Acumulativos, Actualizaciones; sin drivers ni actualizaciones de versión), a equipos concretos o a una sucursal completa; siempre con aprobación de otra persona.
- La API entrega el job solo con la ventana abierta y firma el fin de la ventana como límite de reinicio; sin ventana no se permite reiniciar.
- Agente 0.6.0: script de instalación embebido (COM de Windows Update; la selección llega en una variable de entorno, no en la línea de comandos); omite actualizaciones que piden intervención del usuario; reinicio solo si el despliegue lo permite, antes del límite y tras avisar al usuario de la consola, que puede posponerlo (`shutdown.exe` con argv fijo y 2 min de margen). Tras instalar, vuelve a escanear parches.
- Estado por equipo: `verified` (instalado), `reboot_pending` (instalado, falta reiniciar), `not_applicable`, `failed`; el detalle muestra cada KB y los pendientes del último escaneo.
- Consola: ventanas, nuevo despliegue de parches, aprobación/cancelación y estado por equipo en **Software y Parches**.
- Verificado: `pytest tests/unit` 28/28; RLS live 8/8 y migración `0008` arriba/abajo/arriba en PostgreSQL 16; `ruff`, `mypy`, `bandit`; `gofmt`, `go vet` (Linux y Windows), `go test ./...`, build `windows/amd64`; consola `lint`, `tsc`, `next build`; migración aplicada en el stack local.
- No verificado: instalación real de Windows Update y reinicio en un Windows; diálogo de aviso de reinicio; flujo en navegador; Playwright E2E.

> **Próximo paso:** probar el agente 0.6.0 en el equipo Windows de pruebas (inventario, parches, un despliegue WinGet y un despliegue de parches con ventana) y, con aprobación, cerrar con S6.4 (cumplimiento, E2E e informe de cierre).

## Etapa 6 — Sprint S6.4 (2026-12-05)

- Informe de cumplimiento de Windows Update (`GET /api/v1/software/compliance`, opcional `?site_id=`, permiso `monitoring:read`). Cubre los equipos Windows activos dentro del alcance del usuario. Cada equipo queda `compliant`, `non_compliant` (seguridad o críticas pendientes, o reinicio pendiente), `stale` (escaneo de más de 7 días) o `unknown` (sin escaneo). El informe incluye totales, porcentaje y resumen por sucursal.
- Consola: panel **Cumplimiento de parches** con filtro por sucursal y por estado, y exportación CSV con las celdas protegidas contra fórmulas.
- E2E Playwright `tests/e2e/stage6-software-patches.spec.ts`. Un agente Windows simulado y firmado se enrola y reporta un escaneo; después la prueba recorre cumplimiento, catálogo, ventana y despliegue de parches, y comprueba que el creador no puede aprobar. Los helpers de login y MFA se extraen a `tests/e2e/helpers.ts`.
- Evidencia en Windows real: `DESKTOP-DO5T73H` (agente 0.4.0) reportó inventario y escaneo de parches el 2026-12-04.
- Verificado:
  - backend: `pytest tests` 30/30, RLS live 8/8 (migraciones arriba, abajo y arriba), `ruff`, `mypy` (83 archivos), `bandit`;
  - agente: `gofmt`, `go vet`, `go test ./...`;
  - consola: `lint`, `tsc`, `next build`;
  - specs E2E: `tsc --strict`;
  - consulta de cumplimiento ejecutada contra el PostgreSQL local.
- No verificado:
  - ejecución del E2E: requiere el secreto TOTP del administrador y no existe `playwright.config.ts`;
  - panel en el navegador;
  - CI de GitHub;
  - WinGet, parches y reinicio en un Windows real.

- E2E reproducible (2026-12-05): `tests/e2e/playwright.config.ts`, stack desechable `docker-compose.e2e.yml` (proyecto `sofia-e2e`, superadmin de prueba, sin puerto en el host) y job `.github/workflows/ci-e2e.yml`. Ejecutado en local: 2/2 (Etapas 1 y 6). Resuelve `S6-007`.

## Etapa 7 — Sprint S7.1 (2026-12-05)

Monitoreo de red con el agente como sonda ([ADR-0009](./adr/ADR-0009-network-monitoring-agent-probe.md), aprobado por el usuario el 2026-12-05).

- **Backend** (módulo `network`, migración `0009` con RLS en 4 tablas):
  - credenciales SNMP v2c/v3 cifradas con Fernet (`NETWORK_CREDENTIALS_KEY`, obligatoria en producción); ninguna respuesta devuelve secretos;
  - sondas: equipos enrolados con sucursal y agente 0.7.0 o superior;
  - equipos de red por sucursal (router, switch, firewall, punto de acceso, impresora, UPS) con sonda de la misma sucursal, intervalo de 30 a 3600 s y hasta 500 por sonda;
  - estado efectivo `up`/`down`/`unknown`/`no_probe`/`disabled` (sin sonda activa no se marca caído) y disponibilidad de 24 h;
  - alertas en la tabla `alerts` (`network_device_id`, una sola entidad por alerta): caído tras 2 fallos seguidos, consumible ≤15 % (aviso) o ≤5 % (crítico), UPS en batería; se resuelven solas;
  - API del agente `/agent/network/config` (etag) y `/agent/network/samples`; el heartbeat devuelve `network_probe` y solo las sondas piden configuración;
  - permisos `network:read` (todos los roles de empresa) y `network:write` (operador y administrador de empresa); auditoría de cada alta, cambio y baja.
- **Agente 0.7.0** (`internal/netprobe`): ICMP en Windows con `IcmpSendEcho` (sin privilegios), SNMP de solo lectura con `gosnmp` y OIDs fijos (sistema, interfaces, Printer-MIB, UPS-MIB), 16 sondeos en paralelo y bucle propio que no bloquea el heartbeat.
- **Consola:** sección **Red** (equipos con estado, detalle de interfaces, consumibles, UPS y latencia de 24 h; sondas; credenciales de solo escritura). En Dispositivos se puede asignar la sucursal de un equipo y la del token de enrolamiento. La lista de alertas se refresca cada 30 s.
- **Verificado:**
  - backend: `pytest tests` 32/32, RLS live 9/9 (migraciones arriba, abajo y arriba en PostgreSQL 16), `ruff`, `mypy` (90 archivos), `bandit`;
  - agente: `gofmt`, `go vet` (Linux y Windows), `go test ./...` y compilación Windows;
  - carga: 200 objetivos con 200 ms de SNMP cada uno en 2,6 s, pico de concurrencia 16 (sesiones simuladas);
  - SNMP real: v2c y v3 authPriv (SHA/AES) contra net-snmp 5.9.4 en contenedor, y rechazo con comunidad incorrecta;
  - consola: `lint`, `tsc`, `next build`;
  - E2E Playwright 3/3 en el stack desechable. La spec de Etapa 7 usa el binario real del agente (Linux) y net-snmp: sucursal, token, enrolamiento, sonda, credencial, equipo SNMP "En línea" con su sysName, equipo inalcanzable "Caído" con alerta, disponibilidad del 100 % e interfaces reales.
- **Corregido durante la verificación:** la migración `0009` fallaba en PostgreSQL (helper `_uuid`); la consola no permitía asignar sucursal a un equipo, requisito para designarlo como sonda.
- **No verificado:** sonda en un Windows real (ICMP de Windows y SNMP contra un equipo físico, `S7-001`); CI de GitHub (el job E2E ahora compila el agente y arranca net-snmp).
- Pendientes conocidos: `S7-001` a `S7-005` en [KNOWN_ISSUES](./KNOWN_ISSUES.md).

> S7.1: falta probar la sonda en un Windows real (`S7-001`).

## Etapa 7 — Sprint S7.2 (2026-12-05)

Service Desk con SLA en calendario laboral, escalado y tickets desde alertas.

- **Backend** (módulo `tickets`, migración `0010` con RLS en `service_desk_settings`, `tickets` y `ticket_events`):
  - tickets con número correlativo por empresa, prioridad (baja, media, alta, crítica), estado, solicitante, sucursal y equipo o equipo de red;
  - transiciones validadas: nuevo → en curso, en espera o resuelto; resuelto → reabierto o cerrado; cerrado es final;
  - "En espera" detiene el SLA y al reanudar desplaza los vencimientos por el tiempo laboral pausado; pasar a "En curso", pausar, resolver o responder con un comentario cuenta como primera respuesta (las notas internas no);
  - asignación solo a administradores y técnicos de la empresa o a usuarios de plataforma; un técnico restringido por sucursal solo ve y crea tickets de sus sucursales;
  - SLA por empresa: huso IANA, días y horario laborables, feriados, y objetivos de respuesta y resolución por prioridad en horario laboral o 24x7 (crítica 24x7 por defecto);
  - Celery Beat cada 60 s: `ticket-sla-sweep` marca incumplimientos, sube el nivel de escalado y asigna el responsable configurado; `tickets-from-critical-alerts` abre tickets de alertas críticas nuevas si la empresa lo activa;
  - ticket desde una alerta (uno por alerta; prioridad alta, o crítica si la alerta lo es), con sucursal y equipo heredados;
  - borrar un equipo o una alerta conserva el ticket y solo limpia el vínculo (`ON DELETE SET NULL (columna)` de PostgreSQL 15+);
  - permisos `tickets:read` (todos los roles de empresa), `tickets:write` (técnico, operador y administrador de empresa) y `tickets:manage` (operador y administrador de empresa); auditoría de cada alta, cambio, comentario, ajuste e incumplimiento.
- **Consola:**
  - sección **Mesa de ayuda**: resumen, lista con filtros (estado, prioridad, asignado, SLA vencido, búsqueda por número o título) e indicador de SLA, creación, detalle con historial, comentarios y notas internas, y cambio de estado, prioridad y asignación;
  - configuración del SLA;
  - botón **Crear ticket** en las alertas;
  - al abrir "Monitoreo y Alertas" se refrescan las alertas.
- **Verificado:**
  - backend: `pytest tests` 48/48 (incluye `test_business_time.py` con fines de semana, feriados, fuera de horario, horario de verano de Nueva York y 24x7, y `test_tickets.py` con flujo, pausa, alcance por sucursal, aislamiento, ajustes, alertas, automatización y barrido SLA), `ruff`, `mypy` (98 archivos), `bandit`;
  - RLS live 10/10 en PostgreSQL 16 con migraciones arriba, abajo y arriba;
  - consola: `lint`, `tsc`, `next build`;
  - E2E Playwright 4/4 en el stack desechable. La spec de S7.2 (`stage7-tickets.spec.ts`) cubre configuración del SLA, agente simulado con CPU y disco altos, ticket desde la alerta de aviso, ticket automático de la alerta crítica creado por Celery Beat, y un ticket manual con asignación, nota interna, respuesta, pausa, reanudación, cambio de prioridad, resolución y cierre.
- **Corregido durante la verificación:**
  - con PostgreSQL, crear o modificar un ticket respondía 404: el contexto RLS es local a la transacción y la respuesta se leía después del `commit`. Ahora se lee antes. Las pruebas unitarias (SQLite) no podían detectarlo; la E2E sí;
  - la configuración del SLA se reiniciaba al guardar y no mostraba la confirmación;
  - el stack E2E (local y CI) no arrancaba el worker de Celery ni Beat; ahora sí.
- **No verificado:**
  - escalado y vencimientos con tiempo real transcurrido: el barrido se probó en pytest con un reloj adelantado, no esperando horas en el stack;
  - el worker registró 2 trazas de error en la pasada E2E que no se revisaron antes de desmontar el stack. La causa probable es el primer ciclo de Beat antes de crear las tablas, pero no está confirmada;
  - CI de GitHub.
- Pendientes conocidos: `S7-006` a `S7-012` en [KNOWN_ISSUES](./KNOWN_ISSUES.md) (adjuntos, notificaciones, crédito de pausa al cambiar prioridad, entre otros).


## Etapa 7 — Sprint S7.3 (2026-12-06)

Reportes a demanda y programados en CSV y HTML imprimible ([ADR-0010](./adr/ADR-0010-reports-storage-and-scheduled-scope.md), aceptado el 2026-12-06).

- **Backend** (módulo `reporting`, migración `0011` con RLS en `report_schedules` y `report_runs`):
  - tipos: disponibilidad (equipos por franjas de 15 min con métricas; red si el usuario tiene `network:read`), cumplimiento de parches, inventario y tickets/SLA;
  - CSV con BOM, CRLF y neutralización de fórmulas; HTML escapado, sin JavaScript y con CSS de impresión;
  - archivos en PostgreSQL con SHA-256, límite de 20 000 filas y 10 MB (si se supera, el reporte queda como fallido), retención de 90 días con purga horaria;
  - descarga como adjunto con CSP `default-src 'none'`, `nosniff`, `no-store` y auditoría;
  - programaciones diarias, semanales o mensuales a una hora local (huso IANA). Celery Beat (`report-schedules`, 60 s) genera cada periodo una sola vez (`(schedule_id, scheduled_for)` único y `SKIP LOCKED`) con el alcance actual del responsable; si este pierde el acceso, la programación se desactiva y se audita;
  - permisos `reports:read` y `reports:manage`, más el permiso de la fuente de cada tipo; un usuario restringido por sucursal solo genera y ve reportes de sus sucursales.
- **Consola:** sección **Reportes** con generación a demanda, lista con descarga autenticada (fetch + blob) y programaciones.
- **Verificado:**
  - backend: `pytest tests` 56 pasadas y 11 omitidas (las RLS live sin PostgreSQL), `ruff`, `mypy` (108 archivos), `bandit`. `test_reports.py` cubre próximas ejecuciones (incluido horario de verano), renderizado, cada generador, alcance y aislamiento, reportes demasiado grandes, programación una vez por periodo, desactivación por pérdida de acceso y purga;
  - RLS live 11/11 en PostgreSQL 16 con migraciones arriba, abajo y arriba (`test_rls_reports_isolation`: aislamiento, `WITH CHECK`, claves compuestas entre empresas, un solo reporte por periodo y `ON DELETE SET NULL (schedule_id)`);
  - consola: `lint`, `tsc`, `next build`;
  - E2E Playwright 5/5 en el stack desechable. `stage7-reports.spec.ts` genera inventario en CSV y disponibilidad en HTML, los descarga y comprueba su contenido, crea una programación semanal y borra un reporte;
  - las 2 trazas del worker pendientes de S7.2 quedan explicadas: el primer ciclo de Beat corre antes de las migraciones (`relation "automation_jobs" does not exist`). Después las tareas corren sin errores, incluida `rmm_core.reports.run_due_schedules` cada minuto.
- **No verificado:**
  - la generación de un reporte programado por Beat en el stack real: el siguiente periodo cae horas después. "Una vez por periodo" está probado en pytest con reloj adelantado y en PostgreSQL con la restricción única;
  - CI de GitHub.
- Pendientes conocidos: `S7-013` a `S7-019` en [KNOWN_ISSUES](./KNOWN_ISSUES.md) (sin envío por correo, disponibilidad aproximada por métricas, generación síncrona, entre otros).


## Etapa 7 — Sprint S7.4 (2026-12-06)

Ciclo de vida de activos y avisos de garantía ([ADR-0011](./adr/ADR-0011-asset-lifecycle-and-warranty-notices.md), aceptado el 2026-12-06).

- **Backend** (módulo `assets`, migración `0012` con RLS en `assets` y `asset_events`):
  - activos con agente, equipos de red y activos sin agente: etiqueta única por empresa, categoría, fabricante, modelo, serie, sucursal, departamento, proveedor, fecha y coste de compra, garantía y notas;
  - estados en stock, asignado, en reparación y retirado (final), con transiciones validadas. Asignado exige responsable (nombre y correo opcional); volver a stock o retirar lo limpia; en reparación lo conserva;
  - enlace opcional y único con un equipo enrolado o un equipo de red; sin sucursal indicada hereda la del equipo; el departamento debe ser de la misma sucursal. Borrar el equipo conserva el activo (`ON DELETE SET NULL (columna)`);
  - avisos de garantía: por vencer (30 días) o vencida, calculados al guardar y cada hora por Beat (`asset-warranty-sweep`); cada aviso entra una sola vez en el historial y la auditoría; un activo retirado no da avisos;
  - un usuario restringido por sucursal solo ve y gestiona activos de sus sucursales y no puede crear activos sin sucursal;
  - permisos `assets:read`, `assets:write` y `assets:manage` (borrar).
- **Consola:** sección **Activos** con resumen (las tarjetas de garantía filtran la lista), filtros, alta y edición con selector de equipo enlazado, detalle con cambio de estado e historial.
- **Verificado:**
  - backend: `pytest tests` 60 pasadas y 11 omitidas (las RLS live sin PostgreSQL), `ruff`, `mypy` (114 archivos), `bandit`. `test_assets.py` cubre reglas de garantía, ciclo de vida, enlaces y duplicados, historial de cambios, barrido con reloj adelantado (cada aviso una vez), alcance por sucursal, roles y aislamiento entre empresas;
  - RLS live 12/12 en PostgreSQL 16 con migraciones arriba, abajo y arriba (`test_rls_assets_isolation`: aislamiento, `WITH CHECK`, claves compuestas entre empresas, un activo por equipo, etiqueta única, `SET NULL (device_id)` y borrado en cascada del historial);
  - consola: `lint`, `tsc`, `next build`;
  - E2E Playwright 6/6. `stage7-assets.spec.ts` registra un portátil enlazado al agente (sucursal heredada, asignado, garantía a 10 días), lo pasa a reparación, lo edita, registra y retira un monitor sin agente, y filtra por garantía desde el resumen.
- **No verificado:**
  - la tarea horaria `asset-warranty-sweep` en el stack real: está registrada en el worker, pero la pasada E2E dura menos de una hora. El barrido se probó en pytest con el reloj adelantado;
  - CI de GitHub.
- Pendientes conocidos: `S7-020` a `S7-024` en [KNOWN_ISSUES](./KNOWN_ISSUES.md) (avisos solo en la consola, umbral fijo, fecha UTC, sin importación CSV).

## Etapa 7 — Sprint S7.5 (2026-12-06)

Automatización Linux con Ansible como job tipado y firmado ([ADR-0012](./adr/ADR-0012-linux-automation-with-ansible.md), aceptado el 2026-12-06). Los playbooks salen de la biblioteca de SOFIA DATA, no de `ansible-pull` desde Git.

- **Backend** (módulo `automation`, migración `0013_stage7_ansible_playbooks` con RLS en `automation_playbooks`):
  - biblioteca de playbooks: un solo YAML de hasta 256 KB, con SHA-256, esquema de variables y límite de tiempo. Solo `localhost`, `all` o `127.0.0.1`; sin roles, `include_*`, `import_*`, `vars_files` ni `vars_prompt`;
  - `kind` `ansible` (`POST /automation/ansible-jobs`): solo equipos Linux con agente 0.8.0 (los anteriores fallan cerrado); variables validadas; aprobación de otra persona siempre, también en simulación;
  - el payload firmado lleva el playbook, su SHA-256 y las variables. Un resultado que no describe el playbook aprobado marca la ejecución como fallida;
  - `GET /automation/jobs?kind=` para filtrar por tipo.
- **Agente 0.8.0:**
  - `ansible-playbook -i localhost, -c local` con argumentos fijos, sin shell y con las variables en un JSON temporal;
  - `HOME` y directorio temporales (0700), y variables `ANSIBLE_*` del entorno descartadas;
  - resumen `PLAY RECAP` y tareas fallidas;
  - `ansible_unavailable` si falta Ansible (nunca lo instala) y `unsupported_os` fuera de Linux.
  - Unidad de systemd de ejemplo en `agent/installers/linux/`.
- **Consola:** en Automatización, biblioteca de playbooks, formulario de ejecución (equipos Linux, variables tipadas, simulación) y ejecuciones con aprobación y resumen por equipo.
- **Ajuste respecto al ADR:** el callback `json` de Ansible es de la colección `ansible.posix` y no viene en `ansible-core`. El agente lee la salida estándar, que sí viene en el núcleo. Queda anotado en el ADR.
- **Verificado:**
  - backend: `pytest tests` 62 pasadas y 13 omitidas (las RLS live sin PostgreSQL), `ruff`, `mypy` (115 archivos), `bandit`. `test_ansible.py` cubre reglas del playbook y variables, biblioteca y aislamiento, solo Linux, aprobación de otra persona, payload firmado, agente antiguo fallando cerrado, resultado aceptado y resultado falsificado rechazado, filtro por tipo y permisos;
  - RLS live 13/13 en PostgreSQL 16 con migraciones arriba, abajo y arriba (`test_rls_ansible_playbooks_isolation`);
  - agente: `go vet`, `go test ./...` y compilación Windows. `ansible_test.go` usa un `ansible-playbook` simulado (argumentos, archivo de variables, permisos, entorno, fallos, límites y tiempo agotado). `ansible_integration_test.go` pasó con ansible-core 2.19.11 real (Debian): simulación sin escritura, ejecución real con metacaracteres intactos, fallo en bucle y fallo ignorado;
  - consola: `lint`, `tsc`, `next build`;
  - E2E `stage7-ansible.spec.ts` con el agente real y ansible-core 2.16.3 real (Ubuntu 24.04, solo el núcleo). Recorre biblioteca, rechazo de un playbook remoto, petición, bloqueo de autoaprobación, aprobación por otra persona, resultado en la consola y archivo escrito en disco.
- **No verificado / con incidencias:**
  - una máquina Linux real con systemd (`S7-025`);
  - la suite E2E completa no pasó entera el 2026-12-06: en las 3 pasadas hubo `503` del límite de nginx en otras suites (`S7-031`, resuelto el 2026-12-07 con ADR-0013; ver abajo). La de Ansible pasó en la tercera; en las dos primeras agotó su tiempo porque la prueba buscaba un botón que el panel ya había cambiado (en la segunda, la captura muestra la ejecución real terminada y correcta);
  - CI de GitHub.
- Pendientes conocidos: `S7-025` a `S7-031` en [KNOWN_ISSUES](./KNOWN_ISSUES.md).

## Límite de peticiones por usuario (2026-12-07)

Resuelve `S7-031` con la opción que eligió el usuario, limitar por usuario ([ADR-0013](./adr/ADR-0013-per-user-api-rate-limit.md)).

- **API:** límite de 600 peticiones por minuto por usuario verificado, contado después de comprobar la firma del token y antes de consultar la base de datos. Se configura con `API_USER_RATE_LIMIT_PER_MINUTE` y responde `429` con `Retry-After`. Los agentes siguen limitados por equipo, como antes.
- **nginx** (desarrollo y producción): queda solo como tope contra inundaciones por IP: `/api/` a 1200 por minuto con ráfaga de 300, y `/api/v1/auth/` a 30 por minuto con ráfaga de 20. Responde `429` en vez de `503`.
- **MFA:** el presupuesto de 5 intentos por usuario cada 5 minutos ahora solo cuenta códigos incorrectos (antes también contaba los aciertos y bloqueaba a quien iniciaba sesión a menudo), con un tope atómico de 30 intentos para acotar intentos en paralelo.
- **Verificado:**
  - `pytest tests`: 64 pasadas y 13 omitidas, más `ruff`, `mypy` y `bandit`. `test_rate_limit_per_user.py` prueba que dos usuarios desde la misma IP tienen cupos separados, el `429` con `Retry-After`, y que un token falso no consume cupo. `test_mfa_recovery.py` prueba que 8 inicios de sesión correctos no bloquean y que 5 fallos sí;
  - `nginx -t` con la configuración nueva;
  - E2E completa en un stack limpio: **7/7**, sin ningún `429` ni `503` en nginx.
- **No verificado:** carga real con muchos agentes detrás de una IP, y CI de GitHub.

> **Próximo paso:** con aprobación, S7.6 (SRE). Siguen pendientes `S7-001` y `S7-025`.
