"""Only loopback clients may interact with this single-process publisher sandbox."""

import asyncio
import json
import os
import secrets
import sqlite3
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal, TypedDict
from zipfile import ZipFile, ZipInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, with_config
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from santashield.providers import (
    OP_UNLOCK_TIMEOUT,
    ProviderError,
    Providers,
    op_desktop_auth,
    op_environment,
)
from santashield.verify import _unique, canonical

from . import activation, instructions
from .audit import Auditor
from .engine import DEMO_PIN, Engine
from .proof import Witness, verify
from .race import BudgetDemo
from .seal import seal

ROOT = Path(__file__).resolve().parent
MAX_REVISIONS = 128
Revision = Annotated[int, Field(ge=1, le=2**31 - 1)]
VaultStatus = Literal["disabled", "unavailable", "needs_unlock", "configured"]


def _vault_probe(*, connect: bool) -> VaultStatus:
    """Only explicit desktop sign-in may prompt. No probe reads any vault fields."""
    env = op_environment(passive=not connect)
    if connect:
        # whoami only checks an existing session and cannot start desktop authorization.
        desktop = op_desktop_auth(env)
        command = ["op", "signin" if desktop else "whoami"]
        timeout = OP_UNLOCK_TIMEOUT if desktop else 12
    else:
        command = ["op", "account", "list", "--format=json", "--cache=false"]
        timeout = 2
    try:
        result = subprocess.run(
            command,
            check=False,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if connect else subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        if result.returncode:
            return "needs_unlock"
        if connect:
            return "configured"
        accounts = json.loads(result.stdout)
        if not isinstance(accounts, list) or not all(isinstance(item, dict) for item in accounts):
            return "unavailable"
        return "configured" if accounts else "needs_unlock"
    except subprocess.TimeoutExpired:
        return "needs_unlock" if connect else "unavailable"
    except OSError, subprocess.SubprocessError, ValueError, RecursionError:
        return "unavailable"


def _reject_constant(_: str):
    raise ValueError("Non-finite JSON number")


def _text(value: str) -> str:
    if not value.strip() or any(not c.isprintable() and c not in "\r\n\t" for c in value):
        raise ValueError("Expected readable text.")
    return value


ShortText = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_text)]
Name = Annotated[str, Field(min_length=1, max_length=128)]


@with_config(ConfigDict(extra="forbid", strict=True))
class Edits(TypedDict, total=False):
    copy: ShortText
    budget_cents: Annotated[int, Field(ge=1, le=100_000_000)]
    market: Name
    ad_account: Name
    destination: Annotated[str, Field(min_length=1, max_length=2048)]


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Session(Start):
    session_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class Version(Session):
    revision: Revision

    def require_capacity(self) -> None:
        # Engine.act compares the same revision under its own lock. A smaller
        # or replayed client value cannot advance a session past this limit.
        if self.revision >= MAX_REVISIONS:
            raise HTTPException(409, "Revision limit reached. Start a new simulation.")


class Action(Version):
    action: Literal["restore", "activate", "edit"]
    values: Edits | None = None


class Note(Version):
    note: ShortText
    consent: bool


class NewRace(Start):
    action: Literal["run"]


class ResumeRace(Start):
    action: Literal["recover", "revoke"]
    pool: str = Field(pattern=r"^[0-9a-f]{32}$")


class SealRequest(Start):
    pool: str = Field(pattern=r"^[0-9a-f]{32}$")
    signature: str = Field(pattern=r"^[0-9a-f]{128}$")


def create_app(*, race_dir: Path | None = None) -> FastAPI:
    bridge = os.getenv("SANTA_BRIDGE_TOKEN", "").encode()
    database = Engine()
    witness = Witness()
    auditor = Auditor()
    running = threading.Lock()
    budget_path = race_dir or ROOT.parent / ".local" / "budget"
    provider = Providers() if os.getenv("PREVIEW_SEAL") == "1" else None
    closeout_provider = (
        Providers(reference=os.getenv("SANTASHIELD_CLOSEOUT_REF") or None)
        if provider is not None
        else None
    )
    database.require_activation = provider is not None
    activating: set[str] = set()
    sealing = bool(provider and provider.vault_live)
    vault_lock = threading.Lock()
    vault_expires = 0.0
    vault_status: VaultStatus = "unavailable"

    def status(*, connect: bool = False) -> VaultStatus:
        nonlocal vault_status, vault_expires
        if provider is None:
            return "disabled"
        if not sealing:
            return "unavailable"
        if not vault_lock.acquire(blocking=not connect):
            raise HTTPException(429, "1Password is already checking the connection.")
        try:
            if connect or time.monotonic() >= vault_expires:
                vault_status = _vault_probe(connect=connect)
                vault_expires = time.monotonic() + 30
            return vault_status
        finally:
            vault_lock.release()

    pending: dict[str, dict] = {}
    grok = instructions.available()
    # A single process owns this in-memory database. Long polls share the same
    # condition as the write path so the revision check cannot miss an update.
    updates = asyncio.Condition()
    proposing = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        yield
        database.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if bridge:
            supplied = request.headers.getlist("x-santa-bridge")
            if len(supplied) != 1 or not secrets.compare_digest(supplied[0].encode(), bridge):
                return JSONResponse({"detail": "Use the local SantaShield preview."}, 403)
        if request.method == "POST":
            origin = request.headers.get("origin")
            if (
                (origin and origin != str(request.base_url).rstrip("/"))
                or request.headers.get("x-santashield") != "preview"
                or request.headers.get("content-type", "").split(";")[0] != "application/json"
            ):
                return JSONResponse({"detail": "Use the local SantaShield preview."}, 403)
            size = request.headers.get("content-length", "")
            if not size.isascii() or not size.isdigit() or len(size) > 5 or int(size) > 16384:
                return JSONResponse({"detail": "Invalid request size."}, 413)
            try:
                data = await request.body()
                body = json.loads(
                    data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant
                )
                if len(data) != int(size) or not isinstance(body, dict):
                    raise ValueError
            except ValueError, RecursionError:
                return JSONResponse({"detail": "Expected a single JSON object."}, 400)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "default-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; "
                    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Check the request fields and revision."}, 422)

    @app.exception_handler(KeyError)
    async def expired(request, exc):
        return JSONResponse({"detail": "Session expired. Start a new simulation."}, 404)

    @app.get("/creative")
    def image():
        return FileResponse(
            ROOT.parent / "examples" / "campaign" / "creative.png", media_type="image/png"
        )

    @app.get("/example.zip")
    def example():
        campaign = ROOT.parent / "examples" / "campaign"
        body = BytesIO()
        with ZipFile(body, "w") as archive:
            archive.writestr(ZipInfo("manifest.json"), (ROOT / "manifest.json").read_bytes())
            for name in ("creative.png", "copy.txt", "launch.json"):
                archive.writestr(ZipInfo(name), (campaign / name).read_bytes())
        return Response(
            body.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="evergreen-sample.zip"'},
        )

    @app.get("/config")
    def config():
        return {
            "approval_key": DEMO_PIN,
            "witness_key": witness.public_key,
            "audit_key": auditor.public_key,
            "grok": grok,
            "sealing": sealing,
            "vault_status": status(),
        }

    @app.post("/api/connect")
    def connect(body: Start):
        return {"vault_status": status(connect=True)}

    @app.post("/api/race")
    def race(body: NewRace | ResumeRace):
        # Bound the local demo's process count. SQLite coordinates the buyers.
        if not running.acquire(blocking=False):
            raise HTTPException(429, "The budget exercise is busy. Retry shortly.")
        try:
            demo = BudgetDemo(budget_path)
            if isinstance(body, NewRace):
                state = demo.run()
            elif body.action == "recover":
                state = demo.recover(body.pool)
            else:
                state = demo.revoke(body.pool)
            audit = auditor.issue(state)
            if sealing and audit["phase"] == "revoked":
                pending[body.pool] = audit
                if len(pending) > 64:
                    pending.pop(next(iter(pending)))
            return audit
        except KeyError:
            raise HTTPException(404, "Unknown simulation.") from None
        except RuntimeError, ValueError, OSError, sqlite3.Error, subprocess.SubprocessError:
            raise HTTPException(409, "Spending records could not be confirmed.") from None
        finally:
            running.release()

    @app.post("/api/seal")
    def countersign(body: SealRequest):
        if not sealing:
            raise HTTPException(403, "1Password closeout signing is disabled.")
        if not running.acquire(blocking=False):
            raise HTTPException(429, "Another budget operation is in progress.")
        try:
            audit = pending.get(body.pool)
            if not audit or body.signature != audit["signature"]:
                raise HTTPException(409, "Review a fresh closeout before signing.")
            # Never let the client or model supply the financial records to sign.
            latest = BudgetDemo(budget_path).result(body.pool)
            if canonical(latest) != canonical({k: audit[k] for k in latest}):
                raise ValueError
            signed = seal(audit, auditor_key=auditor.public_key, provider=closeout_provider)
            del pending[body.pool]
            return signed
        except ProviderError:
            raise HTTPException(503, "1Password could not sign. No closeout issued.") from None
        except KeyError, RuntimeError, ValueError, OSError, sqlite3.Error:
            raise HTTPException(409, "Spending records could not be verified.") from None
        finally:
            running.release()

    @app.post("/api/start")
    def start(body: Start):
        return database.start()

    @app.post("/api/read")
    def read(body: Session):
        return database.read(body.session_id)

    @app.post("/api/sync")
    async def sync(body: Version):
        # Notify peer tabs on changes. A timeout also checks for unannounced drift.
        deadline = asyncio.get_running_loop().time() + 6
        async with updates:
            while True:
                state = await run_in_threadpool(database.read, body.session_id)
                remaining = deadline - asyncio.get_running_loop().time()
                if state["revision"] != body.revision or remaining <= 0:
                    return state
                try:
                    await asyncio.wait_for(updates.wait(), timeout=remaining)
                except TimeoutError:
                    return await run_in_threadpool(database.read, body.session_id)

    async def transition(body: Action, authorization: tuple[dict, str] | None = None):
        async with updates:
            body.require_capacity()
            try:
                state = await run_in_threadpool(
                    database.act,
                    body.session_id,
                    body.revision,
                    body.action,
                    body.values,
                    authorization=authorization,
                )
            except RuntimeError:
                raise HTTPException(
                    409, "The saved ad changed or cannot be activated. Check the latest version."
                ) from None
            except ValueError, TypeError, OverflowError:
                raise HTTPException(
                    422, "Check the budget, copy, account, market and HTTPS address."
                ) from None
            updates.notify_all()
            return state

    def current(body: Version):
        state = database.read(body.session_id)
        if state["revision"] != body.revision:
            raise HTTPException(409, "Another tab changed the ad. Review the latest version.")
        return state

    @app.post("/api/act")
    async def act(body: Action):
        if body.action != "activate" or provider is None:
            return await transition(body)
        body.require_capacity()
        if body.values is not None:
            raise HTTPException(422, "Only edits accept values.")
        # Only one operator prompt per session at a time. Do not hold the update
        # condition or database lock during the vault call. A peer may still edit.
        if body.session_id in activating:
            raise HTTPException(409, "Activation is already in progress.")
        activating.add(body.session_id)
        try:
            ready = await run_in_threadpool(current, body)
            try:
                receipt = await run_in_threadpool(
                    activation.issue, ready, provider=provider, approval_key=DEMO_PIN
                )
            except ProviderError:
                raise HTTPException(
                    503, "1Password could not sign. Activation cancelled."
                ) from None
            except ValueError:
                raise HTTPException(409, "Restore the approved ad before activation.") from None
            return await transition(body, (receipt, provider.public_key))
        finally:
            activating.discard(body.session_id)

    @app.post("/api/suggest")
    async def suggest(body: Note):
        if not body.consent or not grok:
            raise HTTPException(403, "Grok suggestions are disabled.")
        if proposing.locked():
            raise HTTPException(429, "One suggestion is already running. Try again shortly.")
        async with proposing:
            await run_in_threadpool(current, body)
            body.require_capacity()
            try:
                edits = await run_in_threadpool(instructions.propose, body.note)
            except ValueError:
                raise HTTPException(
                    502, "No draft available. Try a clear budget or copy change."
                ) from None
            await run_in_threadpool(current, body)
            return {"values": edits, "revision": body.revision}

    @app.post("/api/proof")
    def proof(body: Version):
        state = current(body)
        try:
            bundle = witness.issue(state)
            if not verify(bundle, public_key=witness.public_key, approval_key=DEMO_PIN):
                raise ValueError
        except ValueError:
            raise HTTPException(
                409, "Could not verify the complete history. No proof was issued."
            ) from None
        return bundle

    return app
