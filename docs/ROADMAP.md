# Roadmap Oficial de Desarrollo — SOFIA DATA

- **Versión:** 2.0 (Etapa 0)
- **Última actualización:** 2026-12-04
- **Objetivo de Validación Inicial:** Piloto comercial y técnico con **~100 dispositivos** distribuidos entre múltiples empresas.

---

## Política de Avance

Cada etapa se desarrolla en sprints incrementales y concluye con pruebas verificadas, actualización documental e **Informe de Cierre**. **No se avanza automáticamente de etapa sin aprobación explícita del usuario.**

---

## Etapas Oficiales (0 a 8)

### Etapa 0 — Arquitectura y preparación (`COMPLETED`)
- **Objetivo:** Inspeccionar repositorio, definir arquitectura definitiva, ADRs, modelo de datos, contratos API, seguridad multi-tenant, licencias, monorepo, QA y criterios de Etapa 1.
- **Entregables:** Documentación fundacional en `docs/` y `ADR-0001`..`ADR-0006` (aceptados el 2026-12-03).

### Etapa 1 — Core y Multi-Tenancy (`COMPLETED`)
- **Objetivo:** Plataforma central operativa (Core API + PostgreSQL RLS + Redis + Console Web inicial).
- **Alcance:** Autenticación, MFA, sesiones revocables, Tenants, Sites, Departments, Users, Roles, Permissions, Auditoría inmutable, migraciones Alembic, Dashboard inicial y CI/CD base.
- **Criterios de aceptación detallados:** [stage-1-acceptance-and-sprints.md](./development/stage-1-acceptance-and-sprints.md).

### Etapa 2 — Endpoint Agent (`COMPLETED`)
- **Objetivo:** Conectar equipos Windows de forma segura detrás de NAT sin exponer RDP/WinRM/SSH.
- **Alcance:** Agente supervisor Go, servicio Windows, identidad Ed25519, enrolamiento con token de un solo uso, heartbeat con protección anti-replay, registro de dispositivos, detección online/offline, revocación inmediata e instalador MSI inicial firmado.

### Etapa 3 — Inventario y Monitoreo (`COMPLETED`)
- **Objetivo:** Monitoreo centralizado e inventario de activos.
- **Alcance:** Inventario HW/SW, CPU/RAM/Disco/Red, procesos, servicios, eventos Windows, historial de métricas, alertas base e integración desacoplada con **Zabbix Agent 2** (supervisado sin fusionar código).

### Etapa 4 — Remote Access (`COMPLETED`)
- **Objetivo:** Soporte remoto seguro y auditado detrás de NAT.
- **Alcance:** Integración desacoplada con **MeshCentral** / **MeshAgent** vía adaptador (`meshcentral-bridge`): escritorio remoto, terminal, transferencia de archivos, gestión de sesiones, permisos RBAC, consentimiento y auditoría.

### Etapa 5 — Automation Engine (`COMPLETED`)
- **Objetivo:** Motor propio de automatización controlada.
- **Alcance:** Script Library, Task Manager, Job Dispatcher, Scheduler (Celery Beat), Policy Engine, Approval Engine, Execution History, **PowerShell 7** controlado, ejecución individual/masiva, idempotencia, timeouts, cancelación y auditoría.
- **Cierre:** aprobado el 2026-12-04 — [informe de cierre](./development/stage-5-closure-report.md).

### Etapa 6 — Software y Patch Management (`COMPLETED`, con pendientes en Windows real)
- **Objetivo:** Gestión centralizada de aplicaciones y actualizaciones.
- **Alcance:** Catálogo de aplicaciones, **WinGet** (instalar/actualizar/desinstalar), Windows Update, aprobación de parches, despliegue por grupos/sitios, reinicios programados y verificación posterior.
- **Plan:** [stage-6-plan.md](./development/stage-6-plan.md) · [ADR-0008](./adr/ADR-0008-software-and-patch-actions.md).

### Etapa 7 — Gestión Avanzada (`IN_PROGRESS` — [plan](./development/stage-7-plan.md))
- **Objetivo:** Evolución hacia RMM avanzado e infraestructura heterogénea.
- **Alcance:** Políticas avanzadas, Network Monitoring (SNMP para routers/switches/impresoras), integración de Service Desk/Tickets y SLA, Reporting avanzado, ciclo de vida de activos y automatización complementaria Linux/servidores (**Ansible**).

### Etapa 8 — SOFIA DATA SECURITY (`PENDING`)
- **Objetivo:** Evolución hacia ecosistema RMM + Ciberseguridad sin reconstruir el Core ni desarrollar antivirus propio.
- **Alcance:** Integración desacoplada con **Wazuh** y **Microsoft Defender**, eventos de seguridad, detección de amenazas, gestión de incidentes, políticas de seguridad, respuesta controlada y auditoría.
