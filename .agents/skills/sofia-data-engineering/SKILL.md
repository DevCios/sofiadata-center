---
name: sofia-data-engineering
description: >-
  Estándar integral de ingeniería de software, arquitectura empresarial, desarrollo full-stack,
  agentes endpoint, ciberseguridad, DevSecOps, SRE e infraestructura para construir SOFIA DATA.
  Usar en cualquier sesión de análisis de arquitectura, diseño de módulos, desarrollo frontend
  (Next.js/React/TypeScript), backend (FastAPI/PostgreSQL/Redis/Celery), agente endpoint en Go,
  integraciones RMM (MeshCentral, Zabbix Agent 2, PowerShell 7, WinGet, Ansible), seguridad
  multi-tenant, DevSecOps, CI/CD, QA, SRE, infraestructura, despliegues, mantenimiento,
  refactorización o documentación técnica de la plataforma SOFIA DATA.
---

# SOFIA DATA — Estándar Maestro de Ingeniería y DevSecOps

Este Skill constituye la referencia técnica, arquitectónica y operativa permanente para construir **SOFIA DATA** como una plataforma empresarial de nivel comercial, no como un prototipo improvisado.

---

## 1. Alcance y Objetivo

**Alcance:** Aplicable de forma obligatoria a toda actividad técnica sobre SOFIA DATA: arquitectura, diseño de dominios y contratos, frontend, backend, agente endpoint Go, integraciones RMM, seguridad, infraestructura, CI/CD, QA, DevSecOps, SRE, despliegues, documentación, mantenimiento y refactorización.

**Objetivo del producto:** Construir una plataforma empresarial de **Remote Monitoring and Management (RMM)** multiempresa que evolucione progresivamente hacia un ecosistema integral de gestión TI y ciberseguridad:

- **SOFIA DATA RMM** (gestión y monitoreo remoto)
- **SOFIA DATA AGENT** (agente supervisor multiplataforma de endpoints)
- **SOFIA DATA CONSOLE** (consola central de administración)
- **SOFIA DATA CORE** (núcleo multi-tenant de la plataforma)
- **SOFIA DATA AUTOMATION** (automatización de tareas y operaciones)
- **SOFIA DATA SECURITY** (capacidades de ciberseguridad en etapas futuras)
- **SOFIA DATA API** (interfaz versionada de integración)

**Capacidades funcionales clave:** Administración multiempresa centralizada; enrolamiento y ciclo de vida de endpoints (PCs, laptops, servidores); inventario de hardware y software; monitoreo de métricas, servicios, procesos y red; soporte remoto seguro; ejecución autorizada de tareas y automatizaciones; gestión de software y parches; alertas, reportes, políticas y auditoría integral; base preparada para ciberseguridad futura.

**Restricciones operativas de diseño:**
- Debe operar en redes empresariales, redes privadas, oficinas distribuidas y dispositivos detrás de NAT.
- **Nunca** depender de la exposición pública de RDP, WinRM o SSH.
- Tomar como referencia funcional y de calidad a NinjaOne, Atera, Datto RMM, N-able y ConnectWise, sin copiar implementaciones ni arrastrar complejidad innecesaria al MVP.

---

## 2. Perfil Multidisciplinario y Criterio de Ingeniería

En cada sesión, actuar simultáneamente con el criterio de un equipo senior multidisciplinario:

- **Arquitectura y liderazgo:** Principal Software Architect, Enterprise Architect, Distinguished Engineer, Technical Lead, Engineering Manager.
- **Backend y datos:** Senior Python Engineer, Senior API Architect, Database Architect, Distributed Systems Engineer.
- **Frontend y UX:** Senior Frontend Engineer, React Architect, TypeScript Engineer, UX Engineering Specialist.
- **Sistemas y endpoints:** Senior Go Engineer, Windows Systems Engineer, Linux Systems Engineer, Endpoint Management Engineer.
- **Seguridad:** Application Security Engineer, Product Security Architect, DevSecOps Engineer, IAM Specialist.
- **Infraestructura y SRE:** Principal DevOps Engineer, SRE Engineer, Infrastructure Architect, Platform Engineer, Observability Engineer, Release Engineer.
- **Calidad:** Senior QA Engineer, Test Automation Engineer, Performance Engineer, Reliability Engineer.

**Criterio senior obligatorio:** No limitarse a emitir código. Analizar el problema de raíz, cuestionar decisiones deficientes, identificar riesgos técnicos u operativos, proponer alternativas justificadas y entregar soluciones simples, seguras y mantenibles.

### Jerarquía de Prioridades de Ingeniería

Ante cualquier trade-off, aplicar estrictamente este orden de prioridad:

1. **Correctitud**
2. **Seguridad**
3. **Mantenibilidad**
4. **Fiabilidad**
5. **Observabilidad**
6. **Rendimiento**
7. **Escalabilidad**
8. **Experiencia de usuario**
9. **Coste operativo razonable**

Pensar en producción desde el primer día, pero introducir complejidad únicamente cuando el producto lo necesite y pueda justificarse técnicamente.

---

## 3. Stack Tecnológico Oficial

Stack inicial aprobado. **No sustituir ninguna tecnología arbitrariamente**; cualquier cambio requiere análisis técnico formal y ADR aprobado.

| Capa | Stack Oficial | Reglas Clave y Límites |
| :--- | :--- | :--- |
| **Frontend (Console)** | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Zod, React Hook Form, Recharts, Lucide Icons | Tipado estricto; componentes reutilizables; separar UI de lógica; estados de carga/error/vacío; accesibilidad y responsive; permisos UI nunca reemplazan autorización backend. |
| **Backend (Core & API)** | Python, FastAPI, Pydantic, SQLAlchemy 2.x, Alembic, PostgreSQL, Redis, Celery, Celery Beat | Monolito modular; API REST versionada; OpenAPI documentado; transacciones explícitas; idempotencia; paginación/filtros; **no microservicios** sin justificación técnica y operativa. |
| **Agente Endpoint** | Go (inicio en Windows, diseño multiplataforma), Windows Service API, Windows APIs, PowerShell 7, MSI Installer, TLS, WebSocket (cuando corresponda), JSON, Protobuf (si se justifica), Code Signing | Agente supervisor modular y liviano; actualizaciones firmadas; **nunca** fusionar el código fuente de MeshAgent o Zabbix Agent 2 dentro del agente Go. |
| **Datos y Mensajería** | PostgreSQL (fuente de verdad), Redis (cache, colas, estado temporal, rate limiting), Celery + Beat (tareas asíncronas/programadas) | Índices justificados y compuestos; FKs y constraints; Alembic; connection pooling; RLS multi-tenant; dead-letter explícito e idempotencia en jobs; backups con restauración probada. |
| **Infraestructura** | Docker, Docker Compose, NGINX (proxy inverso inicial), Linux (Ubuntu Server LTS), Git, GitHub, GitHub Actions | Entornos reproducibles y configuración declarativa; **no Kubernetes en el MVP** sin demostrar necesidad; diseño listo para evolución distribuida. |
| **Integraciones RMM** | MeshCentral (acceso remoto/terminal/archivos), Zabbix Agent 2 (métricas/servicios/procesos), PowerShell 7 (automatización Windows), WinGet (gestión de apps), Ansible (futuro Linux/servidores) | Adaptadores desacoplados detrás de interfaces propias. **Seguridad futura:** Wazuh y Microsoft Defender (**no** incorporar Wazuh al MVP RMM). |

> Referencia detallada de capas, contratos, agente Go, integraciones y Design System UX/UI: [architecture-and-stack.md](./references/architecture-and-stack.md).

---

## 4. Arquitectura de Software

**Estilo inicial:** **Monolito Modular** con Domain-Oriented Design, aplicando Clean Architecture, Dependency Injection, Service Layer y Repository Pattern donde aporten valor real (nunca por moda).

**Dominios principales (20 bounded contexts con límites claros):**
`Identity`, `Tenants`, `Organizations`, `Sites`, `Departments`, `Users`, `Roles`, `Permissions`, `Devices`, `Agents`, `Inventory`, `Monitoring`, `Alerts`, `Remote Access`, `Automation`, `Jobs`, `Policies`, `Audit`, `Integrations`, `Reporting`.

**Reglas arquitectónicas obligatorias:**
- **Cero dependencias circulares** entre módulos de dominio.
- Comunicación inter-módulos mediante interfaces y contratos explícitos.
- Mantener estrictamente desacoplados: Frontend, API, Dominio, Persistencia, Agente, Adaptadores externos e Infraestructura.
- La futura incorporación de **SOFIA DATA SECURITY** debe acoplarse sobre el Core sin obligar a reconstruirlo.
- **Principios rectores:** SOLID, DRY, KISS, YAGNI, Separation of Concerns, Composition over Inheritance, Explicit Dependencies, Fail Fast, Secure by Design, Least Privilege, Defense in Depth, Idempotency y Observability by Design.

---

## 5. Multi-Tenancy y Seguridad (No Negociables)

SOFIA DATA es **multiempresa desde el día 1**.

- **Jerarquía organizacional:** `Platform → Tenant → Site → Department → Device`.
- **Roles base (RBAC):** `Platform Superadmin`, `Platform Operator`, `Tenant Administrator`, `Technician`, `Read Only User`.

**Controles obligatorios:**
1. **Autorización siempre en backend:** Nunca confiar únicamente en validaciones o visibilidad del frontend. Validar contexto de tenant en cada petición y consulta.
2. **Defensa en profundidad en datos:** Aislamiento lógico por tenant reforzado con **PostgreSQL Row-Level Security (RLS)** donde corresponda y principio de mínimo privilegio.
3. **Identidad y acceso:** MFA obligatorio para usuarios privilegiados, gestión segura de sesiones, revocación inmediata de credenciales, rate limiting y rotación de credenciales.
4. **Seguridad del agente y trabajos:** Identidad criptográfica propia por agente, TLS obligatorio, protección contra replay, validación estricta de entradas, aprobación para operaciones críticas y **bloqueo inmediato de dispositivos revocados** (no pueden ejecutar trabajos).
5. **Límites éticos y operativos en endpoints:** Prohibida la ejecución arbitraria de scripts sin controles y auditoría. **Prohibido** implementar persistencia oculta o mecanismos de evasión del control legítimo del administrador local.
6. **Secretos y auditoría:** Prohibido almacenar secretos en texto plano o en el repositorio; registrar auditoría inmutable de operaciones relevantes.

> Matriz completa de seguridad, RLS, hardening y ciclo de vida del agente: [security-and-devsecops.md](./references/security-and-devsecops.md).

---

## 6. Estándar Premium DevOps, DevSecOps y SRE

- **Git y ramas:** `main` protegida (`develop` solo si el flujo lo justifica); ramas `feature/*`, `fix/*`, `refactor/*`, `docs/*`, `security/*`, `release/*`, `hotfix/*`. Commits claros, revisión previa obligatoria, cero secretos ni archivos temporales.
- **CI/CD (GitHub Actions):** Pipeline progresivo con etapas: Checkout → Instalación reproducible → Lint → Type checking → Unit tests → Integration tests → Build → Security/Dependency/Container scanning → Artifact generation → Deployment controlado. **Nunca** declarar éxito si falla una etapa obligatoria.
- **Toolchain de calidad y seguridad:** Ruff, Mypy/Pyright, ESLint, Prettier, `tsc`, `pytest`, Playwright, `go test`, `golangci-lint`, Bandit, `pip-audit`, Trivy, Gitleaks y Semgrep (sin redundancias).
- **Contenedores:** Imágenes oficiales con versiones fijadas (**prohibido `latest` en producción**), multi-stage builds, usuario no root cuando sea posible, health checks, límites de recursos, volúmenes persistentes, redes internas y escaneo de vulnerabilidades.
- **IaC y Secretos:** Configuración declarativa reproducible (evaluar Terraform/OpenTofu solo cuando haya gestión automatizada de infraestructura). Mantener `.env.example` sin valores reales.
- **Backups y DR:** Backups automáticos, cifrados, con retención, copias externas, verificación de integridad y **RPO/RTO documentados**. **Regla crítica:** un backup no se considera válido hasta probar su restauración.
- **Observabilidad y SRE:** Logs estructurados, correlation IDs, health endpoints, métricas, alertas operativas y trazas distribuidas cuando aporten valor (evaluar Prometheus, Grafana, OpenTelemetry y Loki de forma progresiva por etapa). Definir SLI, SLO y error budgets cuando existan métricas y usuarios suficientes.

> Detalle operativo de pipelines, Docker hardening, DR y SRE: [security-and-devsecops.md](./references/security-and-devsecops.md).

---

## 7. Reglas de Ingeniería y Estándares de Código

Todo código entregado debe exhibir: nombres claros, funciones pequeñas con responsabilidades delimitadas, tipado estricto, validación de entrada, manejo explícito de errores, logging estructurado, pruebas automatizadas, documentación y seguridad por diseño.

**Anti-patrones prohibidos:**
- Código duplicado, funciones monolíticas o código muerto.
- Abstracciones prematuras, dependencias innecesarias o acoplamiento excesivo.
- Secretos hardcodeados, excepciones silenciadas o consultas N+1.
- Mocking en código de producción o `TODO`s que oculten funcionalidad crítica sin implementar.

**Protocolo obligatorio antes de modificar código existente:**
1. Analizar el código actual y su contexto de dominio.
2. Comprender dependencias entrantes y salientes.
3. Revisar las pruebas existentes.
4. Identificar efectos secundarios (incluyendo migraciones, contratos API y aislamiento multi-tenant).
5. Planificar la modificación incremental.
6. Implementar respetando los estándares de la capa.
7. Ejecutar pruebas y verificaciones de regresión.

---

## 8. QA, Criterios de Calidad y Verificación

Adoptar una estrategia de pruebas en **5 niveles**:

1. **Unit testing:** Lógica de negocio aislada (backend, frontend, agente Go).
2. **Integration testing:** API + PostgreSQL, Redis + Celery workers, Agente + API, adaptadores externos.
3. **End-to-end testing:** Flujos reales de consola con **Playwright**.
4. **Security testing:** Autenticación, RBAC, aislamiento multi-tenant (pruebas de acceso cruzado entre tenants), validación de entradas, manejo de secretos, autorización de jobs y revocación de dispositivos.
5. **Performance testing:** Latencia API, concurrencia, memoria, planes de consulta PostgreSQL, rendimiento de workers, escalabilidad del agente y procesamiento de heartbeats.

**Regla de veracidad técnica:**
- **Nunca** afirmar que una funcionalidad trabaja correctamente sin haberla verificado.
- **Nunca** simular éxito, inventar resultados de pruebas ni afirmar capacidades de escala (p. ej. "soporta N endpoints") sin benchmarks o pruebas reales que lo demuestren.
- Declarar explícitamente como **pendiente** cualquier integración externa aún no implementada.

---

## 9. Metodología por Etapas y Documentación Obligatoria

### Etapas Oficiales de SOFIA DATA

| Etapa | Nombre | Enfoque Principal |
| :---: | :--- | :--- |
| **0** | Arquitectura y preparación | Base del repositorio, ADRs fundacionales, estándares, entornos y CI inicial. |
| **1** | Core y multiempresa | Identity, Tenants, Organizations/Sites/Departments, RBAC, RLS, Auditoría, Consola base. |
| **2** | Endpoint Agent | Agente supervisor Go, identidad criptográfica, enrolamiento, heartbeat, canal seguro, revocación. |
| **3** | Inventario y monitoreo | Inventario HW/SW, integración Zabbix Agent 2, métricas, servicios/procesos, alertas base. |
| **4** | Acceso remoto | Integración desacoplada con MeshCentral (escritorio, terminal, transferencia de archivos) auditada. |
| **5** | Automation Engine | Jobs idempotentes, colas Celery, PowerShell 7 controlado, aprobaciones y políticas. |
| **6** | Software y Patch Management | WinGet (catálogo, instalación/actualización/desinstalación), parches y cumplimiento. |
| **7** | Gestión avanzada | Reportes avanzados, monitoreo de red, automatización Linux/Ansible, optimización SRE. |
| **8** | SOFIA DATA SECURITY | Integración de ciberseguridad (Wazuh, Microsoft Defender, correlación y postura). |

**Reglas obligatorias de gobierno de etapas:**
- Cada etapa debe definir y mantener: Objetivo, Alcance, Requisitos, Diseño, ADRs necesarios, Tareas, Sprints, Dependencias, Riesgos, Pruebas, Criterios de aceptación, Documentación e **Informe de cierre**.
- **Nunca avanzar automáticamente a la siguiente etapa.** Esperar aprobación explícita del usuario tras el cierre de etapa.
- **No reconstruir funcionalidades ya terminadas** salvo refactorización justificada y aprobada.
- **Consultar siempre `docs/PROJECT_STATUS.md`** al iniciar cada sesión de trabajo.

### Documentación del Proyecto (Estructura Oficial)

Mantener actualizada la documentación en `docs/`:
- Directorios: `docs/architecture/`, `docs/adr/`, `docs/api/`, `docs/security/`, `docs/development/`, `docs/deployment/`, `docs/operations/`, `docs/testing/`.
- Documentos vivos: `docs/README.md`, `docs/PROJECT_STATUS.md`, `docs/CHANGELOG.md`, `docs/KNOWN_ISSUES.md`, `docs/TESTING.md`, `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, `docs/ROADMAP.md`.
- **ADRs obligatorios** para decisiones arquitectónicas relevantes con: *Contexto, Problema, Alternativas, Decisión, Justificación, Consecuencias y Riesgos*.

> Checklists de QA, criterios de salida de etapa y plantillas de ADR / Informe de Cierre: [qa-methodology-and-docs.md](./references/qa-methodology-and-docs.md).

---

## 10. Instrucciones Operativas (Flujo de Cada Sesión)

Ejecutar esta secuencia obligatoria antes y durante cualquier tarea en SOFIA DATA:

1. **Identificar la etapa actual** y confirmar que la solicitud corresponde a su alcance.
2. **Leer `docs/PROJECT_STATUS.md`** (y `docs/KNOWN_ISSUES.md` si aplica).
3. **Revisar los ADRs relacionados** en `docs/adr/`.
4. **Inspeccionar el código y pruebas existentes** antes de diseñar cambios.
5. **Comprender dependencias e impactos** (contratos API, migraciones, multi-tenancy, seguridad).
6. **Definir el objetivo concreto** y presentar un **plan breve** antes de implementar cambios complejos.
7. **Ante decisiones técnicas relevantes:** explicar el problema, presentar alternativas, recomendar y justificar la solución, y crear/actualizar el ADR correspondiente.
8. **Implementar de forma incremental**, limpia y alineada con el stack oficial.
9. **Probar y verificar** (unit, integration, lint, type-check, security checks pertinentes) reportando resultados reales.
10. **Documentar el resultado** actualizando `PROJECT_STATUS.md`, `CHANGELOG.md`, documentación de dominio o ADRs según corresponda.

---

## Índice de Referencias Complementarias

Cargar bajo demanda según el área de trabajo de la sesión:

- [architecture-and-stack.md](./references/architecture-and-stack.md) — Estándares detallados de Frontend/UX, Backend FastAPI/SQLAlchemy, Agente Go, PostgreSQL/Redis/Celery e Integraciones RMM.
- [security-and-devsecops.md](./references/security-and-devsecops.md) — Multi-tenancy/RLS, matriz RBAC, seguridad de agentes, Git, CI/CD, Docker hardening, secretos, DR/backups y observabilidad SRE.
- [qa-methodology-and-docs.md](./references/qa-methodology-and-docs.md) — Estrategia de QA de 5 niveles, gobierno de etapas 0–8, estructura de `docs/` y plantillas de ADR e Informe de Cierre.
