"""Bind a release manifest to an independently supplied evaluation and launch scope."""

import hashlib
import json
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .ad_signer import review_note, sign_manifest
from .agent import now
from .clearance import Clearance, Digest, Proposal, evaluate
from .providers import ProviderError, Providers
from .verify import _unique, canonical

HERE = Path(__file__).parent
SAMPLE = HERE.parent / "examples" / "campaign"


class CheckDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    snapshot_id: Digest
    draft: Proposal
    use_grok: bool = False


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    review_id: str = Field(pattern=r"^[0-9a-f]{48}$")
    confirmed: bool


@dataclass(frozen=True)
class Reference:
    clearance: Clearance
    copy: str
    image: bytes
    source: str

    @property
    def snapshot_id(self) -> str:
        """Identify the displayed approval, including its verified file hashes and source."""
        snapshot = {"record": self.clearance.model_dump(), "source": self.source}
        return hashlib.sha256(canonical(snapshot)).hexdigest()


def reference() -> Reference:
    """All authority comes from the operator's files, never from a proposed ad."""
    configured = os.getenv("SANTASHIELD_CAMPAIGN_DIR")
    directory = Path(configured) if configured else SAMPLE
    source = "Operator export" if configured else "Sample evaluation"
    try:

        def read(name: str, size: int) -> bytes:
            file = directory / name
            if not file.is_file() or file.is_symlink() or file.stat().st_size > size:
                raise ValueError("Invalid input file")
            return file.read_bytes()

        raw = json.loads(read("clearance.json", 200_000), object_pairs_hook=_unique)
        if (
            not isinstance(raw["approval"], dict)
            or {"verdict", "evaluation_id"} & raw["approval"].keys()
        ):
            raise ValueError("Invalid scope")
        record = Clearance.model_validate(
            {
                "evaluation_id": raw["data"]["evaluation_id"],
                "verdict": raw["data"]["verdict"],
                **raw["approval"],
            }
        )
        copy = read("copy.txt", 40_000)
        image = read("creative.png", 16 * 1024 * 1024)
        text = copy.decode("utf-8")
        if not (
            1 <= len(text) <= 10_000
            and image.startswith(b"\x89PNG\r\n\x1a\n")
            and hashlib.sha256(image).hexdigest() == record.creative_sha256
            and hashlib.sha256(copy).hexdigest() == record.copy_sha256
        ):
            raise ValueError("Approval material mismatch")
        if os.getenv("SANTASHIELD_LIVE_AUBRIC") == "1":
            if not configured:
                raise ValueError("A real campaign export is required")
            source = "Aubric API configured"
        return Reference(record, text, image, source)
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        raise HTTPException(
            503, "The approval files are missing, invalid or no longer match."
        ) from None


def confirm_source(record: Reference):
    if record.source != "Aubric API configured":
        return
    from .aubric import AubricError, fetch_verdict

    try:
        if fetch_verdict(record.clearance.evaluation_id) != record.clearance.verdict:
            raise HTTPException(409, "The Aubric verdict has changed. Refresh the approved record.")
    except AubricError:
        raise HTTPException(503, "Aubric verification unavailable. Signing is disabled.") from None


def routes(services: Providers) -> APIRouter:
    router = APIRouter()
    pending: dict[str, tuple[float, Clearance, str]] = {}
    lock = threading.Lock()

    @router.get("/campaign")
    def campaign():
        return FileResponse(HERE / "static/campaign.html")

    @router.get("/api/campaign")
    def config():
        ref = reference()
        return {
            "snapshot_id": ref.snapshot_id,
            "record": ref.clearance.model_dump(),
            "copy": ref.copy,
            "source": ref.source,
            "grok": services.analyst == "Grok API",
            "signer": services.vault,
        }

    @router.get("/api/campaign/creative")
    def creative():
        return Response(content=reference().image, media_type="image/png")

    @router.post("/api/campaign/check")
    def check(body: CheckDraft):
        ref = reference()
        if body.snapshot_id != ref.snapshot_id:
            raise HTTPException(
                409, "The approval record changed. Reload the page before checking this draft."
            )
        confirm_source(ref)
        try:
            assessment = review_note(body.draft.note, services, use_grok=body.use_grok)
        except ProviderError:
            assessment = None
        result = evaluate(
            ref.clearance, body.draft, assessment, require_assessment=bool(body.draft.note)
        )
        review_id = None
        if result["verdict"] == "allow":
            with lock:
                instant = time.monotonic()
                for key in [key for key, entry in pending.items() if entry[0] <= instant]:
                    del pending[key]
                if len(pending) >= 128:
                    del pending[next(iter(pending))]
                review_id = secrets.token_hex(24)
                pending[review_id] = (instant + 120, ref.clearance, ref.source)
        return {
            **result,
            "review_id": review_id,
            "assessment": asdict(assessment) if assessment else None,
            "refetched": ref.source == "Aubric API configured",
        }

    @router.post("/api/campaign/sign")
    def sign(body: Confirm):
        if not body.confirmed:
            raise HTTPException(400, "Confirm this reviewed version before signing.")
        # Consume once, even if the signer is unavailable or the clearance has changed.
        with lock:
            item = pending.pop(body.review_id, None)
        if not item or item[0] <= time.monotonic():
            raise HTTPException(409, "Check this draft again before signing.")
        ref = reference()
        if ref.clearance != item[1] or ref.source != item[2]:
            raise HTTPException(409, "The approved record changed. Review the draft again.")
        confirm_source(ref)
        payload = {"kind": "ad-clearance-v1", **ref.clearance.model_dump(), "signed_at": now()}
        try:
            return sign_manifest(payload, services, confirmed=True)
        except ProviderError:
            raise HTTPException(
                503, "Signing failed. Check the configured key and retry review."
            ) from None

    return router
