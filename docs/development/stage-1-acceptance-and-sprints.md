# Plan de Sprints y Criterios de Aceptación — Etapa 1 (Core y Multi-Tenancy)

- **Estado:** Preparado en Etapa 0 (pendiente aprobación explícita del usuario para iniciar Etapa 1)
- **Última actualización:** 2026-12-03

---

## 1. Objetivo y Alcance de la Etapa 1

**Objetivo:** Construir y verificar la primera versión funcional, segura y desplegable de **SOFIA DATA CORE**, **SOFIA DATA API** y **SOFIA DATA CONSOLE** con aislamiento multi-tenant real, RBAC, MFA, auditoría inmutable y CI base.

**Dentro de alcance:**
- Inicialización de Git, monorepo base (`apps/api`, `apps/web`, `services/automation-worker`, `services/scheduler`, `infrastructure/`, `tests/`), `.env.example` y Docker Compose reproducible.
- Base de datos PostgreSQL 16 + roles (`rmm_migrator` / `rmm_app`), Alembic y tablas de Etapa 1 (`tenants`, `sites`, `departments`, `users`, `roles`, `permissions`, `role_permissions`, `user_memberships`, `user_sessions`, `user_mfa_methods`, `audit_logs`) con RLS habilitado.
- Autenticación completa (Argon2id, JWT 15 min, Refresh Token rotatorio con familias, revocación inmediata, MFA TOTP obligatorio para roles privilegiados).
- Gestión de empresas (`Tenants`), sucursales (`Sites`), departamentos (`Departments`), usuarios, roles y permisos con autorización estricta en backend.
- Auditoría inmutable (`audit_logs`) y consulta filtrable en API y Consola.
- Consola empresarial inicial en Next.js + shadcn/ui + Design System brand-agnostic (login, MFA, selector de tenant, dashboard inicial, gestión de empresas/sitios/departamentos/usuarios/auditoría).
- Pipeline CI inicial en GitHub Actions (lint, type-check, unit, integration con RLS, security scanning).

**Fuera de alcance (reservado para Etapas 2–8):**
- Agente endpoint en Go, enrolamiento, heartbeats, MSI (Etapa 2).
- Inventario HW/SW, Zabbix Agent 2, métricas y alertas (Etapa 3).
- MeshCentral y acceso remoto (Etapa 4).
- Automation Engine completo, PowerShell 7, WinGet, Parches, Wazuh (Etapas 5–8).

---

## 2. Prerequisitos Técnicos Detectados en Entorno Local

Antes de ejecutar el Sprint 1.1 en esta máquina local se requiere resolver (o confirmar ejecución en servidor/VM remota):
1. **Inicializar repositorio Git** (`git init`) y configurar `.gitignore` y rama principal `main`.
2. **Instalar Docker Desktop / Docker Engine + Compose v2** (no detectado en la inspección local; requerido para PostgreSQL 16, Redis 7.4 y pruebas de integración RLS).
3. **Actualizar Python local de `3.10.0` a `3.12+ LTS`** (y opcionalmente instalar `uv`) para evitar EOL inminente y mantener paridad con contenedores y CI.

---

## 3. Desglose Sugerido de Sprints (Etapa 1)

| Sprint | Foco | Entregables Verificables |
| :---: | :--- | :--- |
| **S1.1** | Fundación del Monorepo, Infra y DB/RLS | `git init`, `docker-compose.yml` (PG 16, Redis 7.4, NGINX), `apps/api` base, roles SQL `rmm_migrator`/`rmm_app`, migración Alembic inicial + políticas RLS + health endpoints + CI inicial. |
| **S1.2** | Identity, Sesiones, MFA y RBAC | Dominios `identity`, `users`, `roles`, `permissions`; Argon2id, JWT + refresh rotation, TOTP MFA, rate limiting Redis, seed de roles/permisos base y pruebas unitarias/integración. |
| **S1.3** | Multi-Tenancy Completo y Auditoría | Dominios `tenants`, `organizations`, `sites`, `departments`, `audit`; FKs compuestas, RLS verificado con pruebas negativas cross-tenant (`tests/security/`), `audit_logs` inmutable y OpenAPI v1 completo. |
| **S1.4** | SOFIA DATA CONSOLE Base, E2E y Cierre | `apps/web` (Next.js + Tailwind + shadcn/ui + Design System brand-agnostic), pantallas de login/MFA, selector de tenant, dashboard inicial, CRUD empresas/sitios/departamentos/usuarios, visor de auditoría, suite **Playwright E2E** e Informe de Cierre de Etapa 1. |

---

## 4. Criterios de Aceptación Obligatorios de la Etapa 1

La Etapa 1 solo podrá declararse `COMPLETED` cuando **todos** los siguientes criterios sean verificados con evidencia real:

1. **Login y MFA funcionales:** Autenticación con email/password (Argon2id), rotación de refresh tokens, revocación de sesión y MFA TOTP operativo y obligatorio para `platform_superadmin`, `platform_operator` y `tenant_admin`.
2. **Gestión multiempresa completa:** Creación y administración de empresas (`tenants`), sucursales (`sites`), departamentos (`departments`) y usuarios con roles asignados.
3. **Aislamiento multi-tenant comprobado:** Pruebas automatizadas en `tests/security/` demuestran 0 fugas entre Tenant A y Tenant B tanto a nivel de API (manipulando `X-Tenant-ID` e IDs de recursos ajenos) como a nivel de motor PostgreSQL RLS (fail-closed sin contexto).
4. **Autorización backend estricta:** Ningún endpoint confía en el frontend ni en el `tenant_id` recibido sin verificación de `user_memberships` y permisos RBAC; intentos de escalada de privilegios rechazados y auditados.
5. **Auditoría inmutable operativa:** Todas las mutaciones, accesos denegados y eventos de autenticación se registran en `audit_logs`; el rol `rmm_app` no puede modificar ni eliminar registros históricos.
6. **Consola empresarial funcional y brand-agnostic:** Interfaz Next.js responsive con estados de carga/error/vacío, identidad visual cargada desde configuración desacoplada y flujos validados mediante **Playwright E2E**.
7. **Calidad y DevSecOps en verde:** Lint (`ruff`, `eslint`), type-checking (`mypy`, `tsc`), unit tests, integration tests, security tests y escaneos (`bandit`, `gitleaks`, `pip-audit`, `trivy`) ejecutados y documentados en `docs/TESTING.md`.
8. **Documentación al día:** `PROJECT_STATUS.md`, `CHANGELOG.md`, `TESTING.md`, `KNOWN_ISSUES.md` e Informe de Cierre de Etapa 1 completos.
