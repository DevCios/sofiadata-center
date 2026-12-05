# Plan de la Etapa 6 — Software y Patch Management

- **Estado:** `COMPLETED` con pendientes declarados (criterios 2 y 5 en Windows real) — cerrada al autorizar el usuario la Etapa 7 el 2026-12-05. Ver [informe de cierre](./stage-6-closure-report.md).
- **ADR asociado:** [ADR-0008](../adr/ADR-0008-software-and-patch-actions.md) (Aceptado el 2026-12-04)

## 1. Objetivo
Gestionar de forma centralizada, auditada y multiempresa las aplicaciones (WinGet) y las
actualizaciones de Windows de los equipos enrolados, con aprobación y verificación posterior.

## 2. Alcance
**Entra:**
- Inventario real de software instalado y de actualizaciones pendientes/instaladas.
- Catálogo de aplicaciones por empresa (paquetes WinGet, versión opcional fijada).
- Despliegues de instalar / actualizar / desinstalar a equipos o sucursales.
- Escaneo de Windows Update, aprobación de parches (por KB y por clasificación) y despliegue.
- Ventanas de mantenimiento y reinicios programados con aviso al usuario.
- Reporte de cumplimiento por empresa / sucursal / equipo.

**Queda fuera:** repositorio privado de paquetes, MSI propios, Linux/macOS (Etapa 7),
WSUS/Intune, actualizaciones de drivers y firmware, rollback automático de parches.

## 3. Requisitos
- Funcionales: los del alcance; cada despliegue tiene estado por equipo
  (`pending`, `running`, `succeeded`, `failed`, `verified`, `not_applicable`).
- Seguridad: acciones tipadas sin shell (ADR-0008); aprobación de doble persona heredada de la
  Etapa 5; restricción por sucursal; RLS en todas las tablas nuevas; auditoría de cada aprobación,
  despliegue y reinicio.
- Operación: ninguna acción bloquea el heartbeat; reinicios solo en ventana de mantenimiento.
- Rendimiento: inventario de software comprimido y enviado solo cuando cambia (hash).

## 4. Diseño (resumen)
- **Agente 0.4.0:** colector de software (registro `Uninstall` 64/32 bits + `winget list`),
  colector de parches (COM `Microsoft.Update.Session`), ejecutores tipados `software`, `patch`,
  `reboot`; aviso de reinicio por `WTSSendMessageW`.
- **Backend:** módulo `software` (catálogo, despliegues, parches, cumplimiento) que crea
  ejecuciones en `automation_job_runs` con `kind`; migraciones `0006_stage6_patch_state_rls` (S6.1) y `0007_stage6_software_rls` (S6.2). El agente que entiende acciones tipadas es la 0.5.0.
- **Consola:** pestaña Software (catálogo, despliegues, inventario por equipo) y pestaña Parches
  (pendientes, aprobación, ventanas, cumplimiento).

## 5. Sprints
| Sprint | Contenido | Verificación |
| :--- | :--- | :--- |
| **S6.1** ✅ implementado | Inventario de software y parches en el agente; almacenamiento y vista por equipo. | `go test`, `pytest`, RLS live ✅ · prueba en Windows real pendiente |
| **S6.2** ✅ implementado | Catálogo y despliegues WinGet (instalar/actualizar/desinstalar) con `kind` tipado, aprobación y verificación posterior. | `go test`, `pytest`, RLS live ✅ · consola, E2E y Windows real pendientes |
| **S6.3** ✅ implementado | Windows Update: aprobación por KB/clasificación, despliegue por sucursal, ventanas de mantenimiento y reinicios con aviso. | `go test`, `pytest`, RLS live ✅ · Windows real pendiente |
| **S6.4** ✅ implementado | Reporte de cumplimiento, consola completa, documentación e [informe de cierre](./stage-6-closure-report.md). | `pytest`, RLS live, `next build` ✅ · E2E escrito (sin ejecutar) · cierre pendiente de aprobación |

## 6. Dependencias
- Etapa 5 cerrada (canal firmado, aprobaciones, expiración de ejecuciones).
- **Un equipo Windows 10/11 de pruebas** con el agente instalado como servicio y App Installer
  (WinGet) presente. Sin él, S6.1–S6.3 solo pueden verificarse con pruebas unitarias.

## 7. Riesgos
Ver ADR-0008: WinGet bajo `LocalSystem`, instaladores no silenciosos, duración de Windows Update y
ausencia de equipo de pruebas. Además: reinicios fuera de horario si la zona horaria de la ventana
no coincide con la del equipo (se guardará la zona horaria por ventana).

## 8. Criterios de aceptación
1. El inventario de un equipo Windows real muestra su software instalado y sus parches pendientes.
2. Un despliegue WinGet aprobado instala un paquete en un equipo real y queda `verified`.
3. Un despliegue no aprobado nunca llega al agente; nadie aprueba su propio despliegue.
4. Un usuario restringido a una sucursal no ve ni despliega en equipos de otra.
5. Un parche aprobado se instala en un equipo real y el reinicio ocurre solo dentro de la ventana.
6. Un agente rechaza acciones con argumentos inválidos o `kind` desconocido.
7. RLS live demuestra aislamiento entre empresas en todas las tablas nuevas.
8. CI (backend, frontend, seguridad) en verde y E2E de los flujos principales.
