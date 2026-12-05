# Informe de Cierre — Etapa 6: Software y Patch Management

- **Fecha del informe:** 2026-12-05
- **Estado:** `IN_PROGRESS` — **cierre propuesto, pendiente de la aprobación del usuario** y de la prueba en Windows real (ver §5)
- **Commits:** `126867c` (S6.1), `b14ae56` (S6.2), `523750a` (S6.3), S6.4 sin confirmar todavía
- **ADR:** [ADR-0008](../adr/ADR-0008-software-and-patch-actions.md) (Aceptado)

## 1. Resumen Ejecutivo

La Etapa 6 entrega la gestión de software y parches de Windows:

- **Inventario:** de software y de Windows Update (S6.1).
- **WinGet:** catálogo por empresa y despliegues de instalar/actualizar/desinstalar, con verificación posterior (S6.2).
- **Windows Update:** despliegues por KB o clasificación, ventanas de mantenimiento y reinicio con aviso al usuario (S6.3).
- **Cumplimiento:** informe por empresa, sucursal y equipo, con exportación CSV (S6.4).

Todas las acciones viajan como jobs tipados y firmados, sin shell (ADR-0008). Requieren la aprobación de una segunda persona y respetan el alcance por sucursal.

Lo que **no** está demostrado es la ejecución real en Windows:

- una instalación WinGet;
- un parche;
- un reinicio.

El inventario y el escaneo de parches sí se han visto funcionar en un equipo Windows real.

## 2. Criterios de Aceptación

| # | Criterio | Estado | Evidencia |
| :-: | :--- | :--- | :--- |
| 1 | El inventario de un Windows real muestra software y parches pendientes | **Cumplido** | `DESKTOP-DO5T73H` con agente 0.4.0 reportó el 2026-12-04: 46 programas, 3 actualizaciones pendientes (1 de seguridad o crítica), 11 instaladas y reinicio pendiente. Datos leídos de PostgreSQL local el 2026-12-05. |
| 2 | Un despliegue WinGet aprobado instala un paquete real y queda `verified` | **Pendiente** | Solo hay pruebas unitarias: `go test ./internal/executor` y `tests/unit/test_software_deployments.py`. Falta el agente 0.5.0 o posterior en Windows. |
| 3 | Un despliegue no aprobado nunca llega al agente y nadie aprueba el suyo | Cumplido | `test_software_deployments.py` y `test_patch_deployments.py`: el sondeo no entrega nada antes de la aprobación y la autoaprobación devuelve 403. La consola oculta "Aprobar" al creador (E2E escrito). |
| 4 | Un usuario restringido a una sucursal no ve ni despliega en otra | Cumplido | `test_software_deployments.py` (técnico de la sucursal A: no lista, no consulta ni despliega en B) y `test_patch_compliance.py` (solo ve equipos de A; pedir B devuelve 403). Los despliegues de parches usan el mismo `_windows_targets` y `ensure_site_allowed`. |
| 5 | Un parche aprobado se instala en un equipo real y el reinicio ocurre solo dentro de la ventana | **Pendiente** | La regla está probada a nivel unitario (`TestRestartOnlyInsideWindowAndAfterWarning`, `test_open_window_end_respects_timezone_days_and_midnight`). Falta el agente 0.6.0 en Windows. |
| 6 | El agente rechaza argumentos inválidos o `kind` desconocido | Cumplido | `go test ./internal/executor`: `ValidatePatchAction` y la validación de software rechazan KB mal formados, clasificaciones fuera de lista, políticas desconocidas y `kind` desconocido. |
| 7 | RLS live aísla empresas en todas las tablas nuevas | Cumplido | `tests/security/test_postgres_rls_live.py` 8/8 contra PostgreSQL 16 con `rmm_app` sin `BYPASSRLS`, tras `upgrade` → `downgrade base` → `upgrade` (2026-12-05). |
| 8 | CI en verde y E2E de los flujos principales | **Parcial** | Las mismas comprobaciones de CI pasan en local (§4). No se ha consultado el resultado de GitHub Actions para `b14ae56` y `523750a`. El E2E `stage6-software-patches.spec.ts` está escrito y compila, pero **no se ha ejecutado** (§5). |

## 3. Entregables

- **Backend (`apps/api/src/rmm_core/modules/software/`):**
  - inventario de parches;
  - catálogo WinGet;
  - despliegues de software y de parches;
  - ventanas de mantenimiento;
  - `GET /software/compliance` (S6.4).

  Se apoya en `shared/winget.py` y `shared/patching.py`.
- **Migraciones:** `0006_stage6_patch_state_rls`, `0007_stage6_software_rls` y `0008_stage6_patch_rls`. S6.4 no añade ninguna.
- **Agente 0.6.0:**
  - colectores de software y de Windows Update;
  - ejecutores tipados `software` y `patch`;
  - aviso de reinicio (`consent.AskRestart`).
- **Consola, sección Software y Parches:**
  - cumplimiento (S6.4): porcentaje, filtros por estado, resumen por sucursal y CSV;
  - catálogo y despliegues WinGet;
  - ventanas y despliegues de parches;
  - inventario por equipo.
- **Pruebas:**
  - `tests/unit/test_software_inventory.py`, `test_software_deployments.py`, `test_patch_deployments.py` y `test_patch_compliance.py`;
  - prueba RLS #8;
  - E2E `tests/e2e/stage6-software-patches.spec.ts`, con los helpers compartidos en `tests/e2e/helpers.ts`.

### Regla de cumplimiento (S6.4)

Solo se evalúan los equipos Windows activos que el usuario puede ver. Cada uno recibe uno de estos estados:

| Estado | Condición |
| :--- | :--- |
| `unknown` | Nunca ha enviado un escaneo. Si el último falló, se muestra el error. |
| `stale` | El último escaneo tiene más de 7 días. Un escaneo antiguo no demuestra nada. |
| `non_compliant` | Hay actualizaciones `Security Updates` o `Critical Updates` pendientes, o un reinicio pendiente. |
| `compliant` | Ninguna de las anteriores. Las actualizaciones de definiciones u opcionales no restan cumplimiento. |

## 4. Resultados de QA (2026-12-05, en local con Docker)

- **Backend:**
  - `ruff check` sin errores;
  - `mypy` sin errores en 83 archivos;
  - `pytest tests` (sin la suite RLS) 30/30, incluido `test_patch_compliance.py` con un técnico restringido a una sucursal;
  - RLS live 8/8;
  - `bandit` sin hallazgos en el módulo `software`.
- **Agente:** `gofmt`, `go vet` y `go test ./...` correctos. El agente no cambia en S6.4; el build `windows/amd64` se verificó en S6.3.
- **Consola:** `npm ci`, `npm run lint`, `tsc --noEmit` y `next build` correctos.
- **E2E:** las specs compilan con `tsc --strict` contra `@playwright/test` 1.49.1.
- **PostgreSQL real:** el endpoint de cumplimiento se ejecutó para todas las empresas de la base local y clasificó correctamente `DESKTOP-DO5T73H` como `non_compliant`.
- **No verificado:** la vista de cumplimiento en el navegador. Iniciar sesión requiere el código MFA del administrador.

## 5. Pendientes Declarados y Riesgos Residuales

1. **Prueba en Windows real** (criterios 2 y 5; `S6-004` y `S6-005`). Pasos:
   - instalar el agente 0.6.0 en `DESKTOP-DO5T73H` u otro equipo de pruebas;
   - desplegar `7zip.7zip` y comprobar que queda `verified`;
   - crear una ventana abierta y desplegar un parche de "Definition Updates" con reinicio `if_required`.
2. **E2E sin ejecutar.** Pasos:
   - ejecutar `tests/e2e/stage6-software-patches.spec.ts` con `E2E_ADMIN_PASSWORD` y `E2E_ADMIN_TOTP_SECRET`;
   - añadir `playwright.config.ts` y un job de CI. El repositorio no tiene ninguno de los dos.
3. **CI de GitHub sin consultar** para `b14ae56`, `523750a` y el commit de S6.4.
4. **Reinicios pospuestos** (`S6-006`): un reinicio que el usuario pospone no se reprograma.
5. **ADR-0007** sigue Propuesto.
6. **Acceso remoto con MeshCentral sin implementar** (`S4-001`). Es una brecha de la Etapa 4, no de esta etapa.

## 6. Aprobación

**Pendiente.** La Etapa 6 sigue `IN_PROGRESS`. Hay dos caminos:

- aprobar el cierre con los criterios 2 y 5 declarados como pendientes;
- esperar a la prueba en Windows real.

En ambos casos, la Etapa 7 **no se inicia** sin autorización explícita del usuario.
