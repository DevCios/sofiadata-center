# Estructura del Monorepo y Matriz Tecnológica — SOFIA DATA

- **Estado:** Propuesta de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Referencia:** [ADR-0001](../adr/ADR-0001-modular-monolith-and-monorepo.md), [ADR-0002](../adr/ADR-0002-brand-agnostic-architecture.md)

---

## 1. Estructura Definitiva Propuesta del Monorepo

Esta estructura alinea el diseño inicial propuesto con las mejores prácticas de empaquetado de Python (`src/` layout), Next.js, Go y Docker Compose, evitando dependencias circulares y problemas de `PYTHONPATH` entre `apps/api`, `modules/` y `services/`:

```text
sofiadata-center/                     # Raíz del repositorio (nombre del repo, no acoplado en código)
├── .agents/                          # Skills y personalizaciones de Antigravity
│   └── skills/
│       └── sofia-data-engineering/
├── .github/                          # Workflows de CI/CD (GitHub Actions) y plantillas PR
│   └── workflows/
│       ├── ci-backend.yml
│       ├── ci-frontend.yml
│       ├── ci-agent.yml
│       └── ci-security.yml
├── apps/
│   ├── web/                          # Console Frontend (Next.js + React + TypeScript)
│   │   ├── src/
│   │   │   ├── app/                  # App Router (rutas y layouts)
│   │   │   ├── components/           # Design System + shadcn/ui + layout
│   │   │   ├── features/             # Módulos funcionales (tenants, users, devices, audit...)
│   │   │   ├── lib/                  # Cliente API tipado, auth, branding tokens, utilidades
│   │   │   └── types/                # Tipos compartidos / generados desde OpenAPI
│   │   ├── tests/                    # Unit/Component tests
│   │   ├── Dockerfile
│   │   └── package.json
│   └── api/                          # Core Backend (Monolito Modular FastAPI)
│       ├── alembic/                  # Migraciones SQLAlchemy/Alembic versionadas
│       ├── src/
│       │   └── rmm_core/             # Paquete interno brand-agnostic
│       │       ├── main.py           # Entrypoint FastAPI + middleware + exception handlers
│       │       ├── config.py         # Configuración tipada (Pydantic Settings)
│       │       ├── shared/           # DB session, RLS context, logging JSON, paginación, errores
│       │       └── modules/          # 20 dominios del Monolito Modular (límites estrictos)
│       │           ├── identity/
│       │           ├── tenants/
│       │           ├── organizations/
│       │           ├── sites/
│       │           ├── departments/
│       │           ├── users/
│       │           ├── roles/
│       │           ├── permissions/
│       │           ├── devices/
│       │           ├── agents/
│       │           ├── inventory/
│       │           ├── monitoring/
│       │           ├── alerts/
│       │           ├── remote_access/
│       │           ├── automation/
│       │           ├── jobs/
│       │           ├── policies/
│       │           ├── audit/
│       │           ├── integrations/
│       │           └── reporting/
│       ├── Dockerfile
│       └── pyproject.toml
├── services/                         # Entrypoints ligeros de workers y puentes de integración
│   ├── automation-worker/            # Bootstrap de Celery Worker (importa rmm_core)
│   ├── scheduler/                    # Bootstrap de Celery Beat (importa rmm_core)
│   ├── monitoring-bridge/            # Adaptador Zabbix Agent 2 / Server (Etapa 3)
│   └── meshcentral-bridge/           # Adaptador MeshCentral (Etapa 4)
├── agent/                            # Endpoint Agent independiente en Go (Etapa 2+)
│   ├── cmd/
│   │   └── rmm-agent/                # Binario principal (servicio Windows / CLI)
│   ├── internal/
│   │   ├── identity/                 # Enrolamiento y claves criptográficas Ed25519
│   │   ├── transport/                # HTTPS/TLS + WebSocket + firma anti-replay
│   │   ├── heartbeat/                # Ciclo de vida de heartbeats
│   │   ├── inventory/                # Recolección HW/SW
│   │   ├── jobs/                     # Ejecución controlada con timeouts
│   │   ├── supervisor/               # Supervisión de MeshAgent y Zabbix Agent 2
│   │   ├── updater/                  # Actualizaciones firmadas con rollback
│   │   └── config/                   # Configuración local brand-agnostic
│   ├── installers/
│   │   └── windows-msi/              # Definición WiX MSI (Etapa 2)
│   └── go.mod
├── config/
│   └── branding/                     # Configuración visual desacoplada (nombre, logo, colores)
│       └── default.brand.json
├── infrastructure/
│   ├── docker/                       # Dockerfiles auxiliares y scripts de entrypoint
│   ├── nginx/                        # Configuración reverse proxy TLS, cabeceras y rate limit
│   ├── postgres/                     # Scripts init (roles sin BYPASSRLS, extensiones)
│   ├── redis/                        # Configuración endurecida de Redis
│   ├── meshcentral/                  # Configuración MeshCentral (Etapa 4)
│   └── zabbix/                       # Configuración Zabbix (Etapa 3)
├── tests/                            # Suites transversales del monorepo
│   ├── unit/                         # Tests unitarios backend/shared
│   ├── integration/                  # API + PostgreSQL (RLS) + Redis + Celery
│   ├── e2e/                          # Playwright contra Console + API reales
│   └── security/                     # Pruebas negativas RBAC, cross-tenant IDOR, revocación
├── docs/                             # Documentación viva, arquitectura, ADRs y runbooks
│   ├── architecture/
│   ├── adr/
│   ├── api/
│   ├── security/
│   ├── development/
│   ├── deployment/
│   ├── operations/
│   └── testing/
├── docker-compose.yml                # Stack base de desarrollo y staging
├── docker-compose.prod.yml           # Overrides endurecidos de producción
├── .env.example                      # Plantilla de variables sin secretos reales
├── .gitignore
└── README.md
```

### Decisión Clave de Organización (Análisis de Arquitectura)

En el diseño preliminar se sugería `modules/` en la raíz separado de `apps/api/`. Como decisión de arquitectura ([ADR-0001](../adr/ADR-0001-modular-monolith-and-monorepo.md)), los 20 dominios viven bajo `apps/api/src/rmm_core/modules/` para:
1. Garantizar un paquete Python estándar instalable (`rmm-core`) reutilizable tanto por la API FastAPI como por `services/automation-worker` y `services/scheduler` sin hacks de `sys.path`.
2. Permitir reglas automáticas de import-linting (`import-linter` / Ruff) que prohíban dependencias circulares entre módulos.
3. Mantener el nombre del paquete completamente **brand-agnostic** (`rmm_core`).

Los directorios `apps/`, `services/`, `agent/`, `infrastructure/` y `tests/` **se crearán progresivamente a partir de la Etapa 1** (solo los módulos correspondientes a cada etapa, evitando carpetas vacías innecesarias).

---

## 2. Matriz de Tecnologías y Versiones Recomendadas

Todas las imágenes y runtimes se fijarán a versiones explícitas (prohibido `latest` en producción):

| Categoría | Tecnología | Versión Recomendada | Notas y Estado Local Observado |
| :--- | :--- | :--- | :--- |
| **Frontend Runtime** | Node.js | `22 LTS` o `24 LTS` (pin `24.15.x-alpine` en Docker) | Local: `v24.15.0` / `npm 11.12.1` (compatible). |
| **Frontend Framework** | Next.js + React + TypeScript | Next.js `15.x`, React `19.x`, TypeScript `5.7+` | App Router, `strict: true`, salida `standalone` para Docker. |
| **Frontend UI & Data** | Tailwind CSS, shadcn/ui, TanStack Query, RHF, Zod, Recharts, Lucide | Tailwind `4.x` (o `3.4.x` según compatibilidad shadcn/ui al iniciar Etapa 1), TanStack Query `5.x`, Zod `3.x` | Design tokens brand-agnostic en CSS variables. |
| **Backend Runtime** | Python | **`3.12 LTS`** (recomendado en Docker/CI y dev) | **Alerta:** Local detectado `Python 3.10.0` (EOL octubre 2026). Actualizar entorno local a 3.12+ antes de Etapa 1. |
| **Backend Framework** | FastAPI + Pydantic + Uvicorn/Gunicorn | FastAPI `0.115+`, Pydantic `2.10+`, Uvicorn `0.34+` | Empaquetado reproducible con `uv` (lockfile `uv.lock`). |
| **ORM y Migraciones** | SQLAlchemy + Alembic + psycopg | SQLAlchemy `2.0.x`, Alembic `1.14+`, `psycopg[binary]` `3.2+` (o `asyncpg`) | Estilo declarativo 2.0 (`Mapped`), pool acotado. |
| **Base de Datos** | PostgreSQL | **`16 LTS`** (imagen `postgres:16.x-alpine` fijada) | RLS nativo, índices GIN/BTREE, UUIDs, JSONB. |
| **Cache y Broker** | Redis | **`7.4.x`** (imagen `redis:7.4.x-alpine` fijada) | Cache con TTL, broker Celery, rate limiting. |
| **Workers / Scheduler** | Celery + Celery Beat | Celery `5.4+` | Tareas idempotentes, retries con backoff, DLQ explícita. |
| **Endpoint Agent** | Go | **`1.24+`** (Etapa 2) | **Alerta:** No instalado localmente todavía (requerido en Etapa 2). |
| **Reverse Proxy** | NGINX | **`1.27.x-alpine`** fijado | TLS 1.2/1.3, headers de seguridad, rate limiting perimetral. |
| **Contenedores** | Docker + Docker Compose v2 | Docker Engine `27+`, Compose `2.29+` | **Alerta:** No instalado localmente todavía (requerido desde Etapa 1). |
| **SO Servidor** | Ubuntu Server LTS | `24.04 LTS` | Hardening CIS, unattended security upgrades, firewall UFW. |
| **Calidad & Seguridad** | Ruff, Mypy/Pyright, ESLint, Prettier, pytest, Playwright, golangci-lint, Bandit, pip-audit, Trivy, Gitleaks, Semgrep | Versiones fijadas en lockfiles / workflows | Integrados progresivamente desde Etapa 1 en GitHub Actions. |
