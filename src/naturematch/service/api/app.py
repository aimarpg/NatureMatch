from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse

from .routes import router

app = FastAPI(
    title="NatureMatch API",
    version="0.1.0",
    docs_url=None,
    description="""Submit sensor observations and entrance crossings from NatureMatch stations.

### Try the API

1. Open **Submit observations**, click **Try it out**, and send the simulated example.
2. Open **Get latest observations** and query station `demo-01`.
3. Use **Submit a station batch** to try sending a crossing and an occupancy snapshot together.

Station records are stored in memory and cleared when the API restarts. Entrance crossings
and occupancy estimates are separate from voluntary check-ins. Assessment recommendations
are planned.
""",
    openapi_tags=[
        {"name": "Ingestion", "description": "Submit station records and inspect retry receipts."},
        {"name": "Stations", "description": "Read the measurements and crossings received so far."},
        {"name": "Service", "description": "Check the health of the API process."},
    ],
)
app.include_router(router)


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
