"""Per-device state of a software deployment (S6.2, ADR-0008).

The agent runs the WinGet action and then checks the result with `winget list`.
A device is `verified` only when that check shows the desired end state; a
successful exit code alone is reported as `succeeded`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from rmm_core.modules.automation.models import AutomationJobRun
from rmm_core.modules.software.models import DevicePatchState

_RUN_STATE = {
    "pending": "pending",
    "running": "running",
    "canceled": "canceled",
    "failed": "failed",
    "timed_out": "failed",
}

_CODE_DETAIL = {
    "winget_unavailable": "WinGet no está disponible en el equipo.",
    "invalid_action": "El agente rechazó la acción por argumentos inválidos.",
    "not_installed": "El paquete no está instalado; no hay nada que actualizar.",
    "action_failed": "WinGet terminó con error.",
    "timed_out": "La acción superó el tiempo límite.",
}


@dataclass(frozen=True)
class TargetState:
    state: str
    detail: str
    installed_version: str


def _desired_state_reached(operation: str, pinned: str | None, outcome: dict[str, Any]) -> bool | None:
    """True/False when the post-action check is conclusive, None when it is not."""
    installed = outcome.get("installed")
    if installed is None:
        return None
    if operation == "uninstall":
        return installed is False
    if installed is not True:
        return False
    if pinned:
        found = str(outcome.get("installed_version") or "")
        if not found:
            return None
        return found.lower() == pinned.lower()
    return True


def target_state(run: AutomationJobRun, operation: str, pinned: str | None) -> TargetState:
    outcome: dict[str, Any] = (run.result or {}).get("software") or {}
    version = str(outcome.get("installed_version") or "")
    code = str(outcome.get("code") or "")

    if run.status != "succeeded":
        detail = _CODE_DETAIL.get(code) or (run.stderr or "").strip()[:300]
        return TargetState(_RUN_STATE.get(run.status, "failed"), detail, version)

    reached = _desired_state_reached(operation, pinned, outcome)
    if reached is None:
        check_error = str(outcome.get("check_error") or "")
        detail = "WinGet terminó sin error, pero no se pudo comprobar el estado final."
        return TargetState("succeeded", f"{detail} {check_error}".strip(), version)
    if not reached:
        return TargetState(
            "failed", "WinGet terminó sin error, pero el equipo no quedó en el estado esperado.", version
        )
    if code == "not_applicable":
        return TargetState("not_applicable", "El equipo ya estaba en el estado deseado.", version)
    return TargetState("verified", "", version)


# =============================================================================
# S6.3 — Windows Update deployments
# =============================================================================

_PATCH_CODE_DETAIL = {
    "unavailable": "Windows Update no está disponible en el equipo.",
    "invalid_action": "El agente rechazó la acción por argumentos inválidos.",
    "timed_out": "La instalación superó el tiempo límite.",
}

_REBOOT_DETAIL = {
    "postponed": "Actualizaciones instaladas; el usuario pospuso el reinicio.",
    "not_allowed": "Actualizaciones instaladas; el despliegue no permite reiniciar.",
    "outside_window": "Actualizaciones instaladas; la ventana cerró antes del reinicio.",
    "failed": "Actualizaciones instaladas; no se pudo programar el reinicio.",
}


@dataclass(frozen=True)
class PatchTargetState:
    state: str
    detail: str
    reboot_status: str
    updates: list[dict[str, Any]]


def patch_target_state(run: AutomationJobRun) -> PatchTargetState:
    outcome: dict[str, Any] = (run.result or {}).get("patch") or {}
    updates = [
        {"kb": u.get("kb"), "title": u.get("title", ""), "result": u.get("result", "")}
        for u in outcome.get("updates") or []
    ]
    reboot_status = str(outcome.get("reboot_status") or "")
    code = str(outcome.get("code") or "")

    if run.status != "succeeded":
        detail = _PATCH_CODE_DETAIL.get(code) or str(outcome.get("error") or "") or (run.stderr or "").strip()
        return PatchTargetState(_RUN_STATE.get(run.status, "failed"), detail[:300], reboot_status, updates)
    if code == "not_applicable":
        return PatchTargetState(
            "not_applicable", "Ninguna actualización aprobada estaba pendiente.", reboot_status, updates
        )
    failed = [u for u in updates if u["result"] not in ("succeeded", "succeeded_with_errors")]
    if code != "ok" or failed or not updates:
        return PatchTargetState(
            "failed", f"{len(failed)} actualización(es) no se instalaron.", reboot_status, updates
        )
    if outcome.get("reboot_required") and reboot_status != "scheduled":
        detail = _REBOOT_DETAIL.get(reboot_status, "Actualizaciones instaladas; falta reiniciar.")
        return PatchTargetState("reboot_pending", detail, reboot_status, updates)
    return PatchTargetState("verified", "", reboot_status, updates)


# --- S6.4: patch compliance -------------------------------------------------

# A scan older than this no longer proves anything about the device.
COMPLIANCE_STALE_AFTER = timedelta(days=7)
# Pending updates in these classifications make a device non-compliant.
COMPLIANCE_BLOCKING_CLASSIFICATIONS = frozenset({"Security Updates", "Critical Updates"})
COMPLIANCE_STATUSES = ("compliant", "non_compliant", "stale", "unknown")


@dataclass(frozen=True)
class ComplianceStatus:
    status: str
    blocking_count: int
    reasons: tuple[str, ...]


def device_compliance(state: DevicePatchState | None, now: datetime) -> ComplianceStatus:
    """Classify one device from its latest Windows Update scan.

    `unknown`: never scanned. `stale`: the last good scan is too old to trust.
    `non_compliant`: security/critical updates pending or a restart is owed.
    """
    if state is None or state.scanned_at is None:
        why = "El equipo aún no ha reportado un escaneo de Windows Update."
        if state is not None and state.last_error:
            why = f"El último escaneo falló: {state.last_error}"
        return ComplianceStatus("unknown", 0, (why,))

    blocking = sum(
        1 for item in state.pending or [] if item.get("classification") in COMPLIANCE_BLOCKING_CLASSIFICATIONS
    )
    scanned_at = state.scanned_at
    if scanned_at.tzinfo is None:  # stored as UTC; some drivers drop the offset
        scanned_at = scanned_at.replace(tzinfo=timezone.utc)
    if now - scanned_at > COMPLIANCE_STALE_AFTER:
        return ComplianceStatus("stale", blocking, ("El último escaneo tiene más de 7 días.",))

    reasons: list[str] = []
    if blocking:
        reasons.append(f"{blocking} actualización(es) de seguridad o críticas pendientes.")
    if state.reboot_required:
        reasons.append("Reinicio pendiente para completar actualizaciones.")
    return ComplianceStatus("non_compliant" if reasons else "compliant", blocking, tuple(reasons))
