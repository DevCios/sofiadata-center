# QA, Metodología por Etapas y Plantillas de Documentación — SOFIA DATA

Documento de referencia complementario de `sofia-data-engineering`. Consultar al planificar pruebas, iniciar o cerrar una etapa oficial, crear ADRs o auditar la documentación del proyecto.

---

## 1. Estrategia de QA por Niveles

Todo cambio relevante debe acompañarse de pruebas proporcionales al riesgo en los niveles aplicables:

| Nivel | Alcance y Enfoque | Herramientas Oficiales | Criterio de Aprobación |
| :--- | :--- | :--- | :--- |
| **1. Unit Testing** | Reglas de negocio puras, validadores, parsers, servicios aislados, lógica del agente Go. | `pytest`, runner TS/React, `go test -race` | Rápidas, deterministas, sin dependencias externas reales. |
| **2. Integration Testing** | FastAPI + PostgreSQL (incl. migraciones y RLS), Redis + Celery workers, Agente Go + API, adaptadores RMM. | `pytest` + DB/Redis efímeros, `go test` | Validar contratos reales, transacciones, idempotencia y manejo de errores. |
| **3. End-to-End (E2E)** | Flujos críticos de usuario en SOFIA DATA CONSOLE (login, cambio de tenant, alta de sitio/dispositivo, alertas, jobs). | **Playwright** | Flujos reproducibles sobre entorno controlado, sin falsos positivos. |
| **4. Security Testing** | Authn/Authz, RBAC por rol, aislamiento multi-tenant (pruebas negativas cross-tenant), validación de entrada, fuga de secretos, autorización de jobs, revocación de agentes. | `pytest` security suite, Bandit, Semgrep, Gitleaks, Trivy | Cero accesos cruzados entre tenants; cero ejecución por agentes revocados. |
| **5. Performance Testing** | Latencia P95/P99 de API, concurrencia, uso de memoria, planes `EXPLAIN ANALYZE` en PostgreSQL, throughput de workers, escalabilidad de heartbeats y consumo del agente. | Benchmarks reproducibles, profiling Go/Python, `EXPLAIN ANALYZE` | Solo publicar cifras respaldadas por mediciones reproducibles. |

**Reglas estrictas de QA:**
- Nunca afirmar que un test pasó sin haberlo ejecutado y revisado su salida real.
- Nunca desactivar o debilitar pruebas existentes para forzar un build verde.
- Nunca usar mocks dentro de código de producción para simular integraciones faltantes.

---

## 2. Gobierno de Etapas Oficiales (0 a 8)

### Reglas de Control de Etapa

1. **Bloqueo de avance automático:** Al finalizar una etapa, emitir el **Informe de Cierre** y detenerse esperando aprobación explícita del usuario antes de comenzar la siguiente etapa.
2. **Protección de trabajo completado:** No reconstruir módulos o funcionalidades ya cerradas en etapas previas salvo refactorización justificada con análisis de impacto.
3. **Continuidad de sesiones:** Consultar `docs/PROJECT_STATUS.md` al inicio de cada sesión y actualizarlo al cerrar cada hito o tarea significativa.

### Checklist Obligatorio de Cada Etapa

Antes de declarar una etapa diseñada o cerrada, verificar que cuenta con:

- [ ] **Objetivo** claro y medible.
- [ ] **Alcance** explícito (qué entra y qué queda fuera de esta etapa).
- [ ] **Requisitos** funcionales y no funcionales (seguridad, multi-tenancy, rendimiento).
- [ ] **Diseño técnico** documentado en `docs/architecture/`.
- [ ] **ADRs necesarios** creados en `docs/adr/`.
- [ ] **Tareas y Sprints** desglosados de forma incremental.
- [ ] **Dependencias** técnicas y externas identificadas.
- [ ] **Riesgos y mitigaciones** registrados.
- [ ] **Pruebas** ejecutadas en los niveles aplicables y documentadas en `docs/TESTING.md`.
- [ ] **Criterios de aceptación** verificados con evidencia real.
- [ ] **Documentación** actualizada (`PROJECT_STATUS.md`, `CHANGELOG.md`, `KNOWN_ISSUES.md`, etc.).
- [ ] **Informe de cierre de etapa** presentado al usuario para aprobación.

---

## 3. Estructura Obligatoria de Documentación del Proyecto

```text
docs/
├── README.md               # Índice maestro de la documentación técnica
├── PROJECT_STATUS.md       # Estado actual, etapa activa, sprints, bloqueos y próximos pasos
├── ROADMAP.md              # Mapa oficial de Etapas 0–8 y estado de avance
├── CHANGELOG.md            # Historial cronológico de cambios relevantes
├── KNOWN_ISSUES.md         # Limitaciones conocidas, deuda técnica y pendientes declarados
├── TESTING.md              # Estrategia de pruebas, comandos y resultados verificados
├── DEPLOYMENT.md           # Procedimientos de despliegue, rollback y DR/backups
├── SECURITY.md             # Modelo de amenazas, RBAC, RLS, secretos y controles
├── architecture/           # Diagramas, límites de dominio, flujos y contratos
├── adr/                    # Architecture Decision Records (ADR-0001-titulo.md)
├── api/                    # Guías de contratos REST, versionado y ejemplos
├── security/               # Documentos específicos de seguridad y auditoría
├── development/            # Guías de entorno local, convenciones y onboarding
├── deployment/             # Runbooks de infraestructura, Docker y NGINX
├── operations/             # Runbooks SRE, observabilidad, alertas y backups
└── testing/                # Planes de prueba, matrices multi-tenant y benchmarks
```

---

## 4. Plantillas de Trabajo

### 4.1 Plantilla de ADR (`docs/adr/ADR-XXXX-titulo-corto.md`)

```markdown
# ADR-XXXX: <Título de la decisión>

- **Estado:** Propuesto | Aceptado | Rechazado | Reemplazado por ADR-YYYY
- **Fecha:** YYYY-MM-DD
- **Etapa:** Etapa X
- **Autores / Roles:** <Roles involucrados>

## Contexto
Qué situación técnica, de negocio o de seguridad motiva esta decisión.

## Problema
Definición precisa del problema a resolver y sus restricciones.

## Alternativas Evaluadas
1. **Alternativa A:** Descripción, pros y contras.
2. **Alternativa B:** Descripción, pros y contras.

## Decisión
Opción seleccionada de forma clara e inequívoca.

## Justificación
Por qué esta opción se alinea mejor con las prioridades de SOFIA DATA (correctitud, seguridad, mantenibilidad, fiabilidad, coste operativo).

## Consecuencias
- **Positivas:** Beneficios esperados.
- **Negativas / Trade-offs:** Costes o limitaciones aceptadas.

## Riesgos y Mitigación
Riesgos identificados y acciones concretas para mitigarlos.
```

### 4.2 Plantilla de Informe de Cierre de Etapa

```markdown
# Informe de Cierre — Etapa X: <Nombre de la Etapa>

## 1. Resumen Ejecutivo
Qué se construyó y grado de cumplimiento respecto al objetivo de la etapa.

## 2. Criterios de Aceptación Verificados
| Criterio | Estado | Evidencia / Prueba |
| :--- | :--- | :--- |
| ... | Cumplido / Pendiente | Comando, test o artefacto verificado |

## 3. Entregables y Documentación Actualizada
- Código y migraciones
- ADRs generados
- Documentos actualizados (`PROJECT_STATUS.md`, `CHANGELOG.md`, `TESTING.md`, etc.)

## 4. Resultados de QA y Seguridad
Resumen de pruebas unitarias, integración, E2E, seguridad y análisis estático ejecutados.

## 5. Pendientes Declarados y Riesgos Residuales
Integraciones pendientes, issues conocidos registrados en `KNOWN_ISSUES.md` y riesgos abiertos.

## 6. Solicitud de Aprobación
Confirmación explícita requerida del usuario para cerrar la Etapa X y habilitar el inicio de la Etapa X+1.
```
