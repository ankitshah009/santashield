"""Read-only SantaShield setup checks. Do not authenticate or exercise any provider."""

import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTS = (8125, 8126, 8127, 8128)


def runtime_ready() -> bool:
    if sys.version_info[:2] != (3, 14) or not shutil.which("uv"):
        return False
    try:
        # Importing the factory checks dependencies without creating the SQLite ledger.
        for module in ("santashield.app", "uvicorn", "httpx", "dotenv"):
            importlib.import_module(module)
    except ImportError, OSError, RuntimeError:
        return False
    return True


def key_status(path: Path) -> str:
    key = os.getenv("XAI_API_KEY")
    source = "environment"
    if not key:
        source = ".env"
        if not path.is_file() or path.is_symlink():
            return "absent. For Grok API mode, set XAI_API_KEY or use the hidden ./demo xai prompt."
        try:
            from dotenv import dotenv_values

            key = dotenv_values(path, interpolate=False).get("XAI_API_KEY")
        except ImportError, ValueError, OSError:
            return "could not check .env. Check file access and the project installation."
    # A shape check catches placeholders and pasted shell syntax. It cannot verify access.
    if not key or not re.fullmatch(r"xai-[A-Za-z0-9_.-]{20,}", key):
        return f"check XAI_API_KEY in {source}. Expected a dedicated xai- key."
    return f"key format looks plausible in {source}. No API call made."


def account_count(op: str) -> int | None:
    # Restrict the child to local CLI configuration. Do not pass provider credentials.
    allowed = ("HOME", "PATH", "USER", "XDG_CONFIG_HOME", "OP_CONFIG_DIR")
    try:
        completed = subprocess.run(
            [op, "account", "list", "--format=json", "--cache=false"],
            env={k: os.environ[k] for k in allowed if k in os.environ},
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            check=True,
            timeout=3,
        )
        accounts = json.loads(completed.stdout)
    except OSError, ValueError, RecursionError, subprocess.SubprocessError:
        return None
    return len(accounts) if isinstance(accounts, list) else None


def vault_status() -> str:
    op = shutil.which("op")
    if not op:
        return "CLI missing. Install 1Password CLI for vault signing."
    count = account_count(op)
    label = f"CLI installed. Local accounts {count if count is not None else 'unknown'}."
    if os.getenv("OP_SERVICE_ACCOUNT_TOKEN"):
        return label + " Service account token present, unchecked."
    if not count:
        return label + " For vault signing, check desktop CLI integration or a scoped account."
    return label + " Check that the intended demo account is unlocked before vault signing."


def demo_status(port: int) -> str:
    # Direct loopback GET only. No proxy, redirect following, credentials or session creation.
    connection = HTTPConnection("127.0.0.1", port, timeout=0.6)
    try:
        connection.request("GET", "/api/workshop")
        response = connection.getresponse()
        if response.status == 200:
            body = json.loads(response.read(65_537))
            if isinstance(body, dict):
                analyst, vault = body.get("analyst"), body.get("vault")
                if analyst in ("Local rules", "Grok CLI", "Grok API") and vault in (
                    "Local key",
                    "1Password",
                ):
                    return f"{analyst} · {vault}"
    except HTTPException, OSError, ValueError, RecursionError:
        return "unreachable"
    finally:
        connection.close()
    return "unrecognized response"


def main() -> int:
    ready = runtime_ready()
    print("Runtime ·", "uv, Python 3.14 and app imports OK" if ready else "check installation")
    if not ready:
        print("Install uv and run uv sync --python 3.14 --frozen from the project root.")
    print("xAI ·", key_status(ROOT / ".env"))
    print("1Password ·", vault_status())
    print("Selected modes only. No credentials or vault access tested.")
    for port in PORTS:
        print(f"{port} · {demo_status(port)}")
    print("Start ./demo for offline mode or ./demo xai for Grok with a local signing key.")
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
