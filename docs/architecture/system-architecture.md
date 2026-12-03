# Arquitectura General del Sistema — SOFIA DATA

- **Estado:** Propuesta de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Referencia:** [ADR-0001](../adr/ADR-0001-modular-monolith-and-monorepo.md), [ADR-0002](../adr/ADR-0002-brand-agnostic-architecture.md), [ADR-0005](../adr/ADR-0005-endpoint-agent-supervisor-isolation.md), [ADR-0006](../adr/ADR-0006-rmm-integrations-adapter-pattern.md)

---

## 1. Visión Arquitectónica

La plataforma **SOFIA DATA** adopta una arquitectura de **Monolito Modular (Core)** combinada con un **Agente Endpoint Independiente en Go** y **adaptadores desacoplados** para motores especializados de RMM (acceso remoto, monitoreo y automatización).

Principios rectores de la arquitectura:
1. **Zero Inbound Exposure en Endpoints:** Toda comunicación entre endpoints y la plataforma se inicia en sentido saliente desde el endpoint hacia el borde TLS (`NGINX → API / MeshCentral`), permitiendo operar detrás de NAT, firewalls corporativos y redes privadas sin exponer RDP, WinRM ni SSH a Internet.
2. **Multi-Tenancy desde el Día 1:** Jerarquía `Platform → Tenant → Site → Department → Device`, con aislamiento validado en la capa de aplicación y reforzado con **PostgreSQL Row-Level Security (RLS)**.
3. **Brand-Agnostic by Design:** Los nombres técnicos internos (esquemas SQL, namespaces de código, encabezados de protocolo, nombres de servicios internos y variables de entorno) **no** dependen de la marca comercial `SOFIA DATA` (`sofia_data`). El branding (nombre comercial, logotipo, colores, dominio, textos e instaladores) vive en una capa de configuración desacoplada.
4. **Complejidad Progresiva:** Sin microservicios ni Kubernetes en el MVP; fronteras modulares estrictas que permitan extraer componentes solo cuando métricas reales lo justifiquen.

---

## 2. Diagrama de Contenedores (Nivel Alto)

```mermaid
flowchart TB
    subgraph ClientNet["Red del Cliente (Detrás de NAT / Firewall)"]
        Agent["Endpoint Agent (Go Supervisor)<br/>Windows Service API"]
        ZabbixA["Zabbix Agent 2<br/>(Proceso independiente)"]
        MeshA["MeshAgent<br/>(Proceso independiente)"]
        PS7["PowerShell 7 / WinGet<br/>(Ejecución controlada)"]
        Agent -. "Supervisa estado/config" .-> ZabbixA
        Agent -. "Supervisa estado/config" .-> MeshA
        Agent -->|"Jobs autorizados"| PS7
    end

    subgraph Edge["Borde y Seguridad Perimetral"]
        NGINX["NGINX Reverse Proxy<br/>TLS 1.2/1.3, Rate Limit, Headers"]
    end

    subgraph CorePlatform["Plataforma Central (Ubuntu Server LTS + Docker Compose)"]
        Web["Console Web<br/>Next.js + React + TypeScript"]
        API["Core API (Monolito Modular)<br/>FastAPI + SQLAlchemy 2.x"]
        Worker["Automation & Async Workers<br/>Celery"]
        Beat["Scheduler<br/>Celery Beat"]
        PG[("PostgreSQL 16+<br/>Fuente de Verdad + RLS")]
        Redis[("Redis 7+<br/>Cache, Colas, Rate Limit")]
        MeshS["MeshCentral Server<br/>(Etapa 4 - Adaptador)"]
        ZabbixS["Zabbix Server / Proxy<br/>(Etapa 3 - Adaptador)"]
    end

    Admin["Operadores / Admins / Técnicos<br/>(Navegador HTTPS)"] --> NGINX
    Agent -->|"HTTPS / TLS + WebSocket saliente"| NGINX
    MeshA -. "WSS saliente (Etapa 4)" .-> NGINX
    ZabbixA -. "TLS activo saliente (Etapa 3)" .-> ZabbixS

    NGINX --> Web
    NGINX --> API
    NGINX -. "Etapa 4" .-> MeshS

    Web -->|"REST /api/v1"| API
    API --> PG
    API --> Redis
    Worker --> PG
    Worker --> Redis
    Beat --> Redis
    API -. "Adapter Port (Etapa 4)" .-> MeshS
    API -. "Adapter Port (Etapa 3)" .-> ZabbixS
    Worker -. "Adapter Ports" .-> MeshS
    Worker -. "Adapter Ports" .-> ZabbixS
```

---

## 3. Monolito Modular: Mapa de los 20 Dominios

El Core backend se organiza en **20 bounded contexts** con límites estrictos, sin dependencias circulares y comunicados únicamente a través de interfaces/servicios de aplicación públicos:

```mermaid
flowchart LR
    subgraph IAM["Identidad y Acceso"]
        Identity
        Users
        Roles
        Permissions
    end

    subgraph Org["Estructura Multiempresa"]
        Tenants
        Organizations
        Sites
        Departments
    end

    subgraph Fleet["Gestión de Endpoints"]
        Devices
        Agents
        Inventory
    end

    subgraph Ops["Operación y Monitoreo"]
        Monitoring
        Alerts
        RemoteAccess["Remote Access"]
    end

    subgraph Auto["Automatización y Gobierno"]
        Automation
        Jobs
        Policies
    end

    subgraph Cross["Servicios Transversales"]
        Audit
        Integrations
        Reporting
    end

    IAM --> Org
    Org --> Fleet
    Fleet --> Ops
    Fleet --> Auto
    Ops --> Cross
    Auto --> Cross
    IAM --> Cross
    Org --> Cross
```

### Reglas de Frontera por Capa (dentro de cada módulo)

Cada módulo de dominio aplica una estructura interna homogénea y liviana:
- `router.py` (**Presentación**): Endpoints FastAPI, dependencias de auth/RBAC, serialización Pydantic. Sin lógica de negocio ni queries SQL directas.
- `schemas.py` (**Contratos**): DTOs de entrada/salida estrictamente tipados con Pydantic v2.
- `service.py` (**Aplicación / Casos de uso**): Orquestación transaccional, validación de reglas de negocio, verificación de contexto multi-tenant y emisión de eventos de auditoría.
- `domain.py` (**Dominio**): Entidades/Value Objects/Excepciones de dominio cuando la complejidad lo amerite.
- `repository.py` (**Persistencia**): Consultas SQLAlchemy 2.x explícitas con carga optimizada (prevención N+1) y alcance de tenant.
- `models.py` (**Mapeo ORM**): Modelos declarativos SQLAlchemy 2.x (privados al módulo; otros módulos consumen la interfaz de servicio/DTO).

---

## 4. Separación de Componentes del Ecosistema

| Producto Comercial | Componente Técnico (Brand-Agnostic) | Etapa de Activación | Despliegue Inicial |
| :--- | :--- | :---: | :--- |
| SOFIA DATA CONSOLE | `apps/web` (Next.js) | Etapa 1 | Contenedor Docker detrás de NGINX |
| SOFIA DATA CORE & API | `apps/api` (`rmm_core`) | Etapa 1 | Contenedor Docker detrás de NGINX |
| SOFIA DATA AUTOMATION | `services/automation-worker` + `services/scheduler` | Etapa 1 (base) / Etapa 5 (motor completo) | Contenedores Celery Worker & Beat |
| SOFIA DATA AGENT | `agent/` (Go Endpoint Supervisor + MSI) | Etapa 2 | Servicio Windows en endpoints cliente |
| SOFIA DATA RMM (Monitoring) | `services/monitoring-bridge` + Zabbix Agent 2 | Etapa 3 | Adaptador desacoplado + servicio monitoreo |
| SOFIA DATA RMM (Remote Access) | `services/meshcentral-bridge` + MeshCentral | Etapa 4 | Adaptador desacoplado + contenedor MeshCentral |
| SOFIA DATA SECURITY | Módulo `security` + adaptadores Wazuh / Defender | Etapa 8 | Extensión sobre contratos del Core |

---

## 5. Flujos Arquitectónicos Críticos

### 5.1 Flujo de Petición Autenticada Multi-Tenant (Etapa 1)

```mermaid
sequenceDiagram
    participant U as Usuario (Console)
    participant N as NGINX
    participant A as FastAPI Middleware & Auth
    participant S as Domain Service
    participant DB as PostgreSQL (RLS)

    U->>N: HTTPS Request + Bearer JWT + X-Tenant-ID (opcional si Platform Role)
    N->>A: Proxy + X-Correlation-ID + X-Forwarded-For
    A->>A: Valida JWT (firma, exp, revocación) y RBAC
    A->>A: Resuelve tenant_id efectivo en backend (nunca confía ciegamente en cliente)
    A->>DB: BEGIN; SET LOCAL app.current_tenant_id = '<uuid>'; SET LOCAL app.is_platform_admin = 'false';
    A->>S: Ejecuta caso de uso con SecurityContext inmutable
    S->>DB: Query filtrada explícitamente + protegida por RLS
    S->>DB: Registra evento en audit_logs (si mutación o acceso sensible)
    DB-->>S: Resultado aislado al tenant
    S-->>A: DTO Pydantic
    A-->>U: 200/201 JSON + X-Correlation-ID
```

### 5.2 Flujo de Enrolamiento y Heartbeat detrás de NAT (Etapa 2)

1. Un administrador autorizado genera en la consola un **Enrollment Token** acotado a `(tenant_id, site_id, department_id opcional)` con TTL corto y límite de usos (por defecto 1).
2. El agente Go instalado en Windows inicia una conexión **saliente HTTPS/TLS** a `/api/v1/agents/enroll`, enviando su clave pública **Ed25519** generada localmente, metadata de hardware inicial y el token de enrolamiento.
3. El Core valida el token (activo, no expirado, usos disponibles), registra `devices` y `agents`, asocia la clave pública (o emite certificado cliente mTLS) y revoca/decrementa el token.
4. En adelante, cada heartbeat y solicitud de jobs firma `(timestamp, nonce, body_hash)` con la clave privada del agente (protección contra replay). Si el dispositivo es **revocado**, el Core responde `403 AGENT_REVOKED` de inmediato y rechaza toda operación.

---

## 6. Preparación para Evolución Futura (Etapa 8 y Escalabilidad)

- **SOFIA DATA SECURITY (Etapa 8):** El dominio `Audit`, el bus interno de eventos del Core y las tablas de `devices`/`agents` están diseñados para asociar hallazgos, incidentes y postura de seguridad sin modificar el modelo base de tenants o dispositivos.
- **Escalabilidad más allá del piloto (100 → miles de endpoints):**
  - El Core API es *stateless* (sesiones/rate-limits en Redis, verdad en PostgreSQL), permitiendo escalar horizontalmente réplicas de API y workers Celery.
  - Cuando las métricas de tiempo real crezcan (Etapa 3+), se evaluará particionamiento de tablas de telemetría/auditoría en PostgreSQL o TimescaleDB mediante un ADR dedicado, sin afectar los contratos API.
