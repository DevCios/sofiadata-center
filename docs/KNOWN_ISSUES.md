# Problemas Detectados, Limitaciones y Pendientes — SOFIA DATA

- **Última actualización:** 2026-12-04
- **Etapa:** Etapa 5 cerrada (`COMPLETED`); Etapa 6 pendiente

---

## 1. Problemas y Brechas Detectadas en la Inspección Inicial (Entorno y Repositorio)

| ID | Severidad | Hallazgo | Impacto | Acción Recomendada |
| :--- | :---: | :--- | :--- | :--- |
| `ENV-001` | **Resuelto** | Repositorio Git inicializado en rama `main` con `.gitignore` y `.env.example` (pendiente solo vincular remoto GitHub). | Trazabilidad local activa. | Configurar remoto GitHub y protección de rama `main`. |
| `ENV-002` | **Alta** | `Docker` y `Docker Compose` no están instalados en la máquina local. | Impide levantar PostgreSQL 16 + Redis 7.4 localmente y ejecutar pruebas de integración RLS en Etapa 1. | Instalar Docker Desktop/Engine + Compose v2 (o definir servidor de desarrollo remoto) antes de comenzar Etapa 1. |
| `ENV-003` | **Media** | Python local instalado es `3.10.0` (alcanza EOL en octubre 2026). | Riesgo de incompatibilidad con tipado moderno/dependencias y pérdida de parches de seguridad. | Actualizar entorno local a **Python 3.12+ LTS** y fijar `3.12` en Docker/CI. |
| `ENV-004` | **Baja (Etapa 1) / Alta (Etapa 2)** | Toolchain de `Go` no está instalado localmente. | Ninguno en Etapa 1; bloqueante al iniciar Etapa 2 (Endpoint Agent). | Instalar `Go 1.24+` antes del arranque de Etapa 2. |

---

## 2. Riesgos de Licencias y Cumplimiento Declarados

| ID | Severidad | Descripción | Mitigación Planificada |
| :--- | :---: | :--- | :--- |
| `LIC-001` | **Alta** | **Zabbix Agent 2 / Server** usa licencia **AGPLv3** (Zabbix 7.0+). | Aislamiento estricto ([ADR-0005](./adr/ADR-0005-endpoint-agent-supervisor-isolation.md)): jamás fusionar ni modificar su código; ejecutar e instalar como proceso/servicio oficial independiente. |
| `LIC-002` | **Media** | **Redis 7.4+** usa licencias RSALv2 / SSPLv1 (no OSI permisivas tradicionales). | Se mantiene Redis como stack oficial aprobado; si validación legal requiere licencia 100% OSI permisiva para despliegue comercial, evaluar migración transparente a **Valkey** (BSD-3-Clause) vía ADR. |
| `LIC-003` | **Media** | **Ansible** (GPLv3, Etapa 7) y **Wazuh** (GPLv2, Etapa 8) son copyleft. | Integración exclusivamente por procesos externos / APIs detrás de adaptadores desacoplados ([ADR-0006](./adr/ADR-0006-rmm-integrations-adapter-pattern.md)). |

---

## 3. Integraciones Externas Declaradas como Pendientes

Conforme a la regla de honestidad operativa de `sofia-data-engineering`, las siguientes integraciones **no existen todavía** y no se simularán en producción:

- **Zabbix Agent 2 / Monitoring Bridge:** implementado en Etapa 3.
- **MeshCentral / MeshAgent / Remote Access Bridge:** **parcial** (Etapa 4). Existen el plano de control (sesiones, políticas, consentimiento, auditoría) y el adaptador, pero no hay sesión remota real: ver `S4-001`.
- **PowerShell 7 Execution Runner:** implementado en Etapa 5.
- **WinGet / Windows Update Orchestration:** implementados en S6.2 y S6.3, sin probar en un Windows real.
- **Ansible & SNMP Network Monitoring:** `PENDIENTE` (Etapa 7).
- **Wazuh & Microsoft Defender (SOFIA DATA SECURITY):** `PENDIENTE` (Etapa 8; explícitamente excluido del MVP RMM).
- **Certificado de Code Signing (Windows EV/OV) para MSI y binario Go:** `PENDIENTE` de provisión comercial antes de producción/piloto en Etapa 2.

---

## 4. Pendientes al cierre de la Etapa 5 (2026-12-04)

| ID | Severidad | Pendiente | Acción |
| :--- | :---: | :--- | :--- |
| `S5-001` | **Media** | ADR-0007 sigue en estado Propuesto. | Aprobación formal del usuario. |
| `S5-002` | **Media** | Diálogo de consentimiento (`WTSSendMessageW`) y heartbeat durante jobs largos sin probar en Windows real. | Prueba manual en un equipo Windows enrolado. |
| `S5-003` | **Baja** | Playwright E2E y `go test -race` no re-ejecutados tras las correcciones del 2026-12-04. | Ejecutar antes del piloto. |
| `S5-004` | **Baja** | El agente recibe una ejecución por ciclo de sondeo (≈ 30 s). | Evaluar sondeo inmediato tras completar un job si hay colas largas. |

## 5. Etapa 6 — Sprint S6.1 (2026-12-04)

| ID | Severidad | Pendiente | Acción |
| :--- | :---: | :--- | :--- |
| `S6-001` | ~~Media~~ **Mitigado** | Colector de software y escaneo de Windows Update probados en un Windows real (`DESKTOP-DO5T73H`, agente 0.4.0, 2026-12-04: 46 programas, 3 parches pendientes). | Repetir con el agente 0.6.0. |
| `S6-002` | **Baja** | No se recogen aplicaciones instaladas por usuario (HKU) ni apps de Microsoft Store. | Evaluar en S6.2 junto con `winget list`. |
| `S6-003` | **Baja** | El inventario de software se guarda como JSONB; no hay consultas por aplicación en toda la flota. | Normalizar si S6.2/S6.4 lo necesitan. |
| `AUTH-001` | **Resuelto** | Códigos de recuperación MFA utilizables y visibles al activar MFA (2026-12-04). | — |
| `DEP-001` | **Media** | Las dependencias Python solo tienen rangos, sin archivo de bloqueo: cada build puede instalar versiones nuevas (así llegó `opentelemetry-api` 1.46 y rompió la API). | Generar un lockfile o archivo de restricciones (`pip-tools`/`uv`) y usarlo en Docker y CI. |
| `S4-001` | **Alta** | Acceso remoto sin conexión real (detectado 2026-12-04 al probar en Windows): MeshCentral solo arranca con el perfil `remote` y no está publicado tras NGINX; `MESHCENTRAL_BASE_URL` vacío (no se genera enlace); no se instala MeshAgent en los equipos; el enlace usa el UUID del dispositivo en vez del `nodeid` de MeshCentral y una firma HMAC propia que MeshCentral no valida. | Planificar y aprobar la integración real: MeshCentral tras NGINX, grupo por empresa, instalación de MeshAgent, mapeo dispositivo↔nodeid y login tokens de MeshCentral. |
| `S6-004` | **Media** | WinGet bajo `LocalSystem` sin probar en un Windows real (localización de `winget.exe`, instaladores que ignoran el modo silencioso, columnas de `winget list` truncadas que dejan la versión vacía). | Desplegar un paquete pequeño en el equipo de pruebas con el agente 0.5.0. |
| `S6-005` | **Media** | Instalación de Windows Update y reinicio sin probar en un Windows real (COM bajo `LocalSystem`, duración, diálogo de aviso, `shutdown.exe`). | Desplegar un parche de definiciones con ventana abierta en el equipo de pruebas con el agente 0.6.0. |
| `S6-007` | ~~Media~~ **Resuelto** | El E2E no tenía configuración ni job de CI y dependía del secreto TOTP del administrador real. Ahora usa `tests/e2e/playwright.config.ts`, un stack desechable (`docker-compose.e2e.yml`) con superadmin de prueba y `.github/workflows/ci-e2e.yml`. Ejecutado en local el 2026-12-05: 2/2. | Confirmar el primer run en GitHub Actions. |
| `S6-006` | **Baja** | Si el usuario pospone el reinicio, no se reprograma: el equipo queda `reboot_pending` hasta un nuevo despliegue o un reinicio manual. | Valorar en S6.4 un reintento dentro de la misma ventana. |

## 6. Etapa 7 — Sprint S7.1 (2026-12-05)

| ID | Severidad | Descripción | Acción |
| :--- | :--- | :--- | :--- |
| `S7-001` | **Media** | La sonda no se ha probado en un Windows real ni contra un equipo SNMP físico. El ICMP de Windows (`IcmpSendEcho` de `iphlpapi.dll`) solo está compilado y revisado, no ejecutado. SNMP v2c y v3 authPriv sí se probaron contra net-snmp 5.9.4 en contenedor. | Designar como sonda el equipo de pruebas con el agente 0.7.0 y añadir un router, switch o impresora de su red. |
| `S7-002` | **Baja** | En Linux y macOS el agente no hace ICMP (sin sockets raw ni privilegios). Un equipo de red sin credencial SNMP sondeado desde una sonda no Windows aparece siempre caído. | Usar sondas Windows (lo previsto en ADR-0009) o asignar credencial SNMP. Valorar ICMP sin privilegios en Linux si se necesitan sondas Linux. |
| `S7-003` | **Baja** | ICMP solo IPv4. Los equipos con dirección IPv6 dependen de SNMP. | Añadir `Icmp6SendEcho2` si aparece la necesidad. |
| `S7-004` | **Media** | `network_samples` no tiene retención: crece una fila por equipo y sondeo (con 60 s, unas 1 440 filas al día por equipo). | Retención y purga en S7.6, junto con las métricas de endpoints. |
| `S7-005` | **Baja** | El tráfico por interfaz se guarda como contadores del último sondeo; no se calculan tasas (bps) ni hay alertas de umbral de tráfico o errores. Las alertas de S7.1 son: equipo caído, consumible bajo y UPS en batería. | Calcular tasas por diferencia de contadores en S7.3 (reportes) si se requieren. |

## 7. Etapa 7 — Sprint S7.2 (2026-12-05)

| ID | Severidad | Descripción | Acción |
| :--- | :--- | :--- | :--- |
| `S7-006` | **Media** | Los tickets no admiten adjuntos, aunque el plan de la etapa los incluía ("adjuntos acotados"). Hacen falta almacenamiento, límite de tamaño y tipos permitidos, y análisis antimalware. | Decidir el almacenamiento (volumen o S3 compatible) en un ADR antes de implementarlos. |
| `S7-007` | **Baja** | Al cambiar la prioridad, los vencimientos se recalculan desde la apertura del ticket con los nuevos objetivos. El tiempo que el ticket pasó en espera antes del cambio no se vuelve a descontar, así que el nuevo vencimiento puede quedar antes de lo justo. Los incumplimientos ya marcados se mantienen. | Guardar los minutos de pausa acumulados y sumarlos al recalcular. |
| `S7-008` | **Media** | No hay notificaciones (correo, Teams) de asignación, vencimiento ni escalado. El escalado sube el nivel, asigna `escalated_to_user_id`, y queda en el historial y la auditoría. En la consola se ve con el filtro "Solo SLA vencido" y el resumen. | Canal de notificaciones común para alertas y tickets en un sprint posterior. |
| `S7-009` | **Baja** | El barrido de SLA y la creación automática de tickets corren con Celery Beat cada 60 s. Un incumplimiento o un ticket automático puede tardar hasta un minuto en aparecer. | Aceptado. |
| `S7-010` | **Baja** | El calendario laboral (huso, horario y feriados) es por empresa. Una sucursal en otro huso horario usa el de la empresa. | Calendario por sucursal si algún cliente lo necesita. |
| `S7-011` | **Baja** | El ticket y su alerta no se sincronizan: resolver la alerta no resuelve el ticket ni al revés. La consola muestra el estado de la alerta en el detalle del ticket. | Valorar una regla opcional de cierre conjunto. |
| `S7-012` | **Baja** | Solo las alertas críticas abren tickets automáticos, y solo las que nacen después de activar la opción. No hay reglas por métrica, sucursal o equipo. | Reglas de automatización configurables si se piden. |

## 8. Etapa 7 — Sprint S7.3 (2026-12-06)

| ID | Severidad | Descripción | Acción |
| :--- | :--- | :--- | :--- |
| `S7-013` | **Media** | Los reportes programados no se envían por correo: quedan guardados para descargarlos desde la consola durante 90 días. | Canal de notificaciones común (ver `S7-008`). |
| `S7-014` | **Media** | La disponibilidad de equipos se estima por franjas de 15 minutos con al menos una métrica recibida. Un equipo que envía latidos pero no métricas cuenta como no disponible, y las franjas anteriores a su alta no cuentan. | Aceptado para S7.3; revisar cuando haya histórico de latidos. |
| `S7-015` | **Baja** | Para un usuario restringido por sucursal, la lista de reportes se filtra y pagina en Python tras leer todos los reportes de la empresa (máximo 90 días de retención). | Guardar las sucursales del alcance en una columna indexable si el volumen lo exige. |
| `S7-016` | **Baja** | La generación a demanda es síncrona dentro de la petición (hasta 20 000 filas). En empresas grandes puede tardar varios segundos. | Pasarla a una tarea de Celery si se mide lentitud. |
| `S7-017` | **Baja** | Si Beat está detenido, los periodos perdidos no se recuperan: al volver se genera solo el siguiente (decisión de ADR-0010). | Aceptado. |
| `S7-018` | **Baja** | La consola no conoce las sucursales permitidas del usuario. Un técnico restringido que crea una programación sin sucursal recibe el error `SITE_REQUIRED` del API en vez de un formulario que la exija. | Exponer las sucursales permitidas en `/auth/me`. |
| `S7-019` | **Baja** | El inventario solo incluye lo que reporta el agente hoy (sistema, versión, arquitectura, núcleos de CPU, versión del agente y número de programas); no hay memoria, disco ni número de serie, ni reporte de tráfico de red (ver `S7-005`). | Ampliar con S7.4 (activos). |

## 9. Etapa 7 — Sprint S7.4 (2026-12-06)

| ID | Severidad | Descripción | Acción |
| :--- | :--- | :--- | :--- |
| `S7-020` | **Media** | Los avisos de garantía solo se ven en la sección Activos (resumen, filtro e historial). No llegan por correo ni aparecen en "Monitoreo y Alertas" (ADR-0011). | Canal de notificaciones común (ver `S7-008`). |
| `S7-021` | **Baja** | El umbral de "por vencer" es de 30 días para todas las empresas. | Hacerlo configurable por empresa si se pide. |
| `S7-022` | **Baja** | Los días de garantía se cuentan con la fecha UTC: en Lima (UTC−5) un aviso puede adelantarse hasta 5 horas respecto al cambio de día local. | Usar el huso de la empresa (el del Service Desk) si molesta. |
| `S7-023` | **Baja** | Los datos del activo (fabricante, modelo, serie) no se completan solos desde el inventario del agente, que hoy no reporta fabricante ni serie (ver `S7-019`). | Ampliar el inventario de hardware del agente. |
| `S7-024` | **Baja** | No hay importación masiva (CSV) de activos ni reporte de activos en el módulo de reportes. | Añadir ambos si los clientes migran desde hojas de cálculo. |

## 10. Etapa 7 — Sprint S7.5 (2026-12-06)

| ID | Severidad | Descripción | Acción |
| :--- | :--- | :--- | :--- |
| `S7-025` | **Alta** | El agente Linux con Ansible no se ha probado en una máquina Linux real con systemd: solo en contenedores (`go test` con ansible-core 2.19 real y E2E en Ubuntu 24.04). La unidad `installers/linux/sofia-endpoint-agent.service` es un ejemplo sin probar. | Probar en un Linux de pruebas (Ubuntu LTS y una RHEL compatible) antes de usarlo con clientes. |
| `S7-026` | **Media** | Un playbook es un único archivo YAML: no admite roles, `include_*`/`import_*`, `vars_files` ni plantillas en archivos aparte (ADR-0012). | `ansible-pull` desde Git u otro formato de paquete, con su propio ADR, si un cliente lo pide. |
| `S7-027` | **Media** | La validación del playbook no es un sandbox: corre como root y puede hacer lo mismo que un script (por ejemplo, `ansible.builtin.shell`). Protegen la biblioteca, la aprobación de otra persona, la firma y la auditoría. La simulación (`--check`) también requiere aprobación porque algunos módulos ignoran el modo de comprobación. | Aceptado (ADR-0012). Valorar una lista de módulos permitidos por empresa. |
| `S7-028` | **Baja** | El resultado estructurado sale de la salida estándar de Ansible (`PLAY RECAP` y líneas `fatal:`/`failed:`). Si una versión futura cambia ese formato, el agente informa el fallo sin resumen, con la salida completa en `stdout`. | Revisar al subir de versión de ansible-core. |
| `S7-029` | **Baja** | Los playbooks no se pueden editar, versionar ni borrar (ni en la consola ni en el API): para cambiar uno se crea otro. Cada job guarda una copia del playbook aprobado, así que un cambio futuro en la biblioteca no alteraría lo ya aprobado. | Edición con versiones y archivado, como en los scripts, si se pide. |
| `S7-030` | **Baja** | No hay programación recurrente de playbooks (cumplimiento continuo); cada ejecución se pide y se aprueba a mano. | Políticas programadas en un sprint posterior. |
| `S7-031` | **Media** | El límite de nginx para `/api/` (120 peticiones/min por IP, ráfaga de 40) es justo para la consola: al cambiar de empresa lanza unas 25 consultas casi a la vez (algunas dos veces), y una sesión rápida recibe `503`. En el E2E de S7.5, con las 7 suites seguidas desde una sola IP, hubo `503` en las 3 pasadas completas: Tickets falló en las 3 (pasó al repetirla sola), Activos en 2 y Red en 1 (pasó en las otras 2). En S7.4, con 6 suites, no ocurrió. También afectaría a varios técnicos detrás de la misma IP (NAT de oficina). | **Resuelto el 2026-12-07** (ADR-0013): límite por usuario verificado en la API (600/min), nginx solo como tope amplio por IP (1200/min, ráfaga 300, responde `429`), y presupuesto MFA que solo cuenta fallos. E2E completa 7/7. Queda abierto: las consultas duplicadas al cambiar de empresa. |
