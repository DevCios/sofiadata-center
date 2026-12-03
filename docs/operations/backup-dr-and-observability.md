# Backups, Recuperación ante Desastres (DR) y Observabilidad SRE — SOFIA DATA

- **Estado:** Diseño de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03

---

## 1. Estrategia de Backups y Recuperación (PostgreSQL y Configuración)

Un backup **no se considera válido** hasta que su restauración haya sido probada y verificada en un entorno aislado.

### Objetivos Iniciales RPO / RTO (Piloto ~100 dispositivos)

| Objetivo | Meta Inicial | Mecanismo |
| :--- | :--- | :--- |
| **RPO** (Recovery Point Objective) | `≤ 24 horas` (Etapa 1–2) → `≤ 1 hora` (Piloto con WAL archiving PITR) | Dump lógico cifrado diario (`pg_dump -Fc`) + evaluación de WAL archiving (`pgBackRest`) antes del piloto comercial. |
| **RTO** (Recovery Time Objective) | `≤ 2 horas` | Repositorio declarativo + imágenes fijadas + runbook de restauración automatizado. |

### Controles Obligatorios de Backup
- **Automatización:** Ejecución programada con registro de resultado y alerta ante fallo o ausencia de ejecución.
- **Cifrado:** Backups cifrados en tránsito y reposo (p. ej. `age` o `gpg`/KMS) antes de enviarse fuera del servidor.
- **Copia externa (Off-site):** Almacenamiento en repositorio externo (object storage S3-compatible con retención e inmutabilidad/versionado).
- **Retención inicial sugerida:** 7 diarios, 4 semanales, 6 mensuales.
- **Verificación de integridad:** Checksum SHA-256 + **prueba mensual de restauración** en contenedor limpio verificando conteo de tablas, políticas RLS y arranque de API.

---

## 2. Hoja de Ruta Progresiva de Observabilidad y SRE

No se desplegará todo el stack de observabilidad en el Sprint 1. Se incorporará por madurez:

### Fase A — Observabilidad Base (Etapa 1)
- **Logs estructurados en JSON** en API, Workers y NGINX incluyendo siempre: `timestamp`, `level`, `service`, `correlation_id`, `tenant_id`, `actor_id`, `event`, `duration_ms`.
- **Sanitización estricta:** Prohibido registrar contraseñas, tokens JWT, refresh tokens, secretos MFA o enrollment tokens en logs.
- **Health Endpoints:** `/api/v1/health/live` y `/api/v1/health/ready` (validando PostgreSQL y Redis).

### Fase B — Métricas y Agregación (Etapas 2–4)
- Exposición de métricas `/metrics` internas (no expuestas a Internet) consumidas por **Prometheus** y visualizadas en **Grafana**.
- Agregación centralizada de logs con **Loki**.
- Métricas clave iniciales: tasa de requests HTTP, errores 4xx/5xx, latencia P95/P99, saturación de connection pool PostgreSQL, profundidad de colas Celery, tasa de heartbeats y dispositivos offline inesperados.
- Alertas operativas accionables (caída de API/DB/Redis, fallo de backup, picos de 5xx, saturación de disco >80%).

### Fase C — Trazabilidad y Gobierno SRE (Etapas 5–7 y Piloto)
- Incorporación selectiva de **OpenTelemetry** para trazas distribuidas (API → Celery → Adaptadores RMM) cuando aporten diagnóstico real.
- Definición formal de **SLIs**, **SLOs** y **Error Budgets** una vez existan métricas reales de uso en piloto/producción (p. ej. disponibilidad API, frescura de heartbeats, tasa de éxito de jobs).
