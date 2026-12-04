from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import urlencode

from rmm_core.modules.integrations.ports import RemoteSessionLaunch

_MODE_VIEW_MAP: dict[str, str] = {
    "desktop": "11",
    "terminal": "12",
    "files": "13",
}


class MeshCentralAdapter:
    """Decoupled MeshCentral adapter implementing RemoteAccessProvider (ADR-0006).

    Generates short-lived signed launch URLs targeting the external MeshCentral gateway
    without embedding MeshCentral/MeshAgent code into the Core or Go Agent.
    Honesty rule: when MESHCENTRAL_BASE_URL is not configured, provider_configured=False
    and launch_url=None (never pretends an external server is live when absent).
    """

    provider_name = "meshcentral"

    def __init__(
        self,
        base_url: str | None = None,
        signing_key: str | None = None,
    ) -> None:
        self._base_url = (base_url if base_url is not None else os.getenv("MESHCENTRAL_BASE_URL", "")).strip().rstrip("/")
        self._signing_key = (
            signing_key if signing_key is not None else os.getenv("MESHCENTRAL_SIGNING_KEY", "")
        ).strip()

    def is_configured(self) -> bool:
        return bool(self._base_url)

    def create_session_launch(
        self,
        *,
        session_id: str,
        tenant_id: str,
        device_id: str,
        technician_id: str,
        mode: str,
        ttl_seconds: int,
    ) -> RemoteSessionLaunch:
        exp = int(time.time()) + max(60, ttl_seconds)
        external_ref = f"mesh:{tenant_id[:8]}:{device_id[:8]}:{session_id[:8]}"

        if not self.is_configured():
            return RemoteSessionLaunch(
                provider_name=self.provider_name,
                provider_configured=False,
                external_session_ref=external_ref,
                launch_url=None,
                expires_at_epoch=exp,
            )

        view_mode = _MODE_VIEW_MAP.get(mode, "11")
        sig_payload = f"{session_id}:{tenant_id}:{device_id}:{technician_id}:{mode}:{exp}".encode()
        key_bytes = (self._signing_key or "unconfigured-dev-key").encode()
        sig = hmac.new(key_bytes, sig_payload, hashlib.sha256).hexdigest()

        query = urlencode(
            {
                "viewmode": view_mode,
                "gotonode": device_id,
                "session": session_id,
                "exp": str(exp),
                "sig": sig,
            }
        )
        return RemoteSessionLaunch(
            provider_name=self.provider_name,
            provider_configured=True,
            external_session_ref=external_ref,
            launch_url=f"{self._base_url}/?{query}",
            expires_at_epoch=exp,
        )
