"""Read a stored Aubric verdict. Only the operator can set the API origin."""

import json
import os
import re

import httpx

from .verify import _unique

_MAX_REPORT = 1024 * 1024
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


class AubricError(RuntimeError):
    """A lookup could not establish a verdict. Do not sign or fall back."""


def _invalid_number(_: str) -> None:
    raise AubricError("Aubric report contains invalid JSON.")


def _origin() -> str:
    origin = os.environ.get("AUBRIC_PLATFORM_URL", "")
    parts = re.fullmatch(r"https://([A-Za-z0-9.-]+)(?::([0-9]{1,5}))?/?", origin)
    if (
        not parts
        or len(parts[1]) > 253
        or not all(_LABEL.fullmatch(label) for label in parts[1].split("."))
        or not 1 <= int(parts[2] or "443") <= 65535
    ):
        raise AubricError("Set AUBRIC_PLATFORM_URL to the organization's HTTPS origin.")
    return origin.removesuffix("/")


def fetch_verdict(evaluation_id: str) -> str:
    """Fetch one report by ID with sessions:read. Never accept an API URL from a draft."""
    if not isinstance(evaluation_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_~-][A-Za-z0-9_.~-]{0,127}", evaluation_id
    ):
        raise AubricError("Invalid Aubric evaluation ID.")
    url = f"{_origin()}/v1/sessions/evaluations/{evaluation_id}"
    key = os.environ.get("AUBRIC_API_KEY", "")
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise AubricError("Set AUBRIC_API_KEY to a read-only organization key.")
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        "Cache-Control": "no-cache",
    }
    try:
        with httpx.stream(
            "GET", url, headers=headers, timeout=8, follow_redirects=False, trust_env=False
        ) as response:
            if response.status_code != 200:
                raise AubricError("Aubric did not return a report.")
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > _MAX_REPORT:
                    raise AubricError("Aubric report exceeds the size limit.")
                body.extend(chunk)
        report = json.loads(
            body.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_number
        )
        data = report["data"]
        verdict = data["verdict"]
        if (
            data["evaluation_id"] != evaluation_id
            or report.get("meta", {}).get("evaluation_id", evaluation_id) != evaluation_id
            or verdict not in ("pass", "revise", "block")
        ):
            raise AubricError("Aubric report ID or verdict did not match the expected format.")
        return verdict
    except (
        httpx.HTTPError,
        httpx.InvalidURL,
        httpx.StreamError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        # HTTP and parsing errors can contain credentials or confidential report text.
        raise AubricError("Could not retrieve a valid Aubric evaluation.") from None
