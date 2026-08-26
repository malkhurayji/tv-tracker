import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import auth
from app.refresh import refresh_loop
from app.routers import auth as auth_router
from app.routers import calendar, library, notifications, recommendations, search, shows, stats, up_next


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.environ.get("TVTRACKER_DISABLE_REFRESH_LOOP"):
        asyncio.create_task(refresh_loop())
    yield


app = FastAPI(title="TV Tracker", lifespan=lifespan)

PUBLIC_PATHS = {"/login.html", "/login.css", "/login.js", "/style.css", "/manifest.json", "/api/health"}
PUBLIC_PREFIXES = ("/api/auth/", "/icons/")


@app.middleware("http")
async def require_auth(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)

    token = request.cookies.get(auth.SESSION_COOKIE_NAME)
    authenticated = bool(token) and auth.verify_session_token(token)
    if not authenticated:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "not authenticated"}, status_code=401)
        return RedirectResponse(f"/login.html?next={path}")

    return await call_next(request)


app.include_router(auth_router.router)
app.include_router(library.router)
app.include_router(shows.router)
app.include_router(shows.episode_router)
app.include_router(up_next.router)
app.include_router(search.router)
app.include_router(calendar.router)
app.include_router(notifications.router)
app.include_router(stats.router)
app.include_router(recommendations.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


STATIC_DIR = Path(__file__).parent / "static"
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
