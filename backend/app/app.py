"""Application assembly; business rules remain in API and domain modules."""
import os
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from sqlalchemy.exc import IntegrityError

from app.routes import API_ROUTERS
from core.operations import elapsed, emit, operation
from core.config import settings
from core.request_limits import RequestLimits
from database import engine
from models import registry  # noqa: F401 -- register all ORM models before startup


class RequestDiagnostics:
    """Contain application exceptions before the ASGI server formats a raw traceback."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False
        start = monotonic()
        with operation("api") as reference:
            async def respond(message):
                nonlocal started
                if message["type"] == "http.response.start":
                    started = True
                    MutableHeaders(scope=message)["X-Request-ID"] = reference
                    if message["status"] >= 400:
                        emit("http.response", status=message["status"], duration_ms=elapsed(start))
                await send(message)

            try:
                await self.app(scope, receive, respond)
            except Exception as exc:
                emit("http.failure", code="REQUEST_FAILED", exc=exc, duration_ms=elapsed(start))
                if started:
                    # The status is already on the wire. Abort without forwarding
                    # the original exception chain to the server's error logger.
                    raise RuntimeError("Response interrupted") from None
                response = JSONResponse(status_code=500, headers={"Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
                    content={"message": "Ein interner Serverfehler ist aufgetreten.", "request_id": reference})
                await response(scope, receive, respond)


def create_app() -> FastAPI:
    """Construct an independent ASGI application with the complete route registry."""
    # Upload-Verzeichnis erstellen, falls nicht vorhanden
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    os.makedirs(os.path.join(settings.UPLOAD_DIR, "invoices"), exist_ok=True)
    # FastAPI-Anwendung erstellen
    app = FastAPI(
        title=settings.PROJECT_NAME,
        description="API für das Rechnungsverwaltungssystem",
        version="1.0.0",
        openapi_url=f"{settings.API_V1_STR}/openapi.json",
        docs_url=f"{settings.API_V1_STR}/docs",
        redoc_url=f"{settings.API_V1_STR}/redoc"
    )

    # CORS-Middleware für Frontend-Verbindung
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.BACKEND_CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    # Exception Handler für allgemeine Fehler
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        # Pydantic's default payload includes rejected input, potentially an entire
        # provider configuration containing client secrets.
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]})


    @app.middleware("http")
    async def private_responses(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


    app.add_middleware(
        RequestLimits, json_limit=settings.MAX_JSON_BODY_SIZE,
        upload_limit=settings.MAX_UPLOAD_SIZE + 1024 * 1024,
        timeout=settings.REQUEST_BODY_TIMEOUT, concurrency=settings.MAX_CONCURRENT_BODY_REQUESTS,
    )


    app.add_middleware(RequestDiagnostics)

    @app.exception_handler(IntegrityError)
    async def integrity_exception_handler(request: Request, exc: IntegrityError):
        from core.invoice_identity import incoming_conflict, number_conflict
        if number_conflict(exc):
            conflict = incoming_conflict(exc)
            return JSONResponse(status_code=conflict.status_code, content={"detail": conflict.detail})
        raise exc

    # Gesundheitscheck-Endpunkt
    @app.get("/health")
    async def health_check():
        """
        Gesundheitscheck-Endpunkt für Monitoring und Verfügbarkeitsprüfung.
        """
        return {"status": "ok"}


    @app.get("/ready")
    def readiness_check():
        from sqlalchemy import text
        from sqlalchemy.exc import SQLAlchemyError
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from app.migrate import ROOT
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "alembic"))
        expected = set(ScriptDirectory.from_config(config).get_heads())
        try:
            with engine.connect() as connection:
                actual = set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
            if actual != expected:
                return JSONResponse(status_code=503, content={"status": "schema_not_current"})
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "database_unavailable"})
        return {"status": "ready"}

    # Root-Endpunkt
    @app.get("/")
    async def root():
        """
        Root-Endpunkt mit Basisinformationen über die API.
        """
        return {
            "name": settings.PROJECT_NAME,
            "version": "1.0.0",
            "description": "API für das Rechnungsverwaltungssystem",
            "docs": f"{settings.API_V1_STR}/docs",
        }


    for router in API_ROUTERS:
        app.include_router(router, prefix=settings.API_V1_STR)
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.app:app", host="0.0.0.0", port=8000)
