"""Per-device state of a software deployment (S6.2, ADR-0008).

The agent runs the WinGet action and then checks the result with `winget list`.
A device is `verified` only when that check shows the desired end state; a
successful exit code alone is reported as `succeeded`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rmm_core.modules.automation.models import AutomationJobRun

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
