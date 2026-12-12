"""Exercise local file checks and verify the downloaded budget audits on offline port 8131."""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from threading import Lock
from zipfile import BadZipFile, ZipFile

import httpx
from playwright.sync_api import Error, Page, Route, expect, sync_playwright

from preview.audit import verify
from santashield.verify import _unique
from scripts.check_preview import NEXT_ASSET, READS, URL, layout

SIZES = ((360, 740), (390, 844), (1280, 720), (1440, 810))
STEPS = (("run", "interrupted"), ("recover", "recovered"), ("revoke", "revoked"))
RACE = Lock()


def check_files(page: Page, pin: str, errors: list[str], *, trigger: str = "#own") -> None:
    page.locator(trigger).click()
    with page.expect_download() as download:
        page.locator('#files [href="/example.zip"]').click()
    with ZipFile(download.value.path()) as sample:
        names = ("manifest.json", "launch.json", "creative.png", "copy.txt")
        if sorted(sample.namelist()) != sorted(names):
            raise RuntimeError("Unexpected sample ZIP contents")
        manifest, settings, creative, copy = map(sample.read, names)

    result = page.locator("#match-result")

    def pick(field: str, data: bytes) -> None:
        page.locator(f"#{field}-file").set_input_files(
            {"name": field + ".bin", "mimeType": "application/octet-stream", "buffer": data}
        )
        expect(result).to_be_hidden()

    def submit(message: str, ok: str = "no") -> None:
        page.locator("#verify-files").click()
        expect(result).to_have_attribute("data-ok", ok)
        expect(result).to_contain_text(message)
        expect(result).to_be_in_viewport(ratio=1)
        layout(page, "File result", errors)

    page.locator("#sample-key").click()
    expect(page.locator("#trusted-key")).to_have_value(pin)
    pick("manifest", manifest)
    pick("settings", settings)
    pick("creative", creative)
    pick("copy", copy)
    submit("all seven settings match", "yes")
    pick("settings", json.dumps(json.loads(settings) | {"budget_cents": 500_001}).encode())
    submit("$5,000 → $5,000.01")
    pick("settings", settings)
    pick("copy", copy + b"\n")
    pick("creative", creative + b"\0")
    submit("Creative changed")
    expect(result).to_contain_text("Ad copy changed")
    pick("creative", creative)
    pick("copy", copy)
    for field, data in (("manifest", manifest), ("settings", settings)):
        pick(field, data.replace(b'"market":', b'"mark\\u0065t":"US","market":'))
        submit("Could not verify")
        pick(field, data)
    page.locator("#trusted-key").fill("0" * 64)
    submit("Could not verify")
    page.locator("#files .x").click()
    expect(page.locator("#files")).to_be_hidden()


def check_race(page: Page, keys: dict[str, str], errors: list[str], *, origin: str = URL) -> None:
    page.locator("#race").click()
    panel = page.locator("#race-panel")
    expect(panel).to_have_attribute("data-phase", "ready")
    expect(page.locator("#race-export")).to_be_hidden()
    receipts = None
    for action, phase in STEPS:
        # Only the local server's worker simulation requires exclusive access.
        with (
            RACE if origin == URL else nullcontext(),
            page.expect_response(origin + "/api/race", timeout=32_000) as reply,
        ):
            page.locator("#race-" + action).click()
        if not reply.value.ok:
            raise RuntimeError(f"Race {action} returned HTTP {reply.value.status}")
        expect(panel).to_have_attribute("data-phase", phase)
        expect(page.locator("#race-held")).to_have_text("$2,000" if action == "run" else "$0")
        expect(page.locator("#race-free")).to_have_text("$1,000")
        expect(page.locator("#race-delivery")).to_have_text("$4,000 · 2 receipts")
        expect(page.locator("#race-balance")).to_have_text(
            "$2,000 to reconcile" if action == "run" else "Balanced"
        )
        layout(page, phase, errors)
        with page.expect_download() as download:
            page.locator("#race-export").click()
        raw = download.value.path().read_bytes()
        audit = json.loads(raw.decode(), object_pairs_hook=_unique)
        if raw != reply.value.body() or not verify(audit, **keys) or audit["phase"] != phase:
            raise RuntimeError(f"Invalid downloaded audit for {phase}")
        observed = audit["exchange"]["receipts"]
        if len(observed) != 2 or (receipts is not None and observed != receipts):
            raise RuntimeError("Exchange receipts changed during retry or revocation")
        receipts = observed
    if not any(
        order["cents"] == 100 and order["status"] == "denied" and order["reason"] == "revoked"
        for order in audit["orders"]
    ):
        raise RuntimeError("Missing revoked one-dollar request")
    expect(page.locator("#race-log")).to_contain_text("$1 request denied")
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()


def run(size: tuple[int, int], keys: dict[str, str]) -> str:
    width, height = size
    label = f"{width}x{height}"
    errors = []
    phase = "load"
    sync = None

    def local(route: Route) -> None:
        nonlocal phase, sync
        request = route.request
        path = request.url.removeprefix(URL)
        allowed = False
        if phase == "load" and request.method == "GET":
            allowed = path in READS or path == "/example.zip" or bool(NEXT_ASSET.fullmatch(path))
            if path == "/example.zip":
                phase = "files"
        elif phase == "race" and request.method == "GET":
            # Newly inserted order and timeline icons use the shared SVG sprite.
            allowed = path == "/static/icons.svg" or bool(NEXT_ASSET.fullmatch(path))
        elif request.method == "POST":
            if path == "/api/sync":
                # During file selection, allow only the preexisting simulator poll.
                if phase == "load" and sync is None:
                    sync = request.post_data
                allowed = bool(sync) and request.post_data == sync
            elif path == "/api/start":
                allowed = phase == "load" and request.post_data == "{}"
            elif path == "/api/race":
                allowed = phase == "race"
        if allowed and request.url.startswith(URL + "/"):
            route.continue_()
        else:
            errors.append(f"Blocked unexpected {request.resource_type} request during {phase}")
            route.abort()

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    is_mobile=width < 500,
                    has_touch=width < 500,
                    reduced_motion="reduce",
                    service_workers="block",
                    accept_downloads=True,
                )
                context.route("**/*", local)
                context.route_web_socket(
                    "**/*", lambda ws: (errors.append("WebSocket"), ws.close())
                )
                page = context.new_page()
                page.on("pageerror", lambda _: errors.append("Browser error"))
                page.set_default_timeout(8_000)
                page.goto(URL)
                page.locator("#try-campaign").click()
                page.locator("body[data-state=paused]").wait_for()
                check_files(page, keys["approval_key"], errors)
                phase = "race"
                check_race(page, keys, errors)
            finally:
                browser.close()
    except (Error, AssertionError, RuntimeError, OSError, ValueError, KeyError, BadZipFile) as exc:
        errors.append(re.sub("[a-f0-9]{32,}", "[redacted]", str(exc).split("\n")[0]))
    if errors:
        return f"FAIL {label} · " + " · ".join(errors)
    return f"PASS {label} · local export, holds and three signed budget audits"


def main() -> int:
    config = (
        httpx.get(URL + "/config", trust_env=False, follow_redirects=False)
        .raise_for_status()
        .json()
    )
    if config.get("grok") is not False or config.get("sealing") is not False:
        raise SystemExit("Use the offline preview on port 8131 with both providers disabled.")
    keys = {"public_key": config["audit_key"], "approval_key": config["approval_key"]}
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        results = list(pool.map(partial(run, keys=keys), SIZES))
    print("\n".join(results))
    return int(any(result.startswith("FAIL") for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
