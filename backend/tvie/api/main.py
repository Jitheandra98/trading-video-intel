"""FastAPI application. Serves the JSON API under /api and the built frontend (frontend/dist) at /."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from tvie import __version__
from tvie.api.routers import knowledge, market, videos
from tvie.config import PROJECT_ROOT, get_settings
from tvie.db.session import migrate
from tvie.log import configure_logging


def create_app() -> FastAPI:
    configure_logging(json=get_settings().log_json)
    migrate()
    app = FastAPI(title="Trading Video Intelligence Engine", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    app.include_router(videos.router)
    app.include_router(knowledge.router)
    app.include_router(market.router)

    @app.get("/api/health")
    def health():
        s = get_settings()
        from tvie.llm.claude import llm_available

        return {"ok": True, "version": __version__, "providers": {
            "transcription": s.transcription_provider, "whisper_model": s.whisper_model, "ocr": s.ocr_provider,
            "vision": s.vision_provider, "llm": s.llm_provider, "anthropic_credentials": llm_available(s),
            "anthropic_model": s.anthropic_model}}

    dist = PROJECT_ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = dist / path
            if path and f.is_file() and dist in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
