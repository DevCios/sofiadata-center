# Informe de Cierre — Etapa 5: Automation Engine

- **Fecha de cierre:** 2026-12-04
- **Estado:** `COMPLETED` (cierre aprobado explícitamente por el usuario el 2026-12-04)
- **Commits principales:** `4bc1f10` (implementación), `5e5be13` (ADR-0007), `00c6124` (hallazgos altos), `a0e1d98` (hallazgos menores), `c5b4d3f` (lint de la consola)

## 1. Resumen Ejecutivo

La Etapa 5 entrega el motor de automatización propio de SOFIA DATA: biblioteca de scripts con
SHA-256, despacho de jobs individuales y masivos con concurrencia, programación con Celery Beat,
motor de políticas y aprobaciones, historial de ejecuciones y ejecutor controlado en el agente Go
(PowerShell 7 / `sh`). Tras la revisión del 2026-12-04 se corrigieron 4 hallazgos críticos,
5 altos y 3 menores antes del cierre.

## 2. Criterios de Aceptación Verificados

| Criterio | Estado | Evidencia / Prueba |
| :--- | :--- | :--- |
| Script Library con integridad SHA-256 | Cumplido | `pytest tests/unit`; el agente rechaza scripts con hash distinto (`go test ./internal/executor`) |
| Jobs individuales/masivos, concurrencia y programación | Cumplido | `pytest tests/unit`; tarea `promote_due_scheduled_jobs` registrada en Celery Beat |
| Aprobación obligatoria y prohibición de autoaprobación | Cumplido | `pytest tests/unit`; verificado en navegador con usuario de prueba (2026-12-04) |
| Jobs firmados Ed25519 y verificados por el agente | Cumplido | `go test ./...` (`VerifySignedJob`) y `pytest tests/unit` |
| Un resultado por ejecución y expiración de ejecuciones colgadas | Cumplido | `tests/unit/test_hardening.py`; tarea `expire-stale-job-runs` registrada |
| Aislamiento multiempresa (RLS) de las tablas de automatización | Cumplido | RLS live 5/5 contra PostgreSQL 16 (`rmm_app` sin `BYPASSRLS`) |
| Restricción por sucursal en jobs y dispositivos | Cumplido | `tests/unit/test_hardening.py` |
| MFA obligatorio y códigos TOTP de un solo uso | Cumplido | `tests/unit/test_security_and_auth.py` |
| Heartbeat del agente independiente de jobs largos | Cumplido (unitario) | `go test ./internal/service`; sin prueba en Windows real |
| Consola de automatización | Cumplido | `tsc --noEmit`, `npm run lint` y `next build` |

## 3. Entregables y Documentación Actualizada

- Código: módulo `apps/api/src/rmm_core/modules/automation/`, `devices/scope.py`, `shared/http.py`,
  `shared/job_signing.py`, ejecutor `agent/internal/executor/`, ciclo del agente
  `agent/internal/service/runner.go` y pestaña Automatización en `apps/web/`.
- Migración: `0005_stage5_automation_rls`.
- ADR: [ADR-0007](../adr/ADR-0007-mfa-approval-consent-and-signed-jobs.md) (estado: **Propuesto**).
- Documentos: `PROJECT_STATUS.md`, `CHANGELOG.md`, `ROADMAP.md`, `KNOWN_ISSUES.md`.

## 4. Resultados de QA y Seguridad

- Backend: `pytest tests/unit` 15/15, RLS live 5/5, `ruff`, `mypy` (76 archivos) y `bandit -ll` sin hallazgos.
- Agente: `go vet`, `go test ./...` y build `windows/amd64`.
- Consola: `npm run lint`, `tsc --noEmit` y `next build` (con `npm ci`).
- Infraestructura: `nginx -t` (dev y prod); stack Docker local `ready`.

## 5. Pendientes Declarados y Riesgos Residuales

- ADR-0007 sigue **Propuesto**: falta su aprobación formal.
- No verificado en Windows real: diálogo de consentimiento (`WTSSendMessageW`) ni un job largo con heartbeat simultáneo.
- No re-ejecutados tras las correcciones del 2026-12-04: Playwright E2E y `go test -race`.
- No verificado: resultado del CI de GitHub para los commits del 2026-12-04.
- Cambio incompatible: los agentes deben reenrolarse; producción requiere `JOB_SIGNING_PRIVATE_KEY`,
  `TLS_CERT_DIR`, `JWT_SECRET_KEY` propio, `MFA_ENCRYPTION_KEY` válida y `COOKIE_SECURE=true`.
- El agente recibe una ejecución por ciclo de sondeo (≈ 30 s); equipos con muchos jobs en cola tardan más.

## 6. Aprobación

Cierre aprobado por el usuario el 2026-12-04. La Etapa 6 (Software y Patch Management) **no se
inicia** hasta recibir su autorización explícita.
