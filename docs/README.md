# Documentación Técnica — SOFIA DATA

Bienvenido al índice maestro de documentación de **SOFIA DATA**, plataforma empresarial de Remote Monitoring and Management (RMM) diseñada bajo el estándar de ingeniería `sofia-data-engineering`.

> **Nota Brand-Agnostic ([ADR-0002](./adr/ADR-0002-brand-agnostic-architecture.md)):** En la documentación comercial y de producto se utiliza el nombre **SOFIA DATA**. En el código fuente, esquemas de base de datos, paquetes, servicios y protocolos se emplean identificadores técnicos neutrales (`rmm_core`, `rmm-agent`, `X-Tenant-ID`, etc.) para mantener independencia total de marca.

---

## Documentos de Control del Proyecto (Consulta Obligatoria por Sesión)

- [PROJECT_STATUS.md](./PROJECT_STATUS.md) — **Leer primero en cada sesión:** estado oficial de la etapa activa, sprints, bloqueos y próximos pasos.
- [ROADMAP.md](./ROADMAP.md) — Roadmap oficial de Etapas 0 a 8 y objetivo del piloto de ~100 dispositivos.
- [CHANGELOG.md](./CHANGELOG.md) — Historial cronológico de cambios y entregas verificadas.
- [KNOWN_ISSUES.md](./KNOWN_ISSUES.md) — Problemas detectados, limitaciones conocidas, riesgos abiertos e integraciones pendientes declaradas.
- [SECURITY.md](./SECURITY.md) — Modelo de seguridad multi-tenant, RBAC, MFA, RLS y controles del agente.
- [TESTING.md](./TESTING.md) — Estrategia QA de 5 niveles y suites obligatorias.
- [DEPLOYMENT.md](./DEPLOYMENT.md) — Infraestructura, Docker Compose, NGINX, secretos y migraciones.

---

## Documentación por Área

### Arquitectura (`docs/architecture/`)
- [system-architecture.md](./architecture/system-architecture.md) — Arquitectura general (Monolito Modular + Agente Go independiente + 20 dominios + flujos).
- [monorepo-structure.md](./architecture/monorepo-structure.md) — Estructura definitiva del monorepo y matriz de versiones tecnológicas.
- [data-model.md](./architecture/data-model.md) — Modelo relacional PostgreSQL 16, FKs compuestas y políticas RLS.
- [dependencies-and-licenses.md](./architecture/dependencies-and-licenses.md) — Auditoría de dependencias, licencias (incluyendo AGPLv3/GPL/RSAL) y mitigaciones.

### Decisiones Arquitectónicas (`docs/adr/`)
- [ADR-0001](./adr/ADR-0001-modular-monolith-and-monorepo.md) — Monolito Modular y Estructura de Monorepo.
- [ADR-0002](./adr/ADR-0002-brand-agnostic-architecture.md) — Arquitectura Brand-Agnostic (Independencia de Marca).
- [ADR-0003](./adr/ADR-0003-multi-tenancy-and-postgresql-rls.md) — Estrategia Multi-Tenant con PostgreSQL Row-Level Security (RLS).
- [ADR-0004](./adr/ADR-0004-authentication-rbac-and-mfa.md) — Autenticación, Gestión de Sesiones, RBAC y MFA Obligatorio.
- [ADR-0005](./adr/ADR-0005-endpoint-agent-supervisor-isolation.md) — Agente Supervisor en Go sin Fusión de MeshAgent ni Zabbix Agent 2.
- [ADR-0006](./adr/ADR-0006-rmm-integrations-adapter-pattern.md) — Patrón de Adaptadores Desacoplados para Integraciones RMM y Seguridad Futura.

### Contratos, Seguridad, Desarrollo, Despliegue, Operación y QA
- [api/api-contracts-v1.md](./api/api-contracts-v1.md) — Contratos REST `/api/v1` (Etapa 1 y referencia preliminar de Etapa 2).
- [security/threat-model-and-rls.md](./security/threat-model-and-rls.md) — Modelo de amenazas STRIDE y especificación técnica de RLS.
- [development/stage-1-acceptance-and-sprints.md](./development/stage-1-acceptance-and-sprints.md) — Sprints S1.1–S1.4 y criterios de aceptación de la Etapa 1.
- [deployment/ci-cd-and-environments.md](./deployment/ci-cd-and-environments.md) — Estrategia Git, CI/CD de 12 etapas en GitHub Actions y entornos.
- [operations/backup-dr-and-observability.md](./operations/backup-dr-and-observability.md) — Backups, RPO/RTO y hoja de ruta SRE/observabilidad.
- [testing/pilot-100-validation-plan.md](./testing/pilot-100-validation-plan.md) — Plan cuantitativo de validación del piloto de ~100 dispositivos.
