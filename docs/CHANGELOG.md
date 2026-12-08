# Changelog — SOFIA DATA

Todos los cambios relevantes del proyecto se documentan en este archivo siguiendo [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).

---

## [Unreleased]

### Changed — 2026-12-07 (límite de peticiones, ADR-0013)
- La API limita a 600 peticiones por minuto por usuario verificado (`API_USER_RATE_LIMIT_PER_MINUTE`), con `429` y `Retry-After`. Resuelve `S7-031`.
- nginx pasa a ser solo un tope por IP contra inundaciones: `/api/` 1200/min (ráfaga 300), `/api/v1/auth/` 30/min (ráfaga 20), y responde `429` en vez de `503`.

### Fixed — 2026-12-07
- MFA: el presupuesto de 5 intentos por usuario cada 5 minutos contaba también los códigos correctos y bloqueaba a quien iniciaba sesión varias veces seguidas. Ahora solo cuentan los fallos, con un tope atómico de 30 intentos.

### Added — 2026-12-06 (Etapa 7, Sprint S7.5)
- Automatización Linux con Ansible como job tipado y firmado (ADR-0012 aceptado, migración `0013_stage7_ansible_playbooks` con RLS en `automation_playbooks`):
  - biblioteca de playbooks por empresa: un único archivo YAML de hasta 256 KB, con SHA-256, esquema de variables (string, integer, number, boolean) y límite de tiempo de 1 a 60 minutos;
  - validación en el servidor: cada play apunta solo a `localhost`, `all` o `127.0.0.1`; se rechazan roles, `include_*`, `import_*`, `vars_files` y `vars_prompt`;
  - nuevo `kind` `ansible` (`POST /automation/ansible-jobs`), solo para equipos Linux con agente 0.8.0 o posterior; las variables se validan contra el esquema; siempre requiere la aprobación de otra persona, también la simulación (`--check --diff`);
  - el payload firmado lleva el playbook aprobado, su SHA-256 y las variables. El resultado se acepta solo si describe ese playbook (mismo SHA-256 y modo).
- `GET /automation/jobs` admite el filtro `kind`.
- Agente 0.8.0:
  - ejecutor `ansible`: comprueba el SHA-256 y ejecuta `ansible-playbook -i localhost, -c local playbook.yml -e @vars.json` con argumentos fijos y sin shell;
  - directorio de trabajo y `HOME` temporales (0700) que se borran al terminar, y variables `ANSIBLE_*` del entorno descartadas;
  - informa `ok`, `changed`, `failed`, `unreachable` y `skipped`, las tareas fallidas y la versión de ansible-core;
  - falla con `ansible_unavailable` si Ansible no está instalado (nunca lo instala) y con `unsupported_os` fuera de Linux.
- Unidad de systemd de ejemplo y guía en `agent/installers/linux/`.
- Consola: en **Automatización**, biblioteca de playbooks, formulario de ejecución (equipos Linux, variables tipadas, simulación) y ejecuciones con aprobación y resumen por equipo.
- Pruebas:
  - `test_ansible.py` y RLS live `test_rls_ansible_playbooks_isolation`;
  - `ansible_test.go` (con un `ansible-playbook` simulado) y `ansible_integration_test.go` (con ansible-core real, opcional);
  - E2E `stage7-ansible.spec.ts` con el agente real y ansible-core real. El job de CI E2E instala `ansible-core` en el contenedor de Playwright.

### Added — 2026-12-06 (Etapa 7, Sprint S7.4)
- Ciclo de vida de activos (módulo `assets`, migración `0012` con RLS en `assets` y `asset_events`, ADR-0011 aceptado):
  - activos con agente, equipos de red y activos sin agente, con etiqueta única por empresa, categoría, fabricante, modelo, serie, sucursal, departamento, proveedor, compra y garantía;
  - estados en stock, asignado, en reparación y retirado (final), con transiciones validadas; asignado exige responsable (texto libre y correo opcional);
  - enlace opcional y único con un equipo enrolado o un equipo de red; sin sucursal indicada, el activo hereda la del equipo. Borrar el equipo conserva el activo;
  - historial de alta, cambios (solo los campos que cambian) y estados, y auditoría de cada operación.
- Avisos de garantía: estado por vencer (30 días) o vencida, calculado al guardar y por la tarea de Beat `asset-warranty-sweep` (cada hora). Cada aviso se registra una sola vez en el historial y la auditoría.
- Permisos nuevos `assets:read` (todos los roles de empresa), `assets:write` (técnico, operador y administrador de empresa) y `assets:manage` (operador y administrador de empresa).
- Consola: sección **Activos** con resumen (las tarjetas de garantía filtran la lista), filtros, alta y edición, detalle con cambio de estado e historial.
- Pruebas: `test_assets.py`, RLS live `test_rls_assets_isolation` y E2E `stage7-assets.spec.ts`.


### Added — 2026-12-06 (Etapa 7, Sprint S7.3)
- Reportes (módulo `reporting`, migración `0011` con RLS en `report_schedules` y `report_runs`, ADR-0010 aceptado):
  - cuatro tipos: disponibilidad (equipos por franjas de 15 min con métricas, y red si el usuario tiene `network:read`), cumplimiento de parches, inventario y tickets/SLA;
  - CSV (UTF-8 con BOM, CRLF y neutralización de fórmulas) y HTML imprimible (todo escapado, sin JavaScript, CSS de impresión);
  - a demanda (`POST /reports/runs`) o programados (diario, semanal o mensual, a una hora local con huso IANA);
  - archivos guardados en PostgreSQL con SHA-256, límite de 20 000 filas y 10 MB, y retención de 90 días;
  - descarga siempre como adjunto, con CSP restrictiva, `nosniff` y `no-store`, y auditoría `report.downloaded`.
- Alcance (ADR-0010): un reporte a demanda usa el alcance de quien lo pide; uno programado, el de su responsable, recalculado en cada ejecución. Si el responsable pierde el acceso, la programación se desactiva y queda auditado. Un usuario restringido por sucursal solo ve reportes de sus sucursales.
- Celery Beat: `report-schedules` (60 s, cada periodo una sola vez gracias a `(schedule_id, scheduled_for)` único y `SKIP LOCKED`) y `report-retention` (cada hora).
- Permisos nuevos `reports:read` (todos los roles de empresa) y `reports:manage` (operador y administrador de empresa); además cada tipo exige el permiso de su fuente de datos.
- Consola: sección **Reportes** con generación a demanda, lista de reportes generados con descarga autenticada (fetch + blob) y gestión de programaciones.
- Pruebas: `test_reports.py`, RLS live `test_rls_reports_isolation` y E2E `stage7-reports.spec.ts`.

### Changed — 2026-12-06 (S7.3)
- El cálculo del cumplimiento de parches pasa de `software/router.py` a `software/compliance.py` para reutilizarlo en los reportes; el endpoint no cambia.
- E2E: `enrollAgent`, `signedPost` y `card` pasan a `tests/e2e/helpers.ts`.


### Added — 2026-12-05 (Etapa 7, Sprint S7.2)
- Service Desk (módulo `tickets`, migración `0010` con RLS en `service_desk_settings`, `tickets` y `ticket_events`):
  - tickets por empresa con número correlativo, prioridad, estado, solicitante, sucursal y equipo o equipo de red;
  - asignación a técnicos y administradores (de la empresa o de plataforma), comentarios, notas internas e historial completo;
  - estados con transiciones validadas; "En espera" detiene el reloj del SLA y al reanudar los vencimientos se desplazan;
  - auditoría de cada alta, cambio, comentario y ajuste.
- SLA con calendario laboral por empresa: huso horario IANA, días y horario laborables, y feriados. Cada prioridad tiene objetivos de respuesta y resolución en horario laboral o 24x7; por defecto, crítica es 24x7. El cálculo (`shared/business_time.py`) resuelve cambios de horario de verano.
- Celery Beat cada 60 s:
  - `ticket-sla-sweep` marca los incumplimientos y escala: sube el nivel y asigna el responsable de escalado configurado;
  - `tickets-from-critical-alerts` abre tickets de alertas críticas nuevas si la empresa lo activó.
- Ticket desde una alerta (`POST /tickets/from-alert/{id}`, uno por alerta). Permisos nuevos `tickets:read`, `tickets:write` y `tickets:manage`.
- Consola:
  - sección **Mesa de ayuda**: resumen, lista con filtros e indicador de SLA, creación, detalle con historial, comentarios, estado, prioridad y asignación, y configuración del SLA;
  - botón **Crear ticket** en las alertas.
- Pruebas:
  - `test_business_time.py` (fines de semana, feriados, fuera de horario, horario de verano de Nueva York, 24x7);
  - `test_tickets.py`;
  - RLS live de las tablas nuevas, incluido `ON DELETE SET NULL (columna)`;
  - E2E `stage7-tickets.spec.ts`.

### Fixed — 2026-12-05 (S7.2)
- Con PostgreSQL, las respuestas de crear o modificar un ticket se leían después del `commit`, sin el contexto RLS (local a la transacción), y devolvían 404. Ahora se leen antes de confirmar.
- La configuración del SLA en la consola se reiniciaba al guardar y no mostraba la confirmación.
- El stack E2E (script y `ci-e2e.yml`) no arrancaba el worker de Celery ni Beat, así que ninguna tarea programada se probaba.

### Changed — 2026-12-05 (S7.2)
- Consola: al abrir "Monitoreo y Alertas" se vuelven a pedir las alertas y los equipos críticos.
- `alerts` tiene la restricción única `(id, tenant_id)` para que los tickets la referencien con clave compuesta.
- Consola: `Field`, `FormError` y `selectClass` pasan a `components/ui/primitives.tsx` y se comparten entre los paneles.

### Added — 2026-12-05 (Etapa 7, Sprint S7.1)
- Monitoreo de red con el agente como sonda (ADR-0009): credenciales SNMP v2c/v3 cifradas (Fernet, `NETWORK_CREDENTIALS_KEY`), sondas por sucursal, equipos de red (router, switch, firewall, punto de acceso, impresora, UPS), muestras, disponibilidad 24 h y alertas (caído tras 2 fallos, consumible bajo ≤15 %/≤5 %, UPS en batería) con autorresolución. Migración `0009` con RLS; permisos `network:read` y `network:write`.
- API del agente: `POST /agent/network/config` (etag, sin secretos si no hay cambios) y `POST /agent/network/samples` (hasta 500 por envío). El heartbeat indica `network_probe`, así que solo las sondas piden configuración.
- Agente 0.7.0: paquete `netprobe` (ICMP en Windows con `IcmpSendEcho`, SNMP de solo lectura con `gosnmp` y OIDs fijos, 16 sondeos en paralelo) en un bucle propio que no bloquea el heartbeat.
- Consola: sección **Red** (equipos con estado y detalle de interfaces, consumibles, UPS y latencia 24 h; sondas; credenciales de solo escritura). En Dispositivos se puede asignar sucursal a un equipo y al token de enrolamiento.
- Pruebas: `go test` con sesiones SNMP simuladas, carga de 200 objetivos, integración contra net-snmp real (`tests/fixtures/snmpd`), RLS live de las tablas de red y E2E `stage7-network.spec.ts` con el binario real del agente.

### Fixed — 2026-12-05 (S7.1)
- La migración `0009` fallaba al crear las tablas (helper `_uuid` sin argumentos posicionales); detectado al ejecutarla contra PostgreSQL 16.

### Added — 2026-12-05 (Etapa 7, planificación)
- Plan de la Etapa 7 (`docs/development/stage-7-plan.md`) y ADR-0009 (Propuesto): monitoreo de red con el agente como sonda SNMP/ICMP de solo lectura.
- Etapa 6 cerrada con pendientes declarados en Windows real (criterios 2 y 5).

### Added — 2026-12-05 (E2E reproducible)
- `tests/e2e/playwright.config.ts`, `package.json` y `tsconfig.json` propios; `docker-compose.e2e.yml` levanta un stack desechable con superadmin de prueba; job `.github/workflows/ci-e2e.yml` con secretos generados en cada run.
- Helpers E2E: guardan el secreto MFA enrolado y no reutilizan un código TOTP (la API acepta cada código una vez).

### Fixed — 2026-12-05 (E2E)
- Spec de la Etapa 6: el equipo aparece en los formularios de WinGet y de parches; se selecciona por etiqueta exacta.

### Added — 2026-12-05 (Etapa 6, Sprint S6.4)
- `GET /api/v1/software/compliance`: cumplimiento de Windows Update por empresa, sucursal y equipo (`compliant`, `non_compliant`, `stale`, `unknown`), respetando el alcance por sucursal.
- Consola: panel de cumplimiento de parches con filtros y exportación CSV.
- E2E Playwright de software y parches con agente simulado (`tests/e2e/stage6-software-patches.spec.ts`) y helpers compartidos (`tests/e2e/helpers.ts`).
- Informe de cierre propuesto de la Etapa 6 (`docs/development/stage-6-closure-report.md`).

### Added — 2026-12-05 (Etapa 6, Sprint S6.3)
- Ventanas de mantenimiento por empresa y despliegues de Windows Update por KB y/o clasificación, a equipos o a una sucursal, como jobs tipados `patch` con aprobación de otra persona.
- La API solo entrega parches con la ventana abierta; el fin de la ventana viaja firmado como límite de reinicio.
- Agente 0.6.0: instalación con script embebido, reinicio con aviso al usuario (puede posponerlo) solo dentro de la ventana, y nuevo escaneo de parches tras instalar.
- Migración `0008_stage6_patch_rls`: tablas `maintenance_windows` y `patch_deployments` con RLS; `automation_jobs.kind` admite `patch`.
- API: nueva dependencia `tzdata` (zonas horarias IANA en imágenes sin base de datos del sistema).

### Added — 2026-12-04 (Etapa 6, Sprint S6.2)
- Catálogo WinGet por empresa y despliegues de instalar/actualizar/desinstalar como jobs tipados `software`, siempre con aprobación de otra persona y verificación posterior por equipo (`verified` solo si `winget list` confirma el estado).
- Agente 0.5.0: ejecutor WinGet sin shell; rechaza `kind` desconocidos y argumentos inválidos. La API no envía acciones de software a agentes anteriores a 0.5.0.
- Migración `0007_stage6_software_rls`: `automation_jobs.kind`/`action`, `automation_job_runs.result`, tablas `software_catalog_items` y `software_deployments` con RLS.
- Consola: formulario de empresas con slug generado desde el nombre y errores junto al formulario.
- **Cambio de contrato:** `JobOut.script_id` puede ser `null` y se añaden `kind` y `action`; `JobRunOut` añade `result`.

### Fixed — 2026-12-04 (S6.2)
- Recursión infinita en la comprobación de alcance por sucursal de los jobs de automatización.
- KNOWN_ISSUES: el acceso remoto con MeshCentral figuraba como implementado; se registra la brecha real como `S4-001`.

### Fixed — 2026-12-04 (CI de seguridad)
- `CI Security & Secrets Scanning` nunca había pasado: `aquasecurity/trivy-action@0.28.0` ya no existe. Acciones fijadas por hash de commit (`trivy-action` v0.36.0, `gitleaks-action` v2.3.9).
- Consola: `postcss` 8.4.31 anidado en Next.js (CVE-2026-45623 y CVE-2026-73646, HIGH) sustituido por el `postcss` 8.5.34 del proyecto mediante `overrides`.

### Changed — 2026-12-04 (MFA y dependencias)
- Alta de MFA: código QR generado en el navegador con `qrcode.react` (la clave no sale a servicios externos); la clave manual queda como alternativa. El alta se solicita una sola vez aunque React ejecute los efectos dos veces.
- Códigos de recuperación MFA utilizables: se muestran una vez al activar MFA, permiten entrar una sola vez (`auth.mfa_recovery_code_used` en auditoría) y la consola ofrece configurar un autenticador nuevo, que reemplaza los códigos anteriores. El MFA no se desactiva al usarlos.
- `/auth/mfa/verify` limitado a 5 intentos por usuario cada 5 minutos (antes sin límite: el código TOTP era adivinable por fuerza bruta).
- API: `opentelemetry-api` fijado a `<1.46`; la 1.46 hace que FastAPI 0.165 responda 500 a todas las peticiones.

### Added — 2026-12-04 (Etapa 6, Sprint S6.1)
- Agente 0.4.0: inventario de software instalado (registro de Windows) y escaneo de Windows Update en segundo plano cada 6 h; el inventario se envía solo cuando cambia.
- API: validación estricta del software reportado; módulo `software` con `POST /agent/patches` y `GET /devices/{id}/patches`; migración `0006_stage6_patch_state_rls` con RLS.
- Consola: sección **Software y Parches** por equipo.
- **Cambio de contrato:** `/agent/inventory` rechaza elementos de software con campos desconocidos.
- Etapa 6 iniciada: [plan de etapa](./development/stage-6-plan.md) y [ADR-0008](./adr/ADR-0008-software-and-patch-actions.md) (Propuesto) para acciones tipadas de software y parches.

### Changed — 2026-12-04
- Etapa 5 (Automation Engine) cerrada como `COMPLETED` con aprobación del usuario; [informe de cierre](./development/stage-5-closure-report.md). ROADMAP y KNOWN_ISSUES actualizados.

### Fixed — 2026-12-04
- Consola: añadido `eslint.config.mjs` (ESLint 9) para que `npm run lint` funcione; corregidos los dos avisos que mostraba (`providers.tsx`, `postcss.config.mjs`).

### Security — 2026-12-04 (hallazgos menores)
- Selector de empresas de la consola: carga todas las páginas (`apiRequestAll`), no solo las primeras 25.
- Códigos TOTP de un solo uso: el paso de tiempo aceptado se marca en Redis y no puede reutilizarse ni en el inicio de sesión ni en el enrolamiento.
- Agente: los jobs y las solicitudes de consentimiento se ejecutan en un ciclo en segundo plano; el heartbeat sigue enviándose durante jobs largos.

### Security — 2026-12-04 (hallazgos altos)
- Restricción por sucursal aplicada a dispositivos, monitoreo, alertas, acceso remoto, automatización y tokens de enrolamiento.
- IP del cliente: `X-Forwarded-For` solo se acepta desde un proxy interno; NGINX lo sobrescribe.
- Resultados de jobs: una ejecución terminada no acepta otro resultado; las ejecuciones sin respuesta pasan a `timed_out` (tarea Celery cada 60 s). El agente recibe una ejecución por ciclo.
- Usuarios compartidos entre empresas: un administrador de empresa solo suspende su membresía; no puede renombrarlos ni revocar sus sesiones.
- `APP_ENV=production` exige `JWT_SECRET_KEY` propio (≥ 32 caracteres), `MFA_ENCRYPTION_KEY` Fernet válida y `COOKIE_SECURE=true`.

### Security — 2026-12-04 (ADR-0007)
- MFA obligatorio exigido en el backend; enrolamiento TOTP en la pantalla de acceso.
- Aprobación obligatoria para creadores sin `automation:approve`; prohibida la autoaprobación.
- El consentimiento remoto solo lo otorga el agente del equipo.
- Jobs firmados con Ed25519, HTTPS obligatorio en el agente (0.3.0) y NGINX TLS en producción.
- **Cambios incompatibles:** reenrolar agentes; configurar `JOB_SIGNING_PRIVATE_KEY` y `TLS_CERT_DIR`.

### Added — Etapa 5 (Automation Engine — PowerShell 7, Policy & Approval Engine) — 2026-12-03
- Creada migración Alembic `0005_stage5_automation_rls` con tablas `automation_scripts`, `automation_jobs` y `automation_job_runs`, FK compuesta `(device_id, tenant_id)` y políticas PostgreSQL RLS fail-closed para `rmm_app`.
- Implementado módulo `rmm_core/modules/automation/` con permisos RBAC (`automation:read`, `automation:write`, `automation:approve`), Script Library con SHA-256, validación de parámetros por esquema, Job Dispatcher individual/masivo con `max_concurrency`, tareas programadas (`promote_due_scheduled_jobs` en Celery Beat), Policy & Approval Engine (`awaiting_approval` obligatorio para riesgo `high`/`critical` o > 5 equipos), cancelación, auditoría y protocolo Ed25519 para agentes (`/api/v1/agent/jobs/poll` y `/result`).
- Implementado ejecutor controlado en el agente Go (`agent/internal/executor/`): verificación SHA-256 obligatoria antes de ejecutar, `pwsh`/`sh` con timeout estricto, parámetros vía variables aisladas `RMM_PARAM_*` y salida acotada.
- Añadida pestaña **Automatización** en Consola Web (`apps/web/`) con biblioteca de scripts, despacho de tareas, aprobaciones y cancelación.
- Verificación completa: `pytest` 14/14 (5 suites RLS live en PostgreSQL 16), `go test -race ./...` en 5 paquetes + `endpoint-agent.exe` (`6.0 MB`), `next build` y Playwright E2E regresión.

### Added — Etapa 4 (Acceso Remoto — Integración desacoplada con MeshCentral) — 2026-12-03
- Creada migración Alembic `0004_stage4_remote_access_rls` con tablas `remote_access_policies` y `remote_sessions`, FK compuesta `(device_id, tenant_id)` y políticas PostgreSQL RLS fail-closed para `rmm_app`.
- Implementado puerto `RemoteAccessProvider` y adaptador `MeshCentralAdapter` (`apps/api/src/rmm_core/modules/integrations/meshcentral_adapter.py`) generando URLs firmadas HMAC-SHA256 de vida corta hacia el gateway MeshCentral (ADR-0006).
- Implementado módulo `rmm_core/modules/remote_access/` con permisos RBAC (`remote:connect`, `remote:manage`, `remote:policy_write`), políticas de consentimiento y acceso desatendido por tenant, bloqueo de dispositivos revocados, revocación inmediata de sesiones y auditoría integral.
- Añadida configuración declarativa `infrastructure/meshcentral/config.json` y servicio opcional `meshcentral` en `docker-compose.yml` bajo `profiles: ["remote"]`.
- Añadida pestaña **Acceso Remoto** en Consola Web (`apps/web/`) con políticas del tenant, lanzamiento de sesiones (`desktop`, `terminal`, `files`), aprobación de consentimiento y revocación.
- Verificación completa: `pytest` 12/12 (incluyendo 4 suites RLS live en PostgreSQL 16), `next build` y Playwright E2E regresión.

### Added — Etapa 3 (Inventario, Monitoreo y Alertas + Zabbix Agent 2) — 2026-12-03
- Creada migración Alembic `0003_stage3_monitoring_rls` con tablas `device_inventories`, `device_metrics` y `alerts`, constraint `uq_devices_id_tenant_id`, FKs compuestas `(device_id, tenant_id)` y políticas PostgreSQL RLS fail-closed para `rmm_app`.
- Implementado puerto de dominio `MonitoringProvider` y adaptador `ZabbixAgent2Adapter` (`apps/api/src/rmm_core/modules/integrations/`) conforme a ADR-0006 sin código AGPLv3 embebido.
- Implementado módulo `rmm_core/modules/monitoring/`: ingesta firmada Ed25519 (`/api/v1/agent/inventory`, `/api/v1/agent/metrics`), evaluación automática de umbrales CPU/RAM/Disco con creación/actualización/auto-resolución de alertas, detección de equipos críticos (`/api/v1/monitoring/critical-devices`) y reconocimiento/resolución auditados (`/api/v1/alerts/{id}/acknowledge|resolve`).
- Extendido el agente Go (`agent/internal/telemetry/`) con recolección de inventario base, sonda externa desacoplada a `zabbix_agent2 -t` (cero fusión de código) y envío firmado Ed25519 en cada ciclo.
- Añadida pestaña **Monitoreo y Alertas** en Consola Web (`apps/web/`) con equipos con recursos críticos y gestión de alertas.
- Verificación completa: `pytest` 10/10 (incluyendo 3 suites RLS en vivo en PostgreSQL 16), `go test -race ./...` en 4 paquetes + build `endpoint-agent.exe` (`5.9 MB`), E2E en vivo Go→NGINX→API→PG16 y Playwright E2E regresión.

### Added — Etapa 2 (Endpoint Agent — Go + Windows) — 2026-12-03
- Creada migración Alembic `0002_stage2_devices_rls` con tablas `enrollment_tokens` y `devices`, FKs compuestas `(site_id, tenant_id)` / `(department_id, tenant_id)` y políticas PostgreSQL RLS fail-closed para `rmm_app`.
- Implementado módulo `rmm_core/modules/devices/` con permisos RBAC (`devices:read`, `devices:enroll`, `devices:update`, `devices:revoke`), emisión/revocación de tokens de enrolamiento, protocolo criptográfico Ed25519 (`/api/v1/agent/enroll`, `/api/v1/agent/heartbeat`), protección anti-replay atómica en Redis (`nonce` + ventana ±60s), revocación inmediata (`401 DEVICE_REVOKED`) y tarea periódica Celery Beat `mark_stale_devices_offline`.
- Desarrollado agente supervisor brand-agnostic en Go (`agent/`): identidad criptográfica Ed25519 persistida (`0600`), cliente TLS saliente, supervisor de servicios externos independientes (`MeshAgent`, `Zabbix Agent 2`, sin fusión de código según ADR-0005), CLI/loop con backoff exponencial y definición instalador Windows WiX v5 MSI (`agent/installers/windows-msi/Product.wxs`) con desinstalación legítima.
- Añadida pestaña **Dispositivos** en Consola Web (`apps/web/`) para generar tokens de enrolamiento, consultar estado `online`/`offline`/`revoked` y revocar dispositivos.
- Verificación completa: `pytest` 8/8 (incluyendo RLS live de `devices` en PostgreSQL 16), `go test -race ./...` PASS, compilación cruzada `windows/amd64` (`endpoint-agent.exe` 5.9 MB) y prueba E2E en vivo del binario Go contra NGINX + API + PostgreSQL 16.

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
