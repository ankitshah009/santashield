"""Smoke-test an isolated SantaShield reviewer on the deployed site or its loopback stage.

No operator credentials, live providers or user uploads are involved. The Python
verifiers check browser downloads independently. Only the demo approval key is
pinned outside the deployment. The witness and audit keys come from /config.
"""

import argparse
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile

from playwright.sync_api import BrowserContext, Error, Page, Route, expect, sync_playwright

from preview.engine import DEMO_PIN
from preview.proof import verify
from santashield.verify import _unique
from scripts.check_preview import NEXT_ASSET, READS, layout
from scripts.check_tools import check_files, check_race

OUT = Path(__file__).resolve().parents[1] / "artifacts" / "hosted"
SIZES = ((360, 740), (768, 1024), (1440, 900))
AUTH = "__Host-santa-review"
GET = READS | {"/login", "/example.zip"}
POST = {
    "/auth/session",
    "/auth/logout",
    "/api/start",
    "/api/act",
    "/api/read",
    "/api/sync",
    "/api/proof",
    "/api/race",
}


class CheckFailure(RuntimeError):
    """Only constant, safe-to-print reasons from this checker."""


def target(url: str) -> str:
    """Reject userinfo, query tokens, custom paths, and unrelated deployment hosts."""
    if re.fullmatch(r"https://santashield(?:-[a-z0-9-]+)?\.vercel\.app/?", url):
        return url.removesuffix("/")
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):([1-9]\d{0,4})/?", url)
    if match and int(match[1]) <= 65535:
        return url.removesuffix("/")
    raise argparse.ArgumentTypeError("Use the SantaShield Vercel origin or a loopback stage URL.")


def permitted(origin: str, method: str, url: str) -> bool:
    if not url.startswith(origin + "/"):
        return False
    path = url[len(origin) :]
    return (
        method == "GET"
        and (path in GET or NEXT_ASSET.fullmatch(path) is not None)
        or method == "POST"
        and path in POST
    )


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise CheckFailure(reason)


def review_keys(config: dict) -> tuple[dict[str, str], dict[str, str]]:
    require(
        config.get("hosted") is True
        and config.get("grok") is False
        and config.get("sealing") is False
        and config.get("vault_status") == "disabled",
        "The signed-in workspace is not the provider-free hosted sample.",
    )
    witness, audit = config["witness_key"], config["audit_key"]
    require(
        config["approval_key"] == DEMO_PIN
        and all(isinstance(k, str) and re.fullmatch("[a-f0-9]{64}", k) for k in (witness, audit))
        and len({DEMO_PIN, witness, audit}) == 3,
        "Unexpected demo signing keys.",
    )
    return (
        {"public_key": witness, "approval_key": DEMO_PIN},
        {"public_key": audit, "approval_key": DEMO_PIN},
    )


def check_proof(raw: bytes, keys: dict[str, str]) -> None:
    proof = json.loads(raw, object_pairs_hook=_unique)
    require(verify(proof, **keys), "The downloaded publisher proof failed verification.")
    payload = proof["payload"]
    require(
        payload["revision"] == 4
        and payload["status"] == "paused"
        and payload["changes"]
        == [{"field": "budget_cents", "approved": 500_000, "current": 729_913}]
        and [link["event"]["action"] for link in proof["events"]]
        == ["start", "restore", "activate", "edit"],
        "The proof does not describe the review just completed.",
    )
    proof["events"][0]["event"]["changes"][0]["current"] += 1
    require(not verify(proof, **keys), "The verifier accepted a changed event.")


def anonymous(context: BrowserContext, origin: str) -> None:
    require(
        not any(c["name"] == AUTH for c in context.cookies()),
        "A signed-out profile retained a reviewer cookie.",
    )
    response = context.request.get(origin + "/config", max_redirects=0)
    require(response.status in (401, 403), "Signed-out configuration access did not fail closed.")
    start = context.request.post(
        origin + "/api/start",
        data="{}",
        headers={"Origin": origin, "X-SantaShield": "preview", "Content-Type": "application/json"},
        max_redirects=0,
    )
    require(start.status in (401, 403), "Signed-out visitors could start a protected review.")


def sign_in(page: Page, origin: str) -> tuple[dict, dict]:
    with (
        page.expect_response(origin + "/config") as settings,
        page.expect_response(origin + "/api/start") as initial,
    ):
        page.locator("#try-campaign").click()
    for response in (settings.value, initial.value):
        require(
            response.ok and "no-store" in response.headers.get("cache-control", ""),
            "Reviewer data was unavailable or cacheable.",
        )
    page.locator("body[data-state=paused]").wait_for()
    expect(page.locator("#try-campaign")).to_be_hidden()
    expect(page.locator("#count")).to_have_text("1")
    expect(page.locator("#compare")).to_contain_text("$50,000")
    cookies = [c for c in page.context.cookies() if c["name"] == AUTH]
    require(
        len(cookies) == 1
        and cookies[0]["secure"]
        and cookies[0]["httpOnly"]
        and cookies[0]["sameSite"] == "Strict"
        and cookies[0]["path"] == "/",
        "Reviewer session cookie was absent or missing required attributes.",
    )
    return settings.value.json(), initial.value.json()


def sign_out(page: Page, origin: str) -> None:
    page.locator("#logout").click()
    page.wait_for_url(origin + "/login")
    page.locator("#try-campaign").wait_for()
    require(
        not page.evaluate(
            "() => Object.keys(localStorage).some(k => k.startsWith('santashield:review:'))"
        ),
        "A signed-out profile retained campaign data.",
    )
    anonymous(page.context, origin)


def isolation(page: Page, origin: str, initial: dict) -> None:
    """An authorized sample can be read by its creator only, including after re-login."""

    def post(route: str, body: dict) -> int:
        return page.context.request.post(
            origin + "/api/" + route,
            data=body,
            headers={"Origin": origin, "X-SantaShield": "preview"},
            max_redirects=0,
        ).status

    original = {k: initial[k] for k in ("session_id", "checkpoint")}
    require(post("read", original) == 200, "Could not read the owning session's checkpoint.")
    token = original["checkpoint"]
    altered = ("A" if token[0] != "A" else "B") + token[1:]
    require(
        post("read", original | {"checkpoint": altered}) == 404,
        "A modified demo checkpoint was accepted.",
    )
    require(
        post("act", original | {"action": "activate", "revision": 1}) == 409,
        "The mismatched demo campaign was allowed to activate.",
    )
    sign_out(page, origin)
    _, fresh = sign_in(page, origin)
    require(fresh["session_id"] != initial["session_id"], "Session IDs were reused.")
    require(
        post("read", original) == 404, "A second session could open the first session's sample."
    )


def campaign(page: Page, origin: str, keys: dict, errors: list[str]) -> None:
    page.locator("#primary").click()
    page.locator("body[data-state=ready]").wait_for()
    layout(page, "Ready", errors)
    page.locator("#primary").click()
    page.locator("body[data-state=active]").wait_for()
    expect(page.locator("#count")).to_have_text("3")
    href = page.locator("#other").evaluate("link => link.href")
    require(
        re.fullmatch(re.escape(origin) + r"/#judge=[a-f0-9]{32}", href) is not None,
        "Unexpected publisher link.",
    )
    publisher = page.context.new_page()
    publisher.goto(href)
    publisher.locator("#budget-input").fill("7299.13")
    expect(publisher.locator("#try-campaign")).to_be_hidden()
    expect(publisher.locator("#ask")).to_be_hidden()
    layout(publisher, "Publisher", errors)
    publisher.locator("#apply").click()
    # A real storage notification or sync must update the first tab with no refresh.
    page.locator("body[data-state=paused]").wait_for()
    expect(page.locator("#count")).to_have_text("4")
    expect(page.locator("#compare")).to_contain_text("$7,299.13")
    publisher.close()
    page.locator("#proof").click()
    page.locator("#integrity[data-valid=yes]").wait_for()
    layout(page, "Proof", errors)
    page.locator("#mutate").click()
    page.locator("#integrity[data-valid=no]").wait_for()
    page.locator("#mutate").click()
    page.locator("#integrity[data-valid=yes]").wait_for()
    with page.expect_download() as saved:
        page.locator("#download-proof").click()
    check_proof(saved.value.path().read_bytes(), keys)
    page.locator("#sheet .x").click()


def run(size: tuple[int, int], origin: str) -> str:
    width, height = size
    label = f"{width}x{height}"
    errors: list[str] = []
    phase = "open"
    operator = ""
    folder = OUT / label

    def guard(route: Route) -> None:
        req = route.request
        allowed = permitted(origin, req.method, req.url)
        if phase == "public files":
            allowed = (
                allowed
                and req.method == "GET"
                and (req.url == origin + "/example.zip" or req.url == origin + "/static/icons.svg")
            )
        elif phase == "files":
            allowed = allowed and (req.method == "GET" or req.url == origin + "/api/sync")
        if allowed:
            route.continue_()
        else:
            errors.append(f"Unexpected request during {phase}")
            route.abort()

    def screenshot(name: str) -> None:
        layout(page, name, errors)
        page.screenshot(path=folder / f"{name}.png", animations="disabled", full_page=True)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    is_mobile=width < 500,
                    has_touch=width < 500,
                    service_workers="block",
                    accept_downloads=True,
                    reduced_motion="reduce",
                )
                context.set_default_timeout(18_000)
                context.route("**/*", guard)
                context.route_web_socket(
                    "**/*", lambda ws: (errors.append("WebSocket"), ws.close())
                )
                context.on(
                    "page", lambda p: p.on("pageerror", lambda _: errors.append("Page error"))
                )
                page = context.new_page()
                page.goto(origin)
                page.wait_for_url(origin + "/login")
                page.locator("#try-campaign").wait_for()
                screenshot("login")
                anonymous(context, origin)
                if width == 1440:
                    phase = "public files"
                    check_files(page, DEMO_PIN, errors, trigger="#check-export")
                    anonymous(context, origin)
                if width == 1440 and page.locator("#operator-toggle").is_visible():
                    phase = "invalid operator sample"
                    page.locator("#operator-toggle").click()
                    page.locator("#operator-code").fill(
                        "invalid-synthetic-sample-only-never-a-credential"
                    )
                    with page.expect_response(origin + "/auth/session") as rejected:
                        page.locator("#operator-sign-in").click()
                    require(rejected.value.status == 401, "Unexpected operator sign-in response.")
                    page.locator("#login-error").wait_for()
                    anonymous(context, origin)
                    page.keyboard.press("Escape")
                    expect(page.locator("#operator-code")).to_be_hidden()
                    operator = ", invalid operator rejection"
                phase = "reviewer sign-in"
                config, initial = sign_in(page, origin)
                witness, audit = review_keys(config)
                screenshot("review")
                restricted = context.request.get(origin + "/operator", max_redirects=0)
                require(
                    restricted.status in (303, 307, 308)
                    and urlsplit(restricted.headers.get("location", "")).path in ("/login", "/"),
                    "Reviewer was not redirected away from the operator workspace.",
                )
                phase = "publisher and proof"
                campaign(page, origin, witness, errors)
                phase = "files"
                check_files(page, DEMO_PIN, errors)
                phase = "budget"
                check_race(page, audit, errors, origin=origin)
                phase = "session isolation"
                isolation(page, origin, initial)
                phase = "logout"
                sign_out(page, origin)
            finally:
                browser.close()
    except CheckFailure as exc:
        errors.append(str(exc))
    except (
        Error,
        AssertionError,
        RuntimeError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        BadZipFile,
    ) as exc:
        # Browser error messages can include session URLs, checkpoints and cookies.
        errors.append(f"{phase} ({type(exc).__name__})")
    if errors:
        return f"FAIL {label} · " + " · ".join(errors)
    return (
        f"PASS {label} · login{operator}, two-tab change, proof, files, "
        "signed budget replay, session isolation and logout"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=target)
    origin = parser.parse_args().url
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        reports = list(pool.map(partial(run, origin=origin), SIZES))
    print("\n".join(reports))
    return int(any(report.startswith("FAIL") for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
