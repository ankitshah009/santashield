"""Loopback-only demo server. There is no payment or shipping API."""

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from dotenv import dotenv_values
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import MissingRecord, Workshop
from .campaign import routes
from .inbox import run_inbox
from .models import Case, Order
from .providers import Providers
from .workshop import SHIPMENTS

ROOT = Path(__file__).parent
Session = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: Session


class Review(Run):
    case_id: Case
    order: Order


class Rescue(Run):
    event_id: int = Field(gt=0, lt=2**63)


def create_app(db: Path | None = None, providers: Providers | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    if (
        os.getenv("SANTASHIELD_READ_DOTENV") == "1"
        and os.getenv("SANTASHIELD_ANALYST") == "xai"
        and not os.getenv("XAI_API_KEY")
    ):
        key = dotenv_values(ROOT.parent / ".env", interpolate=False).get("XAI_API_KEY")
        if not key:
            raise RuntimeError("XAI_API_KEY missing from .env")
        os.environ["XAI_API_KEY"] = key
    services = providers or Providers()
    store = Workshop(db or Path(os.getenv("SANTASHIELD_DB", ".local/ledger.sqlite3")), services)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if (origin and origin != str(request.base_url).rstrip("/")) or request.headers.get(
                "x-workshop"
            ) != "santa":
                return JSONResponse({"detail": "Open the local dashboard."}, 403)
            size_limit = 200_000 if request.url.path == "/api/campaign/check" else 20_000
            if (
                not request.headers.get("content-length", "").isdigit()
                or int(request.headers["content-length"]) > size_limit
            ):
                return JSONResponse({"detail": "Request too large."}, 413)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": (
                    "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; "
                    "frame-ancestors 'none'; form-action 'none'"
                ),
            }
        )
        return response

    @app.exception_handler(MissingRecord)
    async def missing(request: Request, exc: MissingRecord):
        return JSONResponse({"detail": "Unknown session or blocked request."}, 404)

    @app.get("/")
    def index():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/api/workshop")
    def workshop():
        return {
            "cases": {key: asdict(value) for key, value in SHIPMENTS.items()},
            "analyst": services.analyst,
            "vault": services.vault,
            "analyst_live": services.analyst_live,
            "vault_live": services.vault_live,
        }

    @app.post("/api/session")
    def start():
        return {"session_id": store.start()}

    @app.get("/api/session/{session_id}")
    def history(session_id: Session):
        return store.history(session_id)

    @app.post("/api/review")
    def review(body: Review):
        return store.review(body.session_id, body.case_id, body.order)

    @app.post("/api/rescue")
    def rescue(body: Rescue):
        return store.rescue(body.session_id, body.event_id)

    @app.post("/api/inbox")
    def inbox(body: Run):
        store.history(body.session_id)
        events = run_inbox(store, body.session_id)
        return StreamingResponse(
            (json.dumps(event) + "\n" for event in events), media_type="application/x-ndjson"
        )

    app.include_router(routes(services))
    app.mount("/static", StaticFiles(directory=ROOT / "static"))
    return app
