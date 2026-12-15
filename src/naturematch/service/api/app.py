import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from naturematch.assessment.config import RecommendationConfig
from naturematch.service.accounts import AccountStore
from naturematch.service.storage.influx import InfluxRecordStore
from naturematch.service.storage.memory import MemoryRecordStore
from naturematch.service.storage.records import InvalidRecord, RecordConflict, StoreUnavailable

from .accounts_routes import router as accounts_router
from .routes import router

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parents[2] / "web" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    config_dir = Path(os.getenv("NM_RECOMMENDATION_CONFIG_DIR", "config"))
    app.state.recommendations = RecommendationConfig.load(config_dir)
    # Visitor accounts: SQLite file in NM_ACCOUNTS_DB, or in memory when unset (tests, demos).
    app.state.accounts = AccountStore(
        os.getenv("NM_ACCOUNTS_DB") or None,
        iterations=int(os.getenv("NM_PASSWORD_ITERATIONS", "600000")),
    )
    url = os.getenv("NM_INFLUX_URL")
    if not url:
        app.state.storage = MemoryRecordStore()
        try:
            yield
        finally:
            app.state.accounts.close()
        return

    token = os.getenv("NM_INFLUX_TOKEN")
    if not token:
        raise RuntimeError("NM_INFLUX_TOKEN is required when NM_INFLUX_URL is set.")
    storage = InfluxRecordStore(
        url=url,
        org=os.getenv("NM_INFLUX_ORG", "naturematch"),
        bucket=os.getenv("NM_INFLUX_BUCKET", "observations"),
        token=token,
    )
    app.state.storage = storage
    try:
        storage.start_checkin_status_updates()
        yield
    finally:
        storage.close()
        app.state.accounts.close()


app = FastAPI(
    title="NatureMatch API",
    version="0.1.0",
    docs_url=None,
    lifespan=lifespan,
    description="""Submit sensor observations and entrance crossings from NatureMatch stations.

### Try the API

1. Open **Submit observations**, click **Try it out**, and send the simulated example.
2. Open **Get latest observations** and query station `demo-01`.
3. Use **Submit a station batch** to try sending a crossing and an occupancy snapshot together.

With InfluxDB configured, a successful receipt means the records were stored. Local runs
without InfluxDB use an in-memory store. Entrance crossings and occupancy estimates are
separate from voluntary check-ins. Recommendations use the latest station observations.
""",
    openapi_tags=[
        {"name": "Ingestion", "description": "Submit station records and inspect retry receipts."},
        {"name": "Stations", "description": "Read the measurements and crossings received so far."},
        {"name": "Recommendations", "description": "Compare station conditions by activity."},
        {"name": "Accounts", "description": "Visitor accounts and links from NFC visits to them."},
        {"name": "Service", "description": "Check the health of the API process."},
    ],
)
app.include_router(router)
app.include_router(accounts_router)


@app.exception_handler(RecordConflict)
async def record_conflict(request: Request, exc: RecordConflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidRecord)
async def invalid_record(request: Request, exc: InvalidRecord) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(StoreUnavailable)
async def store_unavailable(request: Request, exc: StoreUnavailable) -> JSONResponse:
    cause = exc.__cause__
    logger.warning(
        "InfluxDB operation failed: %s (status %s)",
        type(cause).__name__,
        getattr(cause, "status", None),
    )
    return JSONResponse(status_code=503, content={"detail": "InfluxDB is unavailable."})


@app.get("/", include_in_schema=False)
@app.get("/docs", include_in_schema=False)
def swagger(request: Request) -> HTMLResponse:
    return get_swagger_ui_html(
        openapi_url=request.url_for("openapi").path,
        title=app.title,
        swagger_css_url=request.url_for("swagger_theme").path,
        swagger_favicon_url=(
            "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
            "%3Crect width='32' height='32' rx='8' fill='%23174236'/%3E"
            "%3Cpath d='M9 23V9l14 14V9' fill='none' stroke='white' stroke-width='3' "
            "stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E"
        ),
        swagger_ui_parameters={
            "docExpansion": "list",
            "filter": True,
            "displayRequestDuration": True,
        },
    )


@app.get("/docs/theme.css", include_in_schema=False)
def swagger_theme() -> FileResponse:
    return FileResponse(Path(__file__).with_name("swagger.css"), media_type="text/css")


# Visitor web UI (index.html, login.html, ...). Mounted last so the API routes, /health and
# the Swagger page at / and /docs take precedence.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
