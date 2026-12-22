"""FastAPI-застосунок оверлею: API + статика зібраного SPA.

У розробці фронтенд обслуговує окремий `vite dev` (проксі `/api` → цей сервер,
`web/vite.config.ts`), тому `web/dist` може не існувати — застосунок це не валить,
лише не монтує статику. У продакшн-образі `web/dist` вже зібраний (docker/Dockerfile).
"""

from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import get_settings

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

settings = get_settings()

app = FastAPI(title=settings.app_title)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/ping")
def ping() -> dict[str, str]:
    return {"message": "pong", "server_time": datetime.now(UTC).isoformat()}


if WEB_DIST.is_dir():
    # html=True: невідомий шлях (маршрути vue-router) віддає index.html, а не 404.
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
