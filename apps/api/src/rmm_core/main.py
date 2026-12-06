from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from rmm_core import __version__
from rmm_core.config import get_settings
from rmm_core.modules.assets.router import router as assets_router
from rmm_core.modules.audit.router import router as audit_router
from rmm_core.modules.automation.router import router as automation_router
from rmm_core.modules.departments.router import router as departments_router
from rmm_core.modules.devices.router import router as devices_router
from rmm_core.modules.identity.router import router as identity_router
from rmm_core.modules.monitoring.router import router as monitoring_router
from rmm_core.modules.network.router import router as network_router
from rmm_core.modules.remote_access.router import agent_router as remote_agent_router
from rmm_core.modules.remote_access.router import router as remote_access_router
from rmm_core.modules.reporting.router import router as reports_router
from rmm_core.modules.roles.router import router as roles_router
from rmm_core.modules.sites.router import router as sites_router
from rmm_core.modules.software.router import router as software_router
from rmm_core.modules.tenants.router import router as tenants_router
from rmm_core.modules.tickets.router import router as tickets_router
from rmm_core.modules.users.router import router as users_router
from rmm_core.shared.db import check_database_ready, get_db
from rmm_core.shared.errors import correlation_id_var, register_exception_handlers
from rmm_core.shared.logging import configure_logging
from rmm_core.shared.rate_limit import get_state_store

logger = logging.getLogger("rmm_core.http")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    branding = settings.load_branding()

    app = FastAPI(
        title=f"{branding.get('product_name', 'Enterprise RMM')} API",
        version=__version__,
        openapi_url="/api/v1/openapi.json" if settings.app_env != "production" else None,
        docs_url="/api/v1/docs" if settings.app_env != "production" else None,
        redoc_url=None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Tenant-ID", "X-Correlation-ID", "Idempotency-Key"],
    )

    @app.middleware("http")
    async def correlation_and_logging_middleware(
        request: Request,
        call_next: Any,
    ) -> Response:
        corr_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        token = correlation_id_var.set(corr_id)
        started = time.perf_counter()
        try:
            response: Response = await call_next(request)
            response.headers["X-Correlation-ID"] = corr_id
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
            return response
        finally:
            correlation_id_var.reset(token)

    register_exception_handlers(app)

    @app.get("/api/v1/health/live", tags=["Health"])
    def health_live() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/health/ready", tags=["Health"])
    def health_ready(db: Session = Depends(get_db)) -> JSONResponse:
        db_ok = check_database_ready(db)
        redis_ok = get_state_store().ping()
        ready = db_ok and redis_ok
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "status": "ready" if ready else "degraded",
                "checks": {
                    "database": "ok" if db_ok else "error",
                    "redis": "ok" if redis_ok else "error",
                },
            },
        )

    @app.get("/api/v1/branding", tags=["Branding"])
    def get_branding() -> dict[str, Any]:
        return get_settings().load_branding()

    api_prefix = "/api/v1"
    app.include_router(identity_router, prefix=api_prefix)
    app.include_router(tenants_router, prefix=api_prefix)
    app.include_router(sites_router, prefix=api_prefix)
    app.include_router(departments_router, prefix=api_prefix)
    app.include_router(users_router, prefix=api_prefix)
    app.include_router(roles_router, prefix=api_prefix)
    app.include_router(audit_router, prefix=api_prefix)
    app.include_router(devices_router, prefix=api_prefix)
    app.include_router(monitoring_router, prefix=api_prefix)
    app.include_router(remote_access_router, prefix=api_prefix)
    app.include_router(remote_agent_router, prefix=api_prefix)
    app.include_router(automation_router, prefix=api_prefix)
    app.include_router(software_router, prefix=api_prefix)
    app.include_router(network_router, prefix=api_prefix)
    app.include_router(tickets_router, prefix=api_prefix)
    app.include_router(reports_router, prefix=api_prefix)
    app.include_router(assets_router, prefix=api_prefix)

    return app


app = create_app()
