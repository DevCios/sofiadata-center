# ADR-0010 — Reportes: almacenamiento y alcance de los reportes programados

- **Estado:** Aceptado (aprobado por el usuario el 2026-12-06)
- **Fecha:** 2026-12-05
- **Sprint:** S7.3 ([plan de la Etapa 7](../development/stage-7-plan.md))

## Contexto

S7.3 añade reportes de disponibilidad, cumplimiento de parches, inventario y tickets/SLA:

- en CSV y en HTML imprimible;
- a demanda o programados con Celery Beat;
- guardados para descarga.

El plan ya fija un módulo `reporting` con generadores puros y una tabla `report_runs` con el archivo y su hash. Quedan dos decisiones abiertas:

1. dónde se guardan los archivos;
2. con qué alcance se ejecuta un reporte programado, si nadie lo pide en ese momento.

El criterio de aceptación 5 exige que un reporte programado se genere una sola vez por periodo y respete el alcance del usuario.

## Problema

- Un reporte contiene datos de la empresa. Si se guarda o se descarga sin aplicar el alcance por sucursal y por permiso, se filtran datos a quien no debe verlos.
- Un reporte programado corre en un worker, sin sesión ni usuario.
- El almacenamiento no debe añadir infraestructura nueva al MVP.

## Alternativas

**Almacenamiento:**

1. **En PostgreSQL** (`bytea` en `report_runs`). Tiene la misma RLS, las mismas copias de seguridad y la misma transacción que el registro. Su coste es el tamaño de la base: se mitiga con límite de tamaño y retención.
2. **Volumen de archivos o almacenamiento S3 compatible.** Escala mejor, pero añade un componente, otra copia de seguridad y un control de acceso aparte, sin RLS.

**Alcance de los programados:**

1. **Ejecutar con el alcance de plataforma**, sin restricciones. Es simple, pero un técnico restringido a una sucursal podría programar un reporte de toda la empresa.
2. **Ejecutar con el alcance del dueño de la programación** (quien la creó), recalculado en cada ejecución: membresía activa, permisos del rol y sucursales permitidas en ese momento.

## Decisión

- **Almacenamiento en PostgreSQL (alternativa 1):**
  - límite de 10 MB y 20 000 filas por archivo;
  - retención de 90 días (purga diaria con Beat);
  - SHA-256 del contenido guardado y devuelto en la descarga.
- **Alcance del dueño, recalculado al ejecutar (alternativa 2):**
  - si el dueño ya no está activo, perdió la membresía, o perdió el permiso del reporte o la sucursal, la ejecución queda como fallida con el motivo y la programación se desactiva;
  - todo queda auditado.
- **Visibilidad de cada ejecución:**
  - se guarda el conjunto de sucursales con el que se generó (`scope_site_ids`, nulo si fue de toda la empresa);
  - un usuario restringido solo ve y descarga ejecuciones cuyo alcance está dentro de sus sucursales;
  - además necesita el permiso del tipo de reporte.
- **Una sola ejecución por periodo:**
  - restricción única `(schedule_id, scheduled_for)`;
  - selección `FOR UPDATE SKIP LOCKED`;
  - si el servicio estuvo parado, se ejecuta solo el último periodo vencido y no se rellenan los anteriores.
- **Descargas siempre como adjunto,** con `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'` y `nosniff`. El HTML no se interpreta en el origen de la API.
- **Seguridad del contenido:**
  - CSV con BOM UTF-8 y neutralización de fórmulas: las celdas que empiezan por `=`, `+`, `-`, `@`, tabulador o retorno de carro llevan un apóstrofo delante;
  - HTML generado con escape de todo dato y sin JavaScript.
- **Permisos nuevos:**
  - `reports:read`: generar a demanda, listar y descargar, dentro del alcance;
  - `reports:manage`: programar y borrar.

  Cada tipo exige además el permiso de su fuente:

  | Tipo | Permiso de la fuente |
  | :--- | :--- |
  | Disponibilidad | `devices:read`, y `network:read` para la parte de red |
  | Parches e inventario | `monitoring:read` |
  | Tickets | `tickets:read` |

## Justificación

PostgreSQL ya tiene RLS, copias de seguridad y transacciones. Un reporte de una empresa del MVP pesa kilobytes o pocos megabytes.

Ejecutar con el alcance del dueño es lo único que mantiene la regla de que nadie obtiene, programando, datos que no podría consultar en la consola.

## Consecuencias

- La base crece con los reportes guardados. La retención y el límite de tamaño lo acotan.
- Un reporte programado puede dejar de generarse si su dueño cambia de rol. Se ve en la consola (estado y motivo) y en la auditoría.
- No hay envío por correo: no existe aún un canal de notificaciones (ver `S7-008`).

## Riesgos

- **Reportes muy grandes en empresas con miles de equipos.** Mitigación: límite de filas y error claro. Si se necesita, mover el archivo a almacenamiento de objetos sin cambiar la API.
- **Generación síncrona a demanda.** Un reporte grande retiene la petición. Mitigación: los límites; y, si hiciera falta, pasar la generación a demanda a Celery.
