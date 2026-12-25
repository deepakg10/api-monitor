"""HTTP API and app start-up."""

import asyncio
import contextlib
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import monitors
from .auth import COOKIE, Auth, require_app_request
from .config import Settings
from .db import Database
from .netguard import BlockedTarget, check_url
from .scheduler import Scheduler
from .security import BodySizeLimitMiddleware, RateLimiter, SecurityHeadersMiddleware

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"
PERIODS = (1, 24, 168, 720)  # hours


class Login(BaseModel):
    password: str = Field(max_length=200)


class MonitorInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(max_length=2000)
    method: Literal["GET", "HEAD"] = "GET"
    expected_status: Annotated[int, Field(ge=100, le=599)] | None = None
    interval_seconds: int = Field(default=60, ge=15, le=86400)
    timeout_seconds: int = Field(default=10, ge=1, le=60)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("Enter a name without line breaks.")
        return value

    @field_validator("url")
    @classmethod
    def clean_url(cls, value: str) -> str:
        try:
            return check_url(value.strip())
        except BlockedTarget as problem:
            raise ValueError(str(problem)) from None


def create_app(settings: Settings | None = None, run_scheduler: bool = True) -> FastAPI:
    settings = settings or Settings()
    db = Database(settings.database_path)
    auth = Auth(settings, db)
    scheduler = Scheduler(settings, db)
    login_limit = RateLimiter(5)
    check_limit = RateLimiter(20)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        loop = asyncio.create_task(scheduler.run()) if run_scheduler else None
        yield
        if loop:
            loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop
        await scheduler.stop()

    app = FastAPI(
        title="API Monitor", version="1.0.0", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.scheduler = scheduler
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=20_000)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.host_list)
    app.add_middleware(SecurityHeadersMiddleware)

    public = APIRouter(prefix="/api", dependencies=[Depends(require_app_request)])
    private = APIRouter(
        prefix="/api", dependencies=[Depends(require_app_request), Depends(auth.require)]
    )

    def found(monitor_id: int) -> dict:
        monitor = monitors.get_monitor(db, monitor_id, time.time())
        if monitor is None:
            raise HTTPException(404, "This monitor no longer exists.")
        return monitor

    @public.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @public.post("/login", status_code=204, dependencies=[Depends(login_limit)])
    def login(body: Login, response: Response) -> None:
        if not auth.password_matches(body.password):
            raise HTTPException(401, "The password is not correct.")
        response.set_cookie(
            COOKIE,
            auth.create_session(),
            max_age=settings.session_hours * 3600,
            httponly=True,
            samesite="strict",
            secure=settings.cookie_secure,
        )

    @private.post("/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        auth.end_session(request.cookies.get(COOKIE, ""))
        response.delete_cookie(COOKIE)

    @private.get("/monitors")
    def list_all() -> dict:
        return {
            "monitors": monitors.list_monitors(db, time.time()),
            "alerts_enabled": settings.alerts_enabled,
        }

    @private.post("/monitors", status_code=201)
    def add(body: MonitorInput) -> dict:
        new_id = monitors.save_monitor(db, body.model_dump(), settings.max_monitors)
        if new_id is None:
            raise HTTPException(409, f"The limit of {settings.max_monitors} monitors is reached.")
        return found(new_id)

    @private.put("/monitors/{monitor_id}")
    def change(monitor_id: int, body: MonitorInput) -> dict:
        found(monitor_id)
        monitors.save_monitor(db, body.model_dump(), settings.max_monitors, monitor_id)
        return found(monitor_id)

    @private.delete("/monitors/{monitor_id}", status_code=204)
    def remove(monitor_id: int) -> None:
        if not monitors.delete_monitor(db, monitor_id):
            raise HTTPException(404, "This monitor no longer exists.")

    @private.post("/monitors/{monitor_id}/check", dependencies=[Depends(check_limit)])
    async def check(monitor_id: int) -> dict:
        monitor = await asyncio.to_thread(found, monitor_id)
        await scheduler.check_now(monitor)
        return await asyncio.to_thread(found, monitor_id)

    @private.get("/monitors/{monitor_id}/history")
    def get_history(monitor_id: int, hours: int = 24) -> dict:
        if hours not in PERIODS:
            raise HTTPException(422, f"Choose one of these periods: {PERIODS}")
        found(monitor_id)
        return monitors.history(db, monitor_id, hours, time.time())

    app.include_router(public)
    app.include_router(private)
    if FRONTEND.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
    return app
