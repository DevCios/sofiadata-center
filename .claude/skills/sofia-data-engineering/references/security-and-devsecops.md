# Seguridad Multi-Tenant, DevSecOps e Infraestructura SRE — SOFIA DATA

Documento de referencia complementario de `sofia-data-engineering`. Consultar al diseñar autenticación/autorización, aislamiento multi-tenant, seguridad del agente, pipelines CI/CD, contenedores, backups u observabilidad.

---

## 1. Multi-Tenancy y Control de Acceso (RBAC + RLS)

### Jerarquía Organizacional

```text
Platform
 └── Tenant (Empresa cliente)
      └── Site (Sede / Oficina / Datacenter)
           └── Department (Área / Unidad operativa)
                └── Device (PC / Laptop / Servidor)
```

### Matriz Base de Roles

| Rol | Alcance | Privilegios Principales | Requisitos Extra |
| :--- | :--- | :--- | :--- |
| `Platform Superadmin` | Toda la plataforma | Administración global, gestión de tenants, configuración crítica del Core, auditoría global. | MFA obligatorio, sesiones cortas, auditoría estricta. |
| `Platform Operator` | Múltiples tenants asignados | Soporte operativo, monitoreo cross-tenant controlado, gestión operativa según permisos asignados. | MFA obligatorio, trazabilidad por tenant intervenido. |
| `Tenant Administrator` | Su propio Tenant | Gestión de sitios, departamentos, usuarios del tenant, políticas, aprobaciones y dispositivos. | MFA obligatorio, aislamiento estricto a su `tenant_id`. |
| `Technician` | Su Tenant (o sitios asignados) | Monitoreo, soporte remoto autorizado, ejecución de tareas permitidas, gestión operativa diaria. | Operaciones críticas sujetas a aprobación según política. |
| `Read Only User` | Su Tenant (o sitios asignados) | Consulta de dashboards, inventario, alertas y reportes. Sin permisos de mutación ni ejecución. | Solo lectura verificada en backend. |

### Reglas de Aislamiento Multi-Tenant

1. **Contexto obligatorio en backend:** El `tenant_id` efectivo se deriva de la sesión/token autenticado y se valida contra los permisos del usuario; nunca confiar ciegamente en un `tenant_id` enviado desde el cliente sin verificar autorización.
2. **PostgreSQL Row-Level Security (RLS):** Aplicar políticas RLS en tablas multi-tenant como capa de defensa en profundidad adicional al filtrado explícito en repositorios/servicios (seteando `app.current_tenant_id` dentro de la transacción de base de datos con rol de aplicación sin privilegio `BYPASSRLS`).
3. **Prevención de fugas cross-tenant:** Prohibido devolver recursos ajenos (IDOR), mezclar claves de cache en Redis sin prefijo de `tenant_id`, o encolar jobs de Celery sin contexto explícito de tenant y verificación al ejecutar.

---

## 2. Seguridad de Aplicación y Agente Endpoint

### Controles Obligatorios en Core y API

- **Autenticación y sesiones:** Contraseñas con hash robusto (Argon2id), tokens con expiración acotada, rotación de refresh tokens, revocación inmediata de sesiones y credenciales.
- **MFA:** Obligatorio para roles privilegiados (`Platform Superadmin`, `Platform Operator`, `Tenant Administrator`).
- **Protección perimetral y de API:** TLS obligatorio en tránsito, rate limiting por IP/usuario/endpoint (respaldado por Redis), validación estricta de esquemas con Pydantic, cabeceras de seguridad en NGINX, protección CSRF/CORS restrictivo.
- **Protección contra replay:** Nonces, timestamps con ventana acotada e idempotencia en comunicaciones críticas y webhooks/agentes.
- **Auditoría inmutable:** Registrar quién, cuándo, desde dónde, sobre qué tenant/recurso, acción solicitada, aprobación (si aplicó) y resultado.

### Controles Obligatorios en SOFIA DATA AGENT

- **Enrolamiento seguro:** Tokens de enrolamiento de un solo uso / expiración corta emitidos por usuario autorizado para un tenant/sitio específico.
- **Identidad criptográfica propia:** Cada agente autenticado posee credenciales/certificado único (mTLS o clave criptográfica rotatoria); prohibido compartir secretos globales entre dispositivos.
- **Revocación efectiva:** Al revocar un dispositivo en la consola, su identidad queda invalidada inmediatamente; el agente revocado **no puede recibir ni ejecutar trabajos**.
- **Control de trabajos y scripts:**
  - Prohibida la ejecución arbitraria de scripts sin catálogo/política, autorización RBAC, auditoría y aprobación para operaciones críticas/destructivas.
  - Verificar integridad y autorización de cada job antes de ejecutarlo.
- **Transparencia y ética operativa:**
  - **Prohibido** implementar mecanismos de persistencia oculta, rootkits, ocultamiento de procesos/servicios o evasión del control legítimo del administrador local del equipo.
  - Operar exclusivamente mediante canales salientes HTTPS/TLS/WebSocket sin requerir exposición pública de RDP, WinRM ni SSH.

---

## 3. Estándar Premium DevOps y DevSecOps

### 3.1 Estrategia Git

- **Ramas base:** `main` (siempre desplegable, protegida) y `develop` (solo si el flujo de equipo/releases lo justifica).
- **Ramas de trabajo:**
  - `feature/<nombre-funcionalidad>`
  - `fix/<nombre-error>`
  - `refactor/<nombre-modulo>`
  - `docs/<nombre-documentacion>`
  - `security/<nombre-mejora>`
  - `release/<version>` y `hotfix/<nombre>` cuando corresponda.
- **Higiene:** Commits atómicos y claros (Conventional Commits recomendado), revisión de cambios obligatoria antes de merge, prohibido commitear secretos, `.env` reales o artefactos temporales.

### 3.2 Pipeline CI/CD (GitHub Actions)

Implementar de forma progresiva garantizando que **ningún pipeline se marque verde si falla una etapa obligatoria**:

1. `Checkout` (con historial necesario para escaneo de secretos si aplica).
2. `Instalación reproducible` (lockfiles fijados: `uv.lock`/`poetry.lock`, `package-lock.json`/`pnpm-lock.yaml`, `go.sum`).
3. `Lint` (Ruff en Python; ESLint + Prettier en Frontend; `golangci-lint` en Go).
4. `Type checking` (Mypy o Pyright en Python; `tsc --noEmit` en Frontend).
5. `Unit tests` (`pytest`, test unitarios frontend, `go test -race ./...`).
6. `Integration tests` (servicios reales en contenedores efímeros: PostgreSQL, Redis).
7. `Build` (frontend production build, imágenes Docker, binario Go).
8. `Security scanning` (SAST: Bandit + Semgrep; Secret scanning: Gitleaks).
9. `Dependency scanning` (`pip-audit`, `npm audit`/Trivy fs, `govulncheck`/Trivy).
10. `Container scanning` (Trivy sobre imágenes construidas).
11. `Artifact generation` (imágenes versionadas por SHA/semver, artefactos firmados cuando aplique).
12. `Deployment controlado` (entornos promovidos con migraciones validadas y health checks).

### 3.3 Estándar de Contenedores (Docker & Docker Compose)

- Usar imágenes base oficiales y **versiones fijadas** (digest o tag específico; **prohibido `latest` en producción**).
- Aplicar **multi-stage builds** para reducir superficie de ataque y tamaño de imagen.
- Ejecutar procesos con **usuario no root** (`USER`) siempre que sea posible.
- Definir `HEALTHCHECK` explícitos y límites de CPU/memoria donde proceda.
- Separar **redes internas** (p. ej. backend/db/redis no expuestos al exterior; solo NGINX en el borde).
- Persistir datos únicamente en **volúmenes declarados** y documentados.
- Escanear imágenes con Trivy antes de promover a producción.

### 3.4 Infraestructura, Secretos y Backups

- **Infraestructura inicial:** Ubuntu Server LTS + Docker + Docker Compose + NGINX como proxy inverso TLS. **No introducir Kubernetes en el MVP** sin evidencia de necesidad operativa. Evaluar Terraform u OpenTofu cuando exista infraestructura cloud/automatizada que lo justifique.
- **Secretos:** Nunca almacenar contraseñas, API keys, JWT secrets, claves privadas ni credenciales en el código o repositorios. Usar variables de entorno inyectadas de forma segura o un gestor de secretos. Mantener `.env.example` actualizado sin valores reales.
- **Backups y Disaster Recovery (DR):**
  - Backups automáticos y programados de PostgreSQL y configuraciones críticas.
  - Política explícita de retención, cifrado en reposo/tránsito y almacenamiento en copia externa (off-site).
  - Verificación automática de integridad y **restauraciones de prueba periódicas** documentadas.
  - Definir y documentar objetivos **RPO** (Recovery Point Objective) y **RTO** (Recovery Time Objective).
  - *Regla:* Un backup sin prueba de restauración verificada no cuenta como backup válido.

### 3.5 Observabilidad y SRE

Evolucionar por madurez (sin sobredimensionar en el Sprint 1):

- **Nivel base (desde Etapa 1):**
  - Logs estructurados JSON con `correlation_id` propagado de NGINX → API → Workers.
  - Endpoints de salud separados: liveness (`/health/live`) y readiness (`/health/ready` validando DB/Redis).
  - Detección básica de degradación y errores críticos.
- **Nivel intermedio (Etapas 2–4):**
  - Métricas operativas y de negocio (Prometheus + Grafana), agregación de logs (Loki), dashboards de infraestructura, latencia, colas Celery y tasa de heartbeats.
  - Alertas operativas accionables (evitar fatiga de alertas).
- **Nivel avanzado (Etapas 5+):**
  - Trazas distribuidas (OpenTelemetry) donde aporten diagnóstico real.
  - Definición formal de **SLIs**, **SLOs** y **Error Budgets** respaldados por métricas reales y usuarios en producción.
