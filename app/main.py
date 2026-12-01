"""ASGI app for the pairing factor service."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.auth import NotAuthenticated, PermissionDenied
from app.core.identity import ConfigError, IdentityError, clock_tolerance, signing_key
from app.match.api import router as match_router


def create_app() -> FastAPI:
    # Fail closed: the signing key and the clock tolerance are both required and
    # have no defaults, so a misconfigured process refuses to start instead of
    # serving traffic with a guessable key or a silently widened replay window.
    signing_key()
    clock_tolerance()
    app = FastAPI(
        title="Member-space matching · pairing factor",
        version="1.0.0",
        description="Demand-type x capability pairing table and complementary-fit factor.",
    )
    app.include_router(match_router)

    @app.exception_handler(PermissionDenied)
    async def _permission_denied(request: Request, exc: PermissionDenied) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.code,
                "message": str(exc),
                "permission": exc.permission,
            },
        )

    @app.exception_handler(NotAuthenticated)
    async def _not_authenticated(request: Request, exc: NotAuthenticated) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": str(exc)},
        )

    @app.exception_handler(IdentityError)
    async def _identity_error(request: Request, exc: IdentityError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": {"code": exc.code, "message": str(exc)}},
        )

    @app.exception_handler(ConfigError)
    async def _identity_not_configured(request: Request, exc: ConfigError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "identity_not_configured",
                    "message": "the service has no signing key; refusing requests",
                }
            },
        )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
