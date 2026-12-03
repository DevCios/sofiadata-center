# Estrategia de Despliegue e Infraestructura — SOFIA DATA

- **Estado:** Diseño de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Complementos:** [ci-cd-and-environments.md](./deployment/ci-cd-and-environments.md), [backup-dr-and-observability.md](./operations/backup-dr-and-observability.md)

---

## 1. Arquitectura de Infraestructura Inicial (MVP y Piloto)

- **Sistema Operativo Host:** Ubuntu Server `24.04 LTS` endurecido (UFW permitiendo únicamente `80/443` y SSH restringido por clave/VPN, actualizaciones de seguridad desatendidas).
- **Orquestación Inicial:** **Docker Engine + Docker Compose v2**. **No** se adopta Kubernetes en el MVP ni en el piloto de ~100 dispositivos.
- **Borde TLS / Proxy Inverso:** **NGINX** (imagen `nginx:1.27.x-alpine` fijada) gestionando terminación TLS 1.2/1.3, redirección HTTPS, cabeceras de seguridad (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `CSP`), rate limiting perimetral y propagación de `X-Correlation-ID`.
- **Segmentación de Redes Docker:**
  - `edge_net`: NGINX ↔ Web (`apps/web`), API (`apps/api`) y (en Etapa 4) MeshCentral.
  - `internal_net` (`internal: true`, sin salida pública directa): API + Workers ↔ PostgreSQL 16 + Redis 7.4. PostgreSQL y Redis **nunca** exponen puertos al host en producción.

---

## 2. Estándares Obligatorios de Contenedores

1. Imágenes base oficiales con **versiones fijadas** (prohibido el tag `:latest` en producción).
2. **Multi-stage builds** para `apps/web` (Next.js standalone) y `apps/api` (solo artefactos de runtime, sin compiladores ni herramientas de build en la imagen final).
3. Ejecución con **usuario no root** (`USER appuser`) en todos los contenedores propios.
4. `HEALTHCHECK` declarativo en cada servicio (`web`, `api`, `worker`, `postgres`, `redis`, `nginx`).
5. Límites de memoria y CPU (`deploy.resources.limits`) definidos en `docker-compose.prod.yml`.
6. Persistencia exclusivamente en volúmenes nombrados (`pg_data`, `redis_data`, futuros volúmenes de integraciones) con estrategia formal de backups.
7. Escaneo de imágenes con **Trivy** obligatorio en CI antes de promover un release.

---

## 3. Gestión de Secretos y Configuración

- Toda configuración sensible se inyecta por variables de entorno o archivos de secretos montados fuera del repositorio (`/etc/rmm/secrets` con permisos `600` o gestor de secretos en entornos cloud).
- Mantener `.env.example` en la raíz del repositorio con todas las claves documentadas y **cero valores reales**.
- Rotación planificada de llaves de firma JWT, clave de cifrado de secretos MFA, contraseñas de DB/Redis y certificados TLS (automatizado con ACME/Let's Encrypt o PKI corporativa).

---

## 4. Migraciones y Rollback Controlado

1. Antes de desplegar una nueva versión en staging/producción: ejecutar **backup pre-despliegue** de PostgreSQL.
2. Ejecutar `alembic upgrade head` mediante el rol `rmm_migrator` en un paso dedicado antes de levantar la nueva réplica de API.
3. Aplicar el patrón *expand-and-contract* en cambios de esquema para minimizar tiempo de inactividad y facilitar rollback seguro.
4. Verificar `/api/v1/health/live` y `/api/v1/health/ready` tras cada despliegue; si falla readiness, detener promoción y ejecutar rollback al tag anterior fijado.
