# ADR-0001: Arquitectura de Monolito Modular y Estructura de Monorepo

- **Estado:** Aceptado (cierre Etapa 0 — 2026-12-03)
- **Fecha:** 2026-12-03
- **Etapa:** Etapa 0
- **Autores / Roles:** Principal Software Architect, Enterprise Architect, Senior Python Engineer, DevOps Architect

## Contexto
SOFIA DATA debe evolucionar desde un Core multi-tenant (Etapa 1) hacia un ecosistema RMM completo (agente endpoint Go, monitoreo, acceso remoto, automatización, parches y futura ciberseguridad) con un primer objetivo de validación de ~100 dispositivos distribuidos en múltiples empresas.

## Problema
Elegir una arquitectura inicial que evite tanto el caos de un "Big Ball of Mud" como el sobrecoste operativo prematuro de los microservicios distribuidos, y definir una estructura de monorepo limpia para frontend, backend, workers, agente Go e infraestructura.

## Alternativas Evaluadas
1. **Microservicios desde el día 1 (un servicio y base de datos por dominio):**
   - *Pros:* Escalado y despliegue independiente por servicio.
   - *Contras:* Complejidad desproporcionada para el MVP y piloto de 100 dispositivos; transacciones distribuidas; latencia de red interna; overhead de CI/CD, observabilidad y mantenimiento.
2. **Monolito Modular en `apps/api/src/rmm_core/modules/` + Agente Go independiente + Entrypoints ligeros en `services/`:**
   - *Pros:* Transacciones ACID simples en PostgreSQL, desarrollo veloz con límites de dominio estrictos, un único paquete Python instalable compartido por API y workers Celery, agente Go completamente desacoplado, y ruta clara para extraer servicios si existiera justificación real futura.
   - *Contras:* Requiere disciplina arquitectónica y reglas automatizadas de imports para impedir acoplamiento entre módulos.
3. **Monolito sin módulos separados o `modules/` suelto fuera de `apps/api`:**
   - *Pros:* Aparente simplicidad inicial.
   - *Contras:* `modules/` fuera del paquete instalable complica imports en Python, Docker builds y mypy/pytest; sin fronteras claras deriva en código monolítico difícil de mantener.

## Decisión
Adoptar un **Monolito Modular** empaquetado como `rmm_core` dentro de `apps/api/src/rmm_core/modules/` (alojando los 20 dominios con fronteras claras), manteniendo el **Agente Endpoint en Go** en `agent/` como componente independiente, el **Frontend Next.js** en `apps/web/`, y entrypoints ligeros de workers y adaptadores externos en `services/`.

## Justificación
Maximiza correctitud, mantenibilidad y velocidad sostenible alineadas con la jerarquía de prioridades de SOFIA DATA. Evita microservicios prematuros y Kubernetes en el MVP mientras preserva contratos limpios entre dominios para futuras extracciones y para integrar SOFIA DATA SECURITY en Etapa 8 sin reconstruir el Core.

## Consecuencias
- **Positivas:** Un solo despliegue de API + workers compartiendo el mismo código de dominio; pruebas de integración más simples; menor coste operativo en Ubuntu + Docker Compose.
- **Negativas / Trade-offs:** Todos los módulos del Core comparten ciclo de despliegue inicial y base de datos PostgreSQL.

## Riesgos y Mitigación
- **Riesgo:** Erosión gradual de límites entre módulos (dependencias circulares o acceso directo a tablas de otro dominio).
- **Mitigación:** Revisión arquitectónica en PRs y verificación automatizada de fronteras de importación en CI (Etapa 1).
