from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from backend.api.database import ApiDatabase
from backend.api.models import ErrorResponse
from backend.api.routes import router
from backend.api.run_service import SimulationRunService
from backend.api.settings import ApiSettings

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


def create_app(settings: ApiSettings | None = None, database: ApiDatabase | None = None) -> FastAPI:
    config = settings or ApiSettings.from_environment()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("safer.api")
    api_database = database or ApiDatabase(config)
    run_service = SimulationRunService(config, api_database)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        api_database.connect()
        yield
        run_service.close()
        api_database.close()

    app = FastAPI(
        title="SAFER API",
        version="1.0.0",
        description="Versioned, authorization-enforced interface to SAFER simulation and persisted results.",
        lifespan=lifespan,
        docs_url=None if config.environment == "production" else "/docs",
        redoc_url=None if config.environment == "production" else "/redoc",
    )
    app.state.settings = config
    app.state.database = api_database
    app.state.run_service = run_service

    if config.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        supplied = request.headers.get("X-Request-ID", "")
        request_id = supplied if REQUEST_ID_PATTERN.fullmatch(supplied) else uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if config.environment == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        logger.info(
            "request_completed request_id=%s method=%s path=%s status=%s duration_ms=%s",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        error = ErrorResponse(
            error="request_rejected",
            message=str(exc.detail),
            request_id=getattr(request.state, "request_id", None),
        )
        headers = dict(exc.headers or {})
        return JSONResponse(
            status_code=exc.status_code,
            content=error.model_dump(mode="json"),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        error = ErrorResponse(
            error="invalid_request",
            message="Request validation failed",
            request_id=getattr(request.state, "request_id", None),
        )
        logger.info("request_validation_failed request_id=%s", error.request_id)
        return JSONResponse(
            status_code=422,
            content=error.model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        logger.exception("request_failed request_id=%s", request_id)
        error = ErrorResponse(
            error="internal_error",
            message="An unexpected server error occurred",
            request_id=request_id,
        )
        return JSONResponse(status_code=500, content=error.model_dump(mode="json"))

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readiness() -> JSONResponse:
        checks = {
            "database": api_database.status,
            "native_auth": (
                "configured" if config.native_jwt_secret else "not_configured"
            ),
        }
        ready = checks["database"] == "connected" and checks["native_auth"] == "configured"
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "not_ready", "checks": checks},
        )

    app.include_router(router)
    web_root = Path(__file__).resolve().parents[2] / "frontend" / "web" / "dist"
    assets_root = web_root / "assets"
    if assets_root.is_dir() and (web_root / "index.html").is_file():
        app.mount(
            "/assets",
            StaticFiles(directory=assets_root, check_dir=True),
            name="web-assets",
        )

        @app.get("/", include_in_schema=False)
        def web_index() -> FileResponse:
            return FileResponse(web_root / "index.html")

        @app.get("/{spa_path:path}", include_in_schema=False)
        def web_route(spa_path: str) -> FileResponse:
            if spa_path in {"healthz", "readyz"} or spa_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (web_root / spa_path).resolve()
            try:
                candidate.relative_to(web_root.resolve())
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="Not found") from exc
            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(web_root / "index.html")
    return app


app = create_app()
