# ADR-0008 — Acciones tipadas de software y parches sobre el canal de jobs firmados

- **Estado:** Aceptado (aprobado por el usuario el 2026-12-04)
- **Fecha:** 2026-12-04

## Contexto
La Etapa 6 debe instalar, actualizar y desinstalar aplicaciones con WinGet y aplicar
actualizaciones de Windows Update, con aprobación, despliegue por sucursal y reinicios programados.
La Etapa 5 ya ofrece un canal de jobs firmados con Ed25519 (ADR-0007), aprobación de doble persona,
expiración de ejecuciones y restricción por sucursal.

## Problema
Cómo ordenar al agente operaciones de software sin abrir la puerta a ejecución arbitraria y sin
duplicar el motor de jobs.

## Alternativas
1. **Scripts PowerShell de plataforma en la biblioteca de automatización** que llamen a `winget`.
   Reutiliza todo, pero el identificador del paquete viaja como parámetro de un script con shell:
   superficie de inyección y resultados difíciles de interpretar (texto libre).
2. **Canal y tablas propios para software** (nuevo endpoint de sondeo, nueva firma).
   Aislamiento total, pero duplica sondeo, firma, expiración, aprobaciones y auditoría.
3. **Acciones tipadas sobre el canal de jobs firmados existente** (recomendada).
   El payload firmado añade `kind` (`script` por defecto, `software`, `patch`, `reboot`) y argumentos
   estructurados. El agente ejecuta cada `kind` con código propio, sin shell: `winget.exe` con
   `argv` fijo y la API COM de Windows Update desde un script **embebido en el binario del agente**,
   nunca enviado por el servidor.

## Decisión
Adoptar la alternativa 3:
- Nuevo módulo `software` (catálogo, despliegues, estado de parches) que crea ejecuciones en el
  motor de automatización con `kind` tipado; aprobación, firma, expiración y alcance por sucursal
  se heredan sin cambios.
- Argumentos validados en el servidor y de nuevo en el agente: ID de paquete WinGet
  `^[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}$`, versión opcional, KB `^KB\d{6,8}$`.
- Instalación siempre con `--scope machine --silent --accept-source-agreements
  --accept-package-agreements --disable-interactivity` y origen fijo `winget`.
- Verificación posterior: tras cada acción el agente vuelve a inventariar y el servidor marca el
  despliegue como verificado solo si el inventario refleja el cambio.
- Reinicios solo dentro de una ventana de mantenimiento del despliegue, con aviso previo al usuario
  de la sesión de consola y posibilidad de posponer.

## Justificación
Reutiliza los controles ya verificados en la Etapa 5, elimina el shell del camino de datos de
software y produce resultados estructurados para reportes de cumplimiento.

## Consecuencias
- El agente sube a 0.4.0; un agente 0.3.x rechaza `kind` desconocidos (falla cerrado).
- Migración `0006` con tablas de catálogo, despliegues y estado de parches, con RLS.
- Los jobs de software aparecen también en el historial de automatización.

## Riesgos
- WinGet bajo la cuenta `LocalSystem` no está en `PATH` y depende de App Installer; en Windows Server
  anterior a 2025 puede no existir. Mitigación: localizar `winget.exe` en
  `C:\Program Files\WindowsApps\Microsoft.DesktopAppInstaller_*`, informar `winget_unavailable` y
  no recurrir a scripts como alternativa.
- Instaladores que ignoran el modo silencioso o exigen reinicio inmediato.
- La API COM de Windows Update puede tardar decenas de minutos: los timeouts de estas acciones
  deben ser mayores que los de scripts (hasta 2 h) sin bloquear el heartbeat (ya independiente).
- Sin un equipo Windows de pruebas, nada de lo que ocurre en el endpoint puede verificarse.

## Nota de implementación (S6.2, 2026-12-04)
- La verificación posterior usa `winget list --id <id> --exact` ejecutado por el agente justo después de la acción, en lugar del inventario del registro: los IDs de WinGet no se corresponden de forma fiable con los nombres del registro. El servidor marca `verified` solo si esa comprobación muestra el estado deseado (y la versión fijada, si la hay).
- Las acciones tipadas llegan con el agente **0.5.0** (la 0.4.0 solo añadió el inventario de S6.1). La API no envía acciones de software a agentes anteriores; esas ejecuciones fallan con un mensaje que pide actualizar.
- Permisos: se reutilizan `automation:read`, `automation:write` y `automation:approve`; todo despliegue de software requiere aprobación de otra persona, sin excepciones por rol.

## Nota de implementación (S6.3, 2026-12-05)
- Kind `patch` (agente **0.6.0**): el script de instalación va embebido en el binario; la selección aprobada (KB y clasificaciones de una lista cerrada, sin drivers ni actualizaciones de versión) llega en la variable de entorno `RMM_PATCH_REQUEST`, nunca en la línea de comandos.
- Ventanas de mantenimiento con zona horaria propia. Se aplican dos veces: la API solo entrega el job con la ventana abierta y firma su cierre como `reboot_deadline`; el agente no reinicia si no le quedan al menos 7 minutos (aviso de 5 min + 2 min de margen) antes de ese límite.
- Aviso de reinicio por `WTSSendMessageW`: "Sí" o sin respuesta reinicia; "No" pospone y el equipo queda `reboot_pending`. Sin sesión de usuario se reinicia dentro de la ventana. Posponer no reprograma el reinicio automáticamente.
- Las actualizaciones que piden intervención del usuario no se instalan desatendidas y se informan como `not_started`.

