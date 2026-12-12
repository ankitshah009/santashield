"""Exercise the local publisher in two tabs and independently check its downloaded proof."""

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import BrowserContext, Error, Page, Route, expect, sync_playwright

if not __package__:  # Also support python scripts/check_preview.py.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from preview.proof import verify
from santashield.verify import _unique

URL = "http://127.0.0.1:8131"
OUT = Path(__file__).resolve().parents[1] / "artifacts" / "publisher"
SIZES = ((390, 844), (1280, 720), (1440, 900), (1920, 1080))
READS = {
    "/",
    "/config",
    "/creative",
    "/static/mark.svg",
    "/static/icons.svg",
    "/static/dm-sans.woff2",
}
# The production Next build may append cache keys to these assets only.
NEXT_ASSET = re.compile(
    r"/_next/static/(?:[\w~-]+/)*[\w.~-]+\.(?:js|css|woff2?)(?:\?[^#]*)?", re.ASCII
)
WRITES = {"/api/start", "/api/read", "/api/sync", "/api/act", "/api/proof"}


def offline_keys() -> dict[str, str]:
    config = (
        httpx.get(f"{URL}/config", trust_env=False, follow_redirects=False)
        .raise_for_status()
        .json()
    )
    if (
        not isinstance(config, dict)
        or config.get("grok") is not False
        or config.get("sealing") is not False
    ):
        raise RuntimeError("Use the offline preview on port 8131 with both providers disabled.")
    keys = {"public_key": config.get("witness_key"), "approval_key": config.get("approval_key")}
    if not all(isinstance(k, str) and re.fullmatch("[a-f0-9]{64}", k) for k in keys.values()):
        raise RuntimeError("Missing local witness or approval key.")
    return keys


def private_response(response: httpx.Response) -> None:
    response.raise_for_status()
    if (
        "no-store" not in response.headers.get("cache-control", "")
        or response.headers.get("x-content-type-options") != "nosniff"
        or "x-santa-bridge" in response.headers
    ):
        raise RuntimeError(f"Unexpected response headers for {response.url.path}")


def page_nonce(response: httpx.Response) -> str:
    private_response(response)
    policy = response.headers.get("content-security-policy", "")
    directives = {item.strip() for item in policy.split(";")}
    required = {
        "default-src 'self'",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    }
    nonce = re.search(r"'nonce-([a-zA-Z0-9+/_=-]+)'", policy)
    if (
        not required <= directives
        or not nonce
        or f"script-src 'self' {nonce[0]} 'strict-dynamic'" not in directives
        or f'nonce="{nonce[1]}"' not in response.text
    ):
        raise RuntimeError("The production HTML and its content security policy disagree.")
    return nonce[1]


def check_bridge() -> str:
    """Exercise both servers with exact request bytes, including a valid last-wins edit."""
    origin = {"Origin": URL}
    marker = {"X-SantaShield": "preview"}
    headers = origin | marker | {"Content-Type": "application/json"}
    with httpx.Client(base_url=URL, trust_env=False, follow_redirects=False, timeout=15) as client:
        if page_nonce(client.get("/")) == page_nonce(client.get("/")):
            raise RuntimeError("The same script nonce appeared on two page loads.")
        private_response(client.get("/config"))
        for name, path, sent, expected in (
            ("missing origin", "start", marker, 403),
            ("foreign origin", "start", headers | {"Origin": "https://other.invalid"}, 403),
            ("missing preview header", "start", origin, 403),
            ("wrong preview header", "start", headers | {"X-SantaShield": "other"}, 403),
            ("wrong media type", "start", headers | {"Content-Type": "text/plain"}, 403),
            ("unknown action", "unknown", headers, 404),
            ("query on action", "start?extra=1", headers, 404),
        ):
            response = client.post("/api/" + path, headers=sent, json={})
            if response.status_code != expected:
                raise RuntimeError(f"Bridge {name} returned HTTP {response.status_code}.")

        # A browser-supplied bridge header must never replace the server's private one.
        started = client.post("/api/start", headers=headers | {"X-Santa-Bridge": "fake"}, json={})
        private_response(started)
        state = started.json()
        raw = (
            '{"session_id":"' + state["session_id"] + '","revision":1,"action":"edit",'
            r'"values":{"budget_cents":500000,"budget_\u0063ents":600000}}'
        )
        duplicate = client.post("/api/act", headers=headers, content=raw)
        if duplicate.status_code != 400:
            raise RuntimeError(f"Ambiguous edit returned HTTP {duplicate.status_code}.")
        saved = client.post("/api/read", headers=headers, json={"session_id": state["session_id"]})
        private_response(saved)
        if saved.json() != state:
            raise RuntimeError("An ambiguous edit changed the publisher state.")
    return "PASS Next and Python · origin, headers, actions, duplicate JSON, caching and CSP"


def restrict(context: BrowserContext, errors: list[str]) -> None:
    def local(route: Route) -> None:
        request = route.request
        # Compare the whole target, including any query, even for API requests.
        target = request.url.removeprefix(URL)
        allowed = (
            request.method == "GET"
            and (target in READS or NEXT_ASSET.fullmatch(target))
            or request.method == "POST"
            and target in WRITES
        )
        if request.url.startswith(f"{URL}/") and allowed:
            route.continue_()
        else:
            errors.append("Blocked a request outside the offline publisher flow")
            route.abort()

    context.route("**/*", local)
    context.route_web_socket("**/*", lambda ws: (errors.append("WebSocket"), ws.close()))
    context.on("page", lambda page: page.on("pageerror", lambda error: errors.append(str(error))))
    context.on(
        "response",
        lambda response: (
            errors.append(f"HTTP {response.status} at {urlsplit(response.url).path}")
            if response.status >= 400
            else None
        ),
    )
    context.on(
        "requestfailed",
        lambda request: (
            errors.append(f"Failed request to {urlsplit(request.url).path}")
            if request.url != f"{URL}/api/sync"
            else None
        ),
    )


def layout(page: Page, label: str, errors: list[str]) -> None:
    page.evaluate("document.fonts.ready")
    overflow = page.evaluate(
        """() => Math.max(...[document.documentElement, ...document.querySelectorAll('dialog[open]')]
              .map(el => el.scrollWidth - el.clientWidth))"""
    )
    if overflow > 1:
        errors.append(f"{label} has {overflow}px horizontal overflow")


def exercise(
    context: BrowserContext, folder: Path, keys: dict[str, str], errors: list[str]
) -> None:
    page = context.new_page()

    def shot(label: str, selector: str) -> None:
        page.locator(selector).wait_for()
        page.mouse.move(2, 2)
        layout(page, label, errors)
        page.screenshot(
            path=folder / f"{label}.png",
            full_page=label not in {"proof", "tamper"},
            animations="disabled",
            caret="hide",
        )

    page.goto(URL)
    shot("landing", "#try-campaign")
    page.locator("#try-campaign").click()
    shot("initial", "body[data-state=paused]")
    expect(page.locator("#try-campaign")).to_be_hidden()
    expect(page.locator("#compare")).to_contain_text("$50,000")
    page.locator("#primary").click()
    shot("ready", "body[data-state=ready]")
    page.locator("#primary").click()
    shot("active", "body[data-state=active]")
    expect(page.locator("#count")).to_have_text("3")

    href = page.locator("#other").evaluate("link => link.href")
    if not re.fullmatch(re.escape(URL) + r"/#judge=[a-f0-9]{32}", href):
        raise RuntimeError("Expected the local publisher link for the active session.")
    publisher = context.new_page()
    publisher.goto(href)
    publisher.locator("#budget-input").fill("7299.13")
    expect(publisher.locator("#try-campaign")).to_be_hidden()
    expect(publisher.locator("#ask")).to_be_hidden()
    layout(publisher, "publisher form", errors)
    publisher.locator("#apply").click()
    # Never reload the review tab. The revision must arrive through the app's sync path.
    page.locator("body[data-state=paused]").wait_for()
    expect(page.locator("#compare")).to_contain_text("$7,299.13")
    expect(page.locator("#count")).to_have_text("4")
    page.bring_to_front()
    shot("changed", "body[data-state=paused]")

    page.locator("#proof").click()
    shot("proof", "#integrity[data-valid=yes]")
    page.locator("#mutate").click()
    shot("tamper", "#integrity[data-valid=no]")
    page.locator("#mutate").click()
    page.locator("#integrity[data-valid=yes]").wait_for()
    with page.expect_download() as saved:
        page.locator("#download-proof").click()
    download = saved.value.path()
    bundle = json.loads(download.read_bytes(), object_pairs_hook=_unique)
    if not verify(bundle, **keys):
        raise RuntimeError("The downloaded proof failed independent verification.")
    payload = bundle["payload"]
    if (
        payload["status"] != "paused"
        or payload["revision"] != 4
        or payload["changes"]
        != [{"field": "budget_cents", "approved": 500_000, "current": 729_913}]
        or [item["event"]["action"] for item in bundle["events"]]
        != ["start", "restore", "activate", "edit"]
    ):
        raise RuntimeError("Proof does not describe this four-step budget change.")


def run(size: tuple[int, int], keys: dict[str, str]) -> str:
    width, height = size
    label = f"{width}x{height}"
    folder = OUT / label
    errors = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    service_workers="block",
                    reduced_motion="reduce",
                    accept_downloads=True,
                )
                restrict(context, errors)
                exercise(context, folder, keys, errors)
            finally:
                browser.close()
    except (Error, AssertionError, RuntimeError, OSError, ValueError, KeyError) as exc:
        errors.append(str(exc))
    if errors:
        # Browser diagnostics can include a session-bearing fragment.
        return f"FAIL {label}\n" + re.sub("[0-9a-f]{32}", "[redacted]", "\n".join(errors))
    return f"PASS {label} · two-tab pause, tamper, restore and downloaded proof"


def main() -> int:
    keys = offline_keys()
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        jobs = [pool.submit(check_bridge), *(pool.submit(run, size, keys) for size in SIZES)]
        reports = [job.result() for job in jobs]
    print("\n".join(reports))
    return int(any(report.startswith("FAIL") for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
