"""SiteScribe FastAPI application entrypoint (SQLAlchemy + SQLite, no LLM)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.routers import (
    customers,
    daily_summary,
    health,
    planned_activities,
    reports,
    sessions,
    tasks,
)
from app.seed import seed_database


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    settings = get_settings()
    if settings.app_env != "test" and settings.seed_demo_data:
        with SessionLocal() as db:
            seed_database(db)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": str(exc.detail), "details": {}}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Invalid request payload or query parameters.",
                    "details": {"errors": exc.errors()},
                }
            },
        )

    @app.exception_handler(IntegrityError)
    async def integrity_exception_handler(_: Request, exc: IntegrityError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "error": {
                    "code": "DATABASE_CONFLICT",
                    "message": "Database constraint violation.",
                    "details": {"detail": str(exc.orig)},
                }
            },
        )

    prefix = settings.api_prefix
    app.include_router(health.router, prefix=prefix)
    app.include_router(customers.router, prefix=prefix)
    app.include_router(reports.router, prefix=prefix)
    app.include_router(tasks.router, prefix=prefix)
    app.include_router(planned_activities.router, prefix=prefix)
    app.include_router(sessions.router, prefix=prefix)
    app.include_router(daily_summary.router, prefix=prefix)

    # In production / single-container deployments, serve the built Vite frontend from FastAPI
    static_override = os.getenv("SITESCRIBE_STATIC_DIR")
    dist_dir = (
        Path(static_override).resolve()
        if static_override
        else (Path(__file__).resolve().parent.parent.parent / "frontend" / "dist").resolve()
    )
    index_file = dist_dir / "index.html"
    if dist_dir.is_dir() and index_file.is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
            if full_path:
                candidate = (dist_dir / full_path).resolve()
                if candidate.is_file() and candidate.is_relative_to(dist_dir):
                    return FileResponse(candidate)
            return FileResponse(index_file)

    return app


app = create_app()
