"""Run the production Next UI and its private, single-process loopback API."""

import os
import secrets
import signal
import socket
import subprocess
import sys
from pathlib import Path

import uvicorn

from . import instructions
from .app import create_app

SITE = Path(__file__).resolve().parents[1] / "site"
HOST = "127.0.0.1"
NEXT = "node_modules/next/dist/bin/next"


def configure(args: list[str]) -> int:
    """Select providers explicitly. A missing live provider never enables a local signer."""
    match args:
        case [] | ["live"] | ["xai", "1password"]:
            grok, vault = True, True
        case ["offline"] | ["local"] | ["local", "local"]:
            grok, vault = False, False
        case ["xai", "local"]:
            grok, vault = True, False
        case _:
            raise SystemExit("Usage: ./preview/run [live | offline | xai local]")
    port = os.environ.get("PORT") or "8130"
    if not (port.isascii() and port.isdigit() and len(port) <= 5 and 1 <= int(port) <= 65535):
        raise SystemExit("PORT must be an integer from 1 to 65535.")
    os.environ.update(
        PREVIEW_GROK="1" if grok else "0",
        PREVIEW_SEAL="1" if vault else "0",
        SANTASHIELD_ANALYST="xai" if grok else "local",
        SANTASHIELD_VAULT="1password" if vault else "local",
    )
    if not grok:
        os.environ.pop("XAI_API_KEY", None)
    elif not instructions.available():
        raise SystemExit(
            "Set XAI_API_KEY in the environment or project .env, or run ./preview/run offline."
        )
    if vault:
        operator = os.getenv("SANTASHIELD_OP_REF") or "op://SantaShield/Orders/password"
        finance = os.getenv("SANTASHIELD_CLOSEOUT_REF") or "op://SantaShield/Closeout/password"
        if operator == finance:
            raise SystemExit("Choose different 1Password fields for activation and closeout.")
        os.environ.update(SANTASHIELD_OP_REF=operator, SANTASHIELD_CLOSEOUT_REF=finance)
    return int(port)


def node_env() -> dict[str, str]:
    # Never forward operator credentials, NODE_OPTIONS or user-defined NEXT_PUBLIC_*.
    return {
        **{k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ},
        "NEXT_TELEMETRY_DISABLED": "1",
        "NODE_ENV": "production",
    }


def prepare(site: Path) -> None:
    def npm(*args: str) -> None:
        subprocess.run(["npm", *args], cwd=site, env=node_env(), check=True)

    installed = site / "node_modules/.package-lock.json"
    install = (
        not installed.is_file()
        or not (site / NEXT).is_file()
        or not (site / "node_modules/typescript/bin/tsc").is_file()
        or any(
            (site / name).stat().st_mtime_ns > installed.stat().st_mtime_ns
            for name in ("package.json", "package-lock.json")
        )
    )
    if install:
        npm("ci", "--include=dev", "--no-audit", "--no-fund")

    def sources():
        yield installed
        for path in site.iterdir():
            if (
                path.is_file()
                and path.name != "next-env.d.ts"
                and path.suffix
                in {
                    ".ts",
                    ".js",
                    ".mjs",
                    ".json",
                }
            ):
                yield path
            elif path.name in {"app", "components", "lib", "public"}:
                yield path
                yield from path.rglob("*")

    built = site / ".next/BUILD_ID"
    if (
        install
        or not built.is_file()
        or any(path.stat().st_mtime_ns > built.stat().st_mtime_ns for path in sources())
    ):
        npm("run", "build")


def stop(child: subprocess.Popen) -> None:
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def serve(port: int) -> int:
    # The bound socket stays open until Uvicorn takes it. There is no free-port race.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, 0))
        listener.listen()
        api_port = listener.getsockname()[1]
        token = secrets.token_hex(32)
        os.environ["SANTA_BRIDGE_TOKEN"] = token

        async def watch_next():
            if child.poll() is not None:
                server.should_exit = True

        server = uvicorn.Server(
            uvicorn.Config(
                create_app(),
                host=HOST,
                port=api_port,
                access_log=False,
                proxy_headers=False,
                log_level="warning",
                callback_notify=watch_next,
                timeout_notify=1,
                timeout_graceful_shutdown=8,
            )
        )
        child = subprocess.Popen(
            ["node", NEXT, "start", "--hostname", HOST, "--port", str(port)],
            cwd=SITE,
            env={**node_env(), "SANTA_API_PORT": str(api_port), "SANTA_BRIDGE_TOKEN": token},
            stdin=subprocess.DEVNULL,
        )
        try:
            server.run(sockets=[listener])
            return child.returncode if child.returncode is not None else 1
        finally:
            stop(child)


def main() -> int:
    port = configure(sys.argv[1:])
    # Uvicorn re-raises termination signals after graceful shutdown. Let finally
    # reap the frontend on SIGTERM as well as a terminal interrupt.
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        prepare(SITE)
        return serve(port)
    except KeyboardInterrupt:
        return 0
    except OSError, subprocess.CalledProcessError:
        print(
            "Could not start SantaShield. Check Node.js, npm and the local build.", file=sys.stderr
        )
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
