"""Validation rules for typed WinGet actions (ADR-0008).

The agent re-validates the same rules before running winget.exe, so a value
accepted here is never passed to a shell.
"""

from __future__ import annotations

PACKAGE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}$"
VERSION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$"
OPERATIONS = ("install", "upgrade", "uninstall")
OPERATION_PATTERN = r"^(install|upgrade|uninstall)$"

# Outcome codes reported by the agent for a WinGet action.
OUTCOME_CODE_PATTERN = (
    r"^(ok|not_applicable|not_installed|winget_unavailable|invalid_action|action_failed|timed_out)$"
)

# Minimum agent version that understands typed software jobs. Older agents would
# fail the run anyway (empty script hash), but the server refuses to send them.
MIN_AGENT_VERSION = "0.5.0"
