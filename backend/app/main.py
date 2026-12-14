from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .api import router
from .database.connection import embedded_database

app = FastAPI(
    title="Just In Thyme",
    dependencies=[Depends(embedded_database, scope="lifespan")],
)
app.include_router(router)
frontend = Path(__file__).resolve().parents[2] / "frontend" / "public"
if frontend.is_dir():
    app.mount("/assets", StaticFiles(directory=frontend), name="assets")


@app.get("/", include_in_schema=False)
def home():
    if (frontend / "app.js").is_file():
        return FileResponse(frontend / "index.html")
    return RedirectResponse("/docs")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/health")
async def health_check() -> HealthResponse:
    """Confirm the API is running without contacting PostgreSQL or OpenRouter."""
    return HealthResponse(status="ok")
