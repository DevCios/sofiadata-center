# Arquitectura, Stack Detallado y Estándares UX/UI — SOFIA DATA

Documento de referencia complementario de `sofia-data-engineering`. Consultar al diseñar módulos, definir contratos entre capas o implementar componentes de Frontend, Backend, Agente Go o Integraciones RMM.

---

## 1. Arquitectura de Monolito Modular y Dominios

SOFIA DATA inicia como un **Monolito Modular** orientado a dominios, con límites estrictos entre módulos internos para garantizar mantenibilidad hoy y capacidad de extracción selectiva en el futuro si existiera justificación operativa real.

### Mapa de Dominios (Bounded Contexts)

| Grupo | Dominios | Responsabilidad Principal |
| :--- | :--- | :--- |
| **Identidad y Acceso** | `Identity`, `Users`, `Roles`, `Permissions` | Autenticación, sesiones, MFA, autorización RBAC y políticas de acceso. |
| **Estructura Multiempresa** | `Tenants`, `Organizations`, `Sites`, `Departments` | Jerarquía multi-tenant, configuración por cliente y aislamiento organizacional. |
| **Gestión de Endpoints** | `Devices`, `Agents`, `Inventory` | Registro de activos, identidad de agente, estado de conexión, inventario HW/SW. |
| **Operación y Monitoreo** | `Monitoring`, `Alerts`, `Remote Access` | Ingesta de métricas, reglas de alerta, sesiones remotas auditadas. |
| **Automatización y Gobierno** | `Automation`, `Jobs`, `Policies` | Orquestación de tareas, ejecución idempotente, parches, políticas por grupo/sitio. |
| **Transversal** | `Audit`, `Integrations`, `Reporting` | Trazabilidad inmutable, adaptadores externos desacoplados y generación de reportes. |

### Reglas de Frontera entre Capas

- **Presentación (API / Consola):** Traduce HTTP/UI a casos de uso; valida esquemas de entrada/salida; no contiene lógica de negocio.
- **Aplicación (Services / Use Cases):** Orquesta transacciones, verifica permisos y contexto de tenant, coordina repositorios y eventos/jobs.
- **Dominio:** Entidades, reglas de negocio, invariantes, excepciones de dominio e interfaces/puertos. Sin dependencia de frameworks ni adaptadores externos.
- **Infraestructura:** Implementación de persistencia (SQLAlchemy/PostgreSQL), Redis, Celery, clientes HTTP/WebSocket y adaptadores RMM (MeshCentral, Zabbix, WinGet, etc.).
- **Comunicación inter-módulos:** Exclusivamente a través de interfaces/contratos públicos del módulo destino (nunca importando modelos ORM internos de otro dominio para saltarse sus reglas).
- **Extensibilidad hacia SOFIA DATA SECURITY:** El Core expone eventos internos, contratos de dispositivos/tenants y auditoría extensible de modo que el futuro módulo de seguridad (Etapa 8) se integre sin refactorizar el núcleo.

---

## 2. Estándares por Capa del Stack Oficial

### 2.1 Frontend — SOFIA DATA CONSOLE

**Stack aprobado:** Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Zod, React Hook Form, Recharts, Lucide Icons.

**Reglas de implementación:**
- Tipado estricto (`strict: true`); prohibido `any` injustificado.
- Separar componentes presentacionales, hooks de datos (`TanStack Query`), validación de formularios (`React Hook Form` + `Zod`) y cliente API tipado.
- Todo listado o vista asíncrona debe implementar explícitamente estados de **carga (skeleton/spinner)**, **error recuperable**, **vacío (empty state)** y **sin permisos**.
- Manejo centralizado y consistente de errores API (traduciendo códigos HTTP y errores de validación a feedback claro para el operador).
- Control de permisos en UI (ocultar/deshabilitar acciones según rol) **únicamente como mejora de UX**, jamás como barrera de seguridad.
- Evitar componentes monolíticos (>200–250 líneas con lógica mezclada) y evitar lógica de negocio dentro de componentes visuales.

**Estándares UX/UI y Design System:**
- Estética tecnológica empresarial limpia, sobria y de alta densidad informativa sin recargar la interfaz.
- Jerarquía visual clara, navegación consistente (selector de tenant explícito y visible en todo momento para evitar errores operativos entre clientes).
- Tablas eficientes con paginación server-side, ordenamiento, filtros combinables, búsqueda, estados visuales semánticos (online/offline/degraded/revoked) y acciones contextuales.
- Diseño responsive y accesible (navegación por teclado, contraste adecuado, etiquetas ARIA en controles interactivos).
- **Sistema de diseño reutilizable:** design tokens (colores semánticos, tipografía, espaciado, radios, elevaciones), formularios, tablas, modales/drawers, alertas/toasts, navegación y widgets de dashboard.
- **Identidad visual configurable (branding/white-label ready):** desacoplada de la lógica de producto mediante tokens CSS y configuración.

### 2.2 Backend — SOFIA DATA CORE & API

**Stack aprobado:** Python, FastAPI, Pydantic, SQLAlchemy 2.x, Alembic, PostgreSQL, Redis, Celery, Celery Beat.

**Reglas de implementación:**
- Type hints completos en funciones, servicios, repositorios y contratos.
- API REST versionada (`/api/v1/...`) con especificación OpenAPI generada, documentada y coherente.
- Validación estricta de entrada/salida con Pydantic (nunca exponer modelos ORM directamente en respuestas API).
- SQLAlchemy 2.x con estilo declarativo moderno (`Mapped`, `mapped_column`), consultas explícitas y prevención activa de consultas N+1 (`selectinload`/`joinedload` según el caso).
- Transacciones claramente delimitadas en la capa de servicio/unidad de trabajo.
- Paginación obligatoria en endpoints de colecciones, filtros validados y ordenamiento sobre columnas en allowlist.
- Manejo centralizado de excepciones de dominio mapeadas a respuestas HTTP estandarizadas (sin filtrar trazas internas ni detalles sensibles).
- Idempotencia en operaciones críticas y endpoints de ingesta/jobs (p. ej. `Idempotency-Key` o claves naturales deterministas) y control de concurrencia optimista/pesimista cuando aplique.
- Logging estructurado (JSON) con `correlation_id`, `tenant_id`, `user_id`/`agent_id` y duración.

### 2.3 Agente Endpoint — SOFIA DATA AGENT (Go)

**Stack aprobado:** Go (multiplataforma, comenzando por Windows), Windows Service API, Windows APIs, PowerShell 7, MSI Installer, TLS, WebSocket (cuando corresponda), JSON, Protocol Buffers (solo cuando exista justificación técnica), Code Signing.

**Arquitectura del agente supervisor:**
- Diseñar un **agente supervisor liviano y modular**, nunca un binario monolítico gigante.
- Módulos internos independientes detrás de interfaces claras:
  1. `identity`: generación/almacenamiento seguro de credenciales criptográficas y enrolamiento.
  2. `transport`: canal saliente TLS/HTTPS (y WebSocket cuando corresponda) resistente a NAT y reconexión con backoff exponencial + jitter.
  3. `heartbeat`: reporte periódico de salud, versión y estado de componentes.
  4. `inventory`: recolección estructurada de hardware, SO y software instalado.
  5. `jobs`: recepción, verificación de firma/autorización, ejecución controlada con timeouts y reporte idempotente de resultados.
  6. `supervisor`: gestión del ciclo de vida y estado de agentes/módulos externos sin absorber su código.
  7. `updater`: descarga, verificación criptográfica (firma/checksum), actualización atómica y rollback seguro.
  8. `config`: gestión segura de configuración local y políticas sincronizadas.
- **Regla estricta de separación:** El agente supervisor en Go **NO debe fusionar ni incrustar el código fuente** de MeshAgent ni de Zabbix Agent 2. Debe orquestarlos/supervisarlos como componentes independientes bien acotados.
- **Distribución Windows:** Empaquetado mediante MSI Installer, ejecutado como servicio Windows legítimo (Windows Service API), binarios e instaladores firmados digitalmente (Code Signing).

### 2.4 Persistencia, Cache y Procesamiento Asíncrono

**PostgreSQL:**
- Foreign keys y constraints (`NOT NULL`, `CHECK`, `UNIQUE`) explícitos para garantizar integridad referencial.
- Índices justificados e índices compuestos alineados con patrones reales de consulta (priorizando `tenant_id` en tablas multi-tenant).
- Migraciones exclusivamente vía Alembic, versionadas, reversibles cuando sea posible y probadas en entornos no productivos antes de despliegue.
- Connection pooling configurado acorde a concurrencia real; políticas documentadas de retención y archivado de datos históricos (métricas, heartbeats, auditoría).

**Redis:**
- Cache con TTL explícito e invalidación controlada.
- Broker/backend de colas y coordinación de estado temporal (locks distribuidos cuando sean necesarios, contadores de rate limiting).
- Nunca usar Redis como única fuente de verdad de datos de negocio críticos.

**Celery y Celery Beat:**
- Procesamiento asíncrono de trabajos de larga duración, envíos, sincronizaciones y tareas periódicas.
- Todos los tasks deben ser **idempotentes**, tener timeouts (`soft_time_limit`, `time_limit`), política explícita de reintentos con backoff y estrategia definida de **dead-letter handling** (cola de fallos + trazabilidad + alerta operativa).

---

## 3. Integraciones RMM y Adaptadores Externos

Todas las integraciones externas deben encapsularse detrás de **adaptadores desacoplados** en el dominio `Integrations`, evitando que detalles de terceros filtren al Core.

| Integración | Rol Oficial en SOFIA DATA | Etapa Objetivo y Reglas |
| :--- | :--- | :--- |
| **Zabbix Agent 2** | Métricas de endpoints (CPU, RAM, disco), estado de servicios y procesos. | Etapa 3. Supervisado por el agente Go sin fusionar código. |
| **MeshCentral** | Escritorio remoto, terminal remota, transferencia de archivos, soporte detrás de NAT. | Etapa 4. Sesiones iniciadas con autorización del Core y registradas en Auditoría. |
| **PowerShell 7** | Automatización Windows, administración de servicios, mantenimiento, software, parches y scripts controlados. | Etapa 5+. Ejecución controlada con políticas, logging de salida y sin ejecución arbitraria sin control. |
| **WinGet** | Catálogo, instalación, actualización y desinstalación de aplicaciones Windows. | Etapa 6. Orquestado por jobs auditados e idempotentes. |
| **Ansible** | Automatización de Linux, configuración de servidores e infraestructura. | Etapa 7 (complementario futuro). |
| **Wazuh & Microsoft Defender** | Capacidades de ciberseguridad, postura y detección (SOFIA DATA SECURITY). | Etapa 8. **No incorporar Wazuh al MVP RMM.** |
