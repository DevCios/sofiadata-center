# Plan de Validación — Piloto de ~100 Dispositivos

- **Estado:** Borrador de Etapa 0 (`IN_REVIEW`)
- **Última actualización:** 2026-12-03
- **Objetivo:** Definir criterios objetivos y medibles para validar comercial y técnicamente SOFIA DATA con **~100 endpoints reales** distribuidos en múltiples empresas antes de afirmar mayor capacidad de escala.

---

## 1. Escenario del Piloto

- **Empresas (Tenants):** 3 a 5 organizaciones distintas con sitios y departamentos diferenciados.
- **Dispositivos:** ~100 equipos Windows (mezcla de escritorios, laptops detrás de NAT/oficinas remotas y servidores Windows).
- **Duración mínima de observación continua:** 14 días corridos en entorno de producción/piloto controlado.

---

## 2. Matriz de Validación Cuantitativa

| Dimensión | Métrica a Medir | Criterio Objetivo del Piloto | Evidencia Requerida |
| :--- | :--- | :--- | :--- |
| **Aislamiento Multi-Tenant** | Fugas de datos entre tenants | **0** incidentes en pruebas automatizadas y auditoría manual | Reporte de `tests/security/` + revisión de `audit_logs`. |
| **Enrolamiento y Revocación** | Tasa de enrolamiento limpio / revocación efectiva | 100% de dispositivos revocados rechazados en `< 1` ciclo de heartbeat | Logs de API + pruebas de revocación real. |
| **Consumo del Agente Go** | CPU y RAM en reposo (Windows) | Medido y documentado (objetivo inicial: `< 1%` CPU promedio en idle, `< 50 MB` RSS para el supervisor Go) | Profiling real en Windows (PerfMon / `pprof`). |
| **Heartbeats y Estado** | Procesamiento estable de ~100 heartbeats/min | Latencia P95 `< 200 ms`, detección de offline consistente | Métricas API/DB + logs estructurados. |
| **Monitoreo (Etapa 3)** | Recepción de CPU/RAM/Disco/Servicios | Datos continuos sin pérdida silenciosa y alertas disparadas correctamente | Dashboards + historial de alertas. |
| **Acceso Remoto (Etapa 4)** | Sesiones MeshCentral detrás de NAT | Conexión exitosa sin abrir RDP/WinRM/SSH; 100% de sesiones auditadas | Registros en `remote_sessions` y `audit_logs`. |
| **Automatización (Etapa 5)** | Ejecución individual y masiva PowerShell 7 | Idempotencia verificada, timeouts respetados, aprobaciones registradas | Historial de ejecución + auditoría. |
| **Recuperación ante Fallos** | Reinicio de API/DB/Worker y prueba de restore de backup | Recuperación automática de agentes tras caída de red/servidor + restore PostgreSQL verificado dentro de RTO | Acta de simulacro de backup/restore. |

> **Regla de veracidad:** No se afirmará soporte para 500, 1.000 o más dispositivos hasta ejecutar benchmarks reproducibles y pruebas de carga dedicadas que lo demuestren empíricamente.
