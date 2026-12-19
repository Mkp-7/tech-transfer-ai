"""
Tech Transfer AI
Local web app entry point

Run with:
    uvicorn main:app --reload --port 8000

Then open: http://localhost:8000
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from modules.module1.router import router as m1_router
from modules.module2.router import router as m2_router
from modules.module3.router import router as m3_router
from modules.module4.router import router as m4_router

app = FastAPI(
    title="Tech Transfer AI",
    description="AI-assisted technology transfer tool for biologics pharmaceutical manufacturing",
    version="0.3.0",
)

# ── Module routers ──────────────────────────────────────────────
app.include_router(m1_router)
app.include_router(m2_router)
app.include_router(m3_router)
app.include_router(m4_router)

# ── Serve frontend static files ─────────────────────────────────
FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/health")
def health():
    return {"status": "ok", "app": "Tech Transfer AI", "version": "0.1.0"}
