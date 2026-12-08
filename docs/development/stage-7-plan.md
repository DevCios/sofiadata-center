# Plan de la Etapa 7 — Gestión Avanzada

- **Estado:** `IN_PROGRESS`. El usuario autorizó iniciarla y aprobó el plan el 2026-12-05. S7.1 a S7.5 implementados (ver `PROJECT_STATUS.md`). S7.2 deja fuera los adjuntos (`S7-006`). S7.3 usa ADR-0010, S7.4 usa ADR-0011 y S7.5 usa ADR-0012, los tres aceptados el 2026-12-06. S7.5 entrega playbooks desde la biblioteca de SOFIA DATA en vez de `ansible-pull` desde Git (ADR-0012), y su prueba en un Linux real sigue pendiente (`S7-025`).
- **ADR asociado:** [ADR-0009](../adr/ADR-0009-network-monitoring-agent-probe.md), **Aceptado** (aprobado por el usuario el 2026-12-05).
- **Etapa previa:** Etapa 6 cerrada con pendientes declarados (criterios 2 y 5 en Windows real). Ver su [informe de cierre](./stage-6-closure-report.md).

## 1. Objetivo

Llevar SOFIA DATA de un RMM de endpoints a uno que también cubra:

- la red de cada sucursal;
- la atención de incidencias con SLA;
- informes para el cliente;
- el ciclo de vida de los activos.

Todo debe funcionar sin abrir puertos en la red del cliente.

## 2. Alcance

**Entra:**

- **Monitoreo de red.** Dispositivos de red por sucursal: routers, switches, impresoras, puntos de acceso y UPS. Para cada uno:
  - disponibilidad (ICMP);
  - SNMP v2c/v3: uptime, interfaces, tráfico y errores, y tóner en impresoras;
  - alertas de caída y de umbral, sobre el motor de alertas actual.
- **Service Desk.** Tickets por empresa:
  - se crean a mano o desde una alerta;
  - prioridad y SLA (respuesta y resolución) con calendario laboral;
  - asignación a técnicos, comentarios y adjuntos acotados;
  - escalado por vencimiento;
  - auditoría de cada cambio.
- **Reportes.** Informes por empresa o sucursal:
  - disponibilidad de equipos y red;
  - cumplimiento de parches;
  - inventario;
  - tickets y SLA.

  En CSV y HTML imprimible, a demanda o programados con Celery Beat. Se guardan para descarga.
- **Ciclo de vida de activos:**
  - estado (en stock, asignado, en reparación, retirado);
  - responsable;
  - garantía y fecha de compra;
  - avisos de garantía por vencer.

  Cubre tanto endpoints enrolados como activos sin agente.
- **Automatización Linux con Ansible.** `ansible-pull` local en equipos Linux enrolados, como job tipado y firmado, sin SSH entrante. Tendrá su propio ADR antes de implementarse.
- **Optimización SRE:**
  - índices y planes de consulta de las tablas de series temporales;
  - retención de métricas;
  - métricas Prometheus del API;
  - prueba de carga básica de heartbeats.

**Queda fuera:**

- descubrimiento automático de topología (LLDP/CDP) y NetFlow;
- configuración de equipos de red (backup o push de configuraciones);
- portal del cliente final;
- correo entrante a ticket;
- facturación;
- Wazuh y Defender (Etapa 8).

## 3. Requisitos

- **Seguridad:**
  - credenciales SNMP v3 y comunidades v2c cifradas en reposo (Fernet, como el MFA);
  - las credenciales solo viajan al agente sonda, dentro del payload firmado;
  - RLS en todas las tablas nuevas;
  - alcance por sucursal en red, tickets, reportes y activos;
  - permisos nuevos: `network:*`, `tickets:*`, `reports:*` y `assets:*`;
  - auditoría.
- **Operación:**
  - el sondeo SNMP nunca bloquea el heartbeat ni los jobs del agente;
  - un equipo de red sin sonda activa se muestra como "sin sonda", no como caído;
  - los reportes programados son idempotentes.
- **Rendimiento:** una sonda debe poder sondear al menos 200 dispositivos cada 60 s. Se demostrará con una prueba de carga en S7.1, no se da por supuesto.

## 4. Diseño (resumen)

- **Monitoreo de red (ADR-0009):**
  - el agente Go de un equipo de la sucursal, marcado como **sonda**, recibe por el canal firmado la lista de objetivos y credenciales;
  - sondea ICMP y SNMP con una librería Go (`gosnmp`), en una goroutine propia con límites de concurrencia y de tiempo;
  - envía muestras firmadas a `/agent/network/samples`;
  - el backend evalúa umbrales y reutiliza `alerts`.
- **Service Desk:**
  - módulo `tickets`: tickets, comentarios y eventos de SLA;
  - una tarea de Beat cada minuto marca vencimientos y escala;
  - una alerta crítica puede abrir un ticket según una política por empresa.
- **Reportes:**
  - módulo `reporting` con generadores puros, uno por tipo de informe, que reciben el contexto de seguridad;
  - tabla `report_runs` con el archivo generado y su hash;
  - programación con Beat.
- **Activos:** módulo `assets`. Enlaza opcionalmente con `devices` y con `network_devices`.
- **Consola:** secciones nuevas de Red, Tickets, Reportes y Activos.

## 5. Sprints (orden propuesto)

| Sprint | Contenido | Verificación |
| :--- | :--- | :--- |
| **S7.1** | Monitoreo de red: dispositivos de red, sonda en el agente (ICMP + SNMP v2c/v3), muestras, alertas y vista en consola. | `go test` con un agente SNMP simulado, `pytest`, RLS live, E2E y prueba de carga de la sonda |
| **S7.2** | Service Desk: tickets, SLA con calendario laboral, escalado, ticket desde alerta y consola. | `pytest` (cálculo de SLA con husos y festivos), RLS live, E2E |
| **S7.3** | Reportes: disponibilidad, parches, inventario y SLA en CSV/HTML, a demanda y programados. | `pytest`, E2E de generación y descarga |
| **S7.4** | Ciclo de vida de activos y avisos de garantía. | `pytest`, RLS live, E2E |
| **S7.5** | Automatización Linux con Ansible (`ansible-pull`, job tipado). Requiere su propio ADR. | `go test`, prueba en un Linux real |
| **S7.6** | Optimización SRE, retención, métricas Prometheus e informe de cierre. | Planes de consulta, prueba de carga e informe |

## 6. Dependencias

- Etapas 3 (alertas), 5 (jobs firmados) y 6 (patrón de acciones tipadas).
- **Para S7.1:** un equipo con el agente en una red con al menos un dispositivo SNMP (router, switch o impresora). Sin él, S7.1 solo se verifica con un agente SNMP simulado.
- **Para S7.5:** un equipo Linux de pruebas.

## 7. Riesgos

- **Credenciales SNMP en el equipo sonda.** Si el equipo se compromete, se exponen. Mitigación: preferir SNMP v3 en modo authPriv, comunidades de solo lectura, credenciales solo en memoria y revocación de la sonda al revocar el equipo.
- **Falsas caídas cuando la sonda está apagada.** Mitigación: estado "sin sonda" y una sonda secundaria opcional por sucursal.
- **Crecimiento de las series temporales de red.** Mitigación: agregados por hora y retención configurable (S7.6).
- **Alcance de la etapa muy amplio.** Mitigación: cada sprint es entregable por sí solo, y S7.5 y S7.6 pueden reordenarse.

## 8. Criterios de aceptación

1. Un equipo enrolado actúa como sonda y reporta disponibilidad e interfaces de un dispositivo SNMP real de su red.
2. Una caída del dispositivo genera una alerta y, si la política lo indica, un ticket.
3. Las credenciales SNMP no aparecen en claro en la base de datos, en los logs ni en las respuestas de la API.
4. Los tickets calculan correctamente el vencimiento de SLA con calendario laboral y husos horarios, y escalan al vencer.
5. Un reporte programado se genera una sola vez por periodo y respeta el alcance del usuario.
6. Los activos sin agente se gestionan con el mismo aislamiento por empresa y sucursal.
7. RLS live demuestra el aislamiento en todas las tablas nuevas.
8. CI (backend, frontend, seguridad y E2E) en verde.
