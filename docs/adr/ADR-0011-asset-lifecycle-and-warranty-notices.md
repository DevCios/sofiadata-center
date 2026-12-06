# ADR-0011 — Ciclo de vida de activos y avisos de garantía

- **Estado:** Aceptado (aprobado por el usuario el 2026-12-06)
- **Fecha:** 2026-12-06
- **Sprint:** S7.4 ([plan de la Etapa 7](../development/stage-7-plan.md))

## Contexto

S7.4 añade el registro de activos de TI de cada empresa: equipos con agente, equipos de red y activos sin agente (monitores, teléfonos, periféricos, equipos en almacén). Cada activo tiene estado (en stock, asignado, en reparación, retirado), responsable, fecha y coste de compra, garantía y avisos de garantía por vencer. El criterio de aceptación 6 exige que los activos sin agente tengan el mismo aislamiento por empresa y sucursal que el resto.

## Problema

1. **Avisos de garantía.** La tabla `alerts` exige un equipo enrolado o un equipo de red (`ck_alerts_single_subject`), y su ciclo (métrica, umbral, autorresolución) no encaja con una fecha de garantía. Un monitor sin agente no puede tener una alerta hoy.
2. **Alcance por sucursal.** Un activo en almacén central puede no tener sucursal. Hay que decidir quién lo ve.
3. **Enlace con equipos.** Un activo puede corresponder a un equipo enrolado o a un equipo de red, que tienen su propio ciclo (revocación, borrado).

## Alternativas

**Avisos de garantía:**

- **A. Ampliar `alerts` con `asset_id`.** Los avisos aparecerían en "Monitoreo y Alertas" y podrían convertirse en tickets con el flujo existente. Pero obliga a cambiar la restricción de sujeto único, las consultas de alertas (que unen con `devices` para el nombre y el alcance por sucursal) y la autorresolución. Riesgo alto de regresión en un módulo estable.
- **B. Estado de aviso en el propio activo.** Una tarea periódica de Celery Beat calcula `warranty_state` (`none` sin fecha o retirado, `ok`, `expiring`, `expired`) y registra cada cambio en el historial del activo y en la auditoría. La consola muestra un resumen y un filtro "garantía por vencer". Sin notificaciones externas.
- **C. Tabla genérica de notificaciones.** Resolvería también `S7-008` (avisos de tickets), pero es un subsistema nuevo (canales, preferencias, lectura) fuera del alcance del sprint.

**Alcance por sucursal:**

- **A. Activos sin sucursal visibles para todos.** Filtraría activos de otras sucursales a técnicos restringidos.
- **B. Activos sin sucursal solo para usuarios sin restricción.** Igual que los tickets sin sucursal en S7.2.

**Enlace con equipos:**

- **A. Copiar los datos del equipo al activo.** Se desincronizan.
- **B. Clave foránea compuesta opcional, única por activo**, con `ON DELETE SET NULL (columna)` como en tickets: borrar el equipo conserva el activo y solo quita el enlace.

## Decisión

- Avisos de garantía con la **alternativa B**: `assets.warranty_state` calculado por la tarea `rmm_core.assets.warranty_sweep` (Celery Beat, cada hora; el cambio de día, en UTC, se detecta en la siguiente pasada) y también al crear, editar o cambiar de estado un activo. El umbral es de 30 días, fijo en esta versión. La entrada en "por vencer" y en "vencida" se registra una sola vez en `asset_events` y en la auditoría. Un activo retirado no genera avisos.
- Alcance con la **alternativa B**: un usuario restringido por sucursal solo ve y gestiona activos de sus sucursales y no puede crear activos sin sucursal.
- Enlace con la **alternativa B**: `device_id` y `network_device_id` opcionales, excluyentes entre sí y únicos (un equipo, un activo). Si el activo no indica sucursal, hereda la del equipo enlazado.
- Ciclo de vida con transiciones validadas: en stock ↔ asignado ↔ en reparación, y retirado desde cualquiera de ellos. Retirado es final (el activo queda como registro histórico). Asignado exige responsable; volver a stock lo limpia.
- El responsable es texto libre (nombre y correo opcional), porque suele ser un empleado del cliente sin cuenta en SOFIA DATA, más un departamento opcional.
- Permisos `assets:read` (todos los roles de empresa), `assets:write` (técnico, operador y administrador de empresa) y `assets:manage` (operador y administrador de empresa; borrar activos).

## Justificación

La alternativa B para los avisos entrega el requisito del plan sin tocar `alerts` ni el motor de umbrales, y deja la puerta abierta a la alternativa C cuando se aborde `S7-008`, que podrá leer `warranty_state` o los eventos del activo. El alcance y el enlace siguen exactamente los patrones ya probados en tickets (S7.2), con el mismo modelo de RLS y claves compuestas.

## Consecuencias

- Los avisos de garantía no aparecen en "Monitoreo y Alertas" ni abren tickets automáticos; se ven en la sección Activos.
- No hay correo ni otra notificación externa hasta que exista un canal común (`S7-008`).
- El umbral de 30 días no es configurable por empresa en esta versión.

## Riesgos

- Un aviso puede llegar hasta una hora tarde respecto al cambio de día. Aceptado.
- Si Beat está detenido, los avisos no se actualizan; la consola calcula además "por vencer" con la fecha actual al filtrar, así que la lista sigue siendo correcta aunque el historial se retrase.
