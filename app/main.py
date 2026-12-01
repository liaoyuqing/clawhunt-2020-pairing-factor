"""ASGI app for the pairing factor service."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.auth import NotAuthenticated, PermissionDenied
from app.match.api import router as match_router


def create_app() -> FastAPI:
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

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
