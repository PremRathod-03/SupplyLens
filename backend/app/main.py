import json
import logging
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.adaptive_retrieval.api import router as adaptive_retrieval_router
from app.api.business import router
from app.api.documents import router as documents_router
from app.api.intelligence import router as intelligence_router
from app.config import Settings
from app.db.connections import Connections
from app.domain.business_clock import BusinessClock
from app.graph_retrieval.api import router as graph_retrieval_router
from app.grounded_generation.api import router as grounded_generation_router
from app.retrieval.api import router as retrieval_router
from app.security.middleware import SecurityMiddleware
from app.structured_retrieval.api import router as structured_retrieval_router

logger = logging.getLogger("uvicorn.error")


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    if config.app_env == "production" and (not config.auth_enabled or not all(
        s and s.get_secret_value() for s in (config.viewer_token, config.analyst_token, config.operator_token)
    ) or config.admin_mutations_enabled or len({s.get_secret_value() for s in
        (config.viewer_token, config.analyst_token, config.operator_token) if s}) != 3):
        raise ValueError("Production requires role credentials and disabled development mutations")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db = Connections(config)
        try:
            yield
        finally:
            app.state.db.close()

    app = FastAPI(title="SupplyLens AI", version="0.1.0", lifespan=lifespan)
    app.state.settings = config
    app.include_router(router)
    app.include_router(documents_router)
    app.include_router(intelligence_router)
    app.include_router(retrieval_router)
    app.include_router(structured_retrieval_router)
    app.include_router(graph_retrieval_router)
    app.include_router(adaptive_retrieval_router)
    app.include_router(grounded_generation_router)
    app.state.clock = BusinessClock(config.dataset_reference_date)
    app.add_middleware(SecurityMiddleware, settings=config)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=["X-Trace-ID"],
    )

    def error(request: Request, status: int, message: str) -> JSONResponse:
        return JSONResponse(
            {"error": {"message": message, "trace_id": request.state.trace_id}}, status
        )

    @app.middleware("http")
    async def trace(request: Request, call_next):
        request.state.trace_id = uuid4().hex
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.error("request failed trace_id=%s", request.state.trace_id)
            response = error(request, 500, "Internal server error")
        response.headers["X-Trace-ID"] = request.state.trace_id
        logger.info(
            json.dumps(
                {
                    "event": "request",
                    "trace_id": request.state.trace_id,
                    "path": request.url.path,
                    "status": response.status_code,
                    "latency_ms": round((perf_counter() - started) * 1000, 3),
                }
            )
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(request, exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return error(request, 422, "Invalid request")

    @app.get("/api/v1/health/live")
    def live():
        return {"status": "live"}

    @app.get("/api/v1/health/ready")
    def ready(request: Request):
        dependencies = request.app.state.db.readiness()
        if all(dependencies.values()):
            return {"status": "ready", "dependencies": dependencies}
        return JSONResponse(
            {
                "status": "unavailable",
                "dependencies": dependencies,
                "error": {
                    "message": "Database unavailable",
                    "trace_id": request.state.trace_id,
                },
            },
            503,
        )

    return app
