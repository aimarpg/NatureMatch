from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .routes import assessments, health, observations

WEB_DIR = Path(__file__).resolve().parents[2] / "web" / "static"

app = FastAPI(title="NatureMatch API", version="0.1.0")  # OpenAPI at /docs, /openapi.json
app.include_router(health.router)
app.include_router(observations.router, prefix="/api/v1")
app.include_router(assessments.router, prefix="/api/v1")
# Visitor web UI. Mounted last so API, /health and /docs routes take precedence.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
