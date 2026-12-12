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

from playwright.sync_api import (
    BrowserContext,
    Error,
    Page,
    Response,
    Route,
    expect,
    sync_playwright,
)

from preview.engine import DEMO_PIN
from preview.proof import verify
from santashield.verify import _unique
from scripts.check_preview import NEXT_ASSET, READS, layout
from scripts.check_tools import check_files, check_race

OUT = Path(__file__).resolve().parents[1] / "artifacts" / "hosted"
SIZES = ((360, 740), (768, 1024), (1440, 900))
AUTH = "__Host-santa-review"
PAGES = {"/", "/login", "/review", "/scenario", "/verify", "/grok"}
GET = READS | PAGES | {"/example.zip"}
RSC = re.compile(r"_rsc(?:=[a-zA-Z0-9_-]{1,64})?")
POST = {
    "/mcp",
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
    if method == "POST":
        return path in POST
    if method != "GET":
        return False
    # Next adds a cache key for a React Server Components navigation. Accept that
    # exact page request without opening arbitrary query strings on APIs or files.
    route, _, query = path.partition("?")
    return (
        path in GET
        or NEXT_ASSET.fullmatch(path) is not None
        or route in PAGES
        and RSC.fullmatch(query) is not None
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


def personal_order(page: Page, errors: list[str]) -> None:
    agent = page.locator("#personal-agent")
    rows = agent.locator("tbody tr")
    expect(rows.filter(has_text="Total").locator("td")).to_have_text(["$500", "$500"])
    result = agent.locator("#personal-result")
    for field, approved, changed in (
        ("Payee account", "NP-1225", "NP-1226"),
        ("Frequency", "Once", "Monthly"),
        ("Total", "$500", "$5,000"),
    ):
        cells = rows.filter(has_text=field).locator("td")
        expect(cells).to_have_text([approved, changed])
        agent.locator("#personal-verify").click()
        expect(result).to_contain_text("Blocked")
        expect(agent.locator('td[data-diff="true"]')).to_have_text([changed])
        layout(page, "Changed " + field, errors)
        agent.locator("#personal-restore").click()
        expect(result).to_contain_text("Matches")
        expect(cells).to_have_text([approved, approved])
        expect(agent.locator('td[data-diff="true"]')).to_have_count(0)
        layout(page, "Restored " + field, errors)
        agent.locator("#personal-reset").click()
        expect(result).to_be_hidden()


def check_mcp(exchanges: list[tuple[dict, int, dict | None]], case: str) -> None:
    """Match each HTTP response to its own request, regardless of completion order."""
    pending = {"initialize": 1, "notifications/initialized": None, "tools/list": 2, "tools/call": 3}
    for request, status, reply in exchanges:
        require(isinstance(request, dict), "Malformed MCP request.")
        method = request.get("method")
        require(
            request.get("jsonrpc") == "2.0" and isinstance(method, str) and method in pending,
            "Unexpected or repeated MCP request.",
        )
        expected = pending.pop(method)
        if expected is None:
            require(
                "id" not in request and status == 202 and reply is None,
                "The initialized notification was not acknowledged correctly.",
            )
            continue
        require(
            status == 200
            and isinstance(reply, dict)
            and reply.get("jsonrpc") == "2.0"
            and type(request.get("id")) is int
            and type(reply.get("id")) is int
            and request["id"] == reply["id"] == expected
            and "error" not in reply
            and isinstance(reply.get("result"), dict),
            f"MCP {method} did not return a successful, matching response.",
        )
        result = reply["result"]
        if method == "initialize":
            require("tools" in result["capabilities"], "MCP did not advertise tool support.")
        elif method == "tools/list":
            require(
                any(tool["name"] == "check_gift_order" for tool in result["tools"]),
                "The MCP gift order tool was not listed.",
            )
        else:
            params, output = request["params"], result["structuredContent"]
            require(
                params["name"] == "check_gift_order"
                and params["arguments"] == {"scenario": case}
                and not result.get("isError")
                and output["scenario"] == case
                and output["decision"] == ("BLOCKED" if case == "payee" else "MATCH")
                and output["synthetic"] is True
                and output["executed"] is False,
                "MCP did not return the expected synthetic order check.",
            )
    require(not pending, "Incomplete MCP exchange.")


def grok_bot(page: Page, origin: str, errors: list[str]) -> None:
    """Exercise the hosted MCP transport without following the native app link."""
    entry = page.locator("#open-grok")
    expect(entry).to_have_attribute("href", "/grok")
    entry.click()
    page.wait_for_url(origin + "/grok", timeout=45_000)
    expect(page.locator("#grok-open")).to_have_attribute(
        "href", re.compile(r"^grokbot://app/v1/prompt\?text=[^&#\s]+$")
    )
    result = page.locator("#grok-result")
    responses: list[Response] = []

    def record(response: Response) -> None:
        if response.url == origin + "/mcp":
            responses.append(response)

    page.on("response", record)
    try:
        for selector, case, verdict in (
            ("#grok-run", "payee", "Blocked"),
            ("#grok-restore", "original", "Match"),
        ):
            responses.clear()
            page.locator(selector).click()
            expect(result).to_contain_text(verdict, use_inner_text=True, timeout=45_000)
            if case == "payee":
                for account in ("NP-1225", "NP-1226"):
                    expect(result).to_contain_text(account, use_inner_text=True)
            exchanges = []
            for response in responses:
                require(
                    response.request.method == "POST"
                    and "no-store" in response.headers.get("cache-control", ""),
                    "MCP traffic used an unexpected method or cache policy.",
                )
                request = json.loads(response.request.post_data or "", object_pairs_hook=_unique)
                reply = (
                    None
                    if response.status == 202
                    else json.loads(response.body(), object_pairs_hook=_unique)
                )
                exchanges.append((request, response.status, reply))
            check_mcp(exchanges, case)
            layout(page, "Grok Bot " + case, errors)
    finally:
        page.remove_listener("response", record)
    page.locator("#grok-home").click()
    page.wait_for_url(origin + "/login", timeout=45_000)


def scenario(page: Page, origin: str, errors: list[str]) -> None:
    page.locator("#try-scenario").click()
    page.wait_for_url(origin + "/scenario")
    steps = page.locator('nav[aria-label="Walkthrough steps"] button')
    rows = page.locator("[data-stage]")
    expect(steps).to_have_count(6)
    expect(rows).to_have_count(3)
    for index, city in enumerate(("Lisbon", "Kyoto", "Sedona")):
        expect(rows.nth(index)).to_contain_text(city)
    # The duplicate Lisbon request must preserve the $1,000 balance and event count.
    snapshots = (
        ("5,000", 1, ["ready", "ready", "ready"]),
        ("1,000", 3, ["reserved", "reserved", "over"]),
        ("1,000", 4, ["uncertain", "reserved", "over"]),
        ("1,000", 4, ["uncertain", "reserved", "over"]),
        ("3,000", 5, ["failed", "reserved", "ready"]),
        ("1,000", 6, ["failed", "reserved", "reserved"]),
    )
    for index, (remaining, events, states) in enumerate(snapshots):
        expect(steps.nth(index)).to_have_attribute("aria-current", "step")
        expect(page.locator("#release-remaining")).to_contain_text(remaining)
        expect(page.get_by_text(re.compile(rf"^{events} events? recorded\b"))).to_be_visible()
        require(
            rows.evaluate_all("rows => rows.map(row => row.dataset.stage)") == states,
            f"Unexpected campaign states at scenario step {index + 1}.",
        )
        layout(page, f"Shared limit step {index + 1}", errors)
        page.locator("#next-step").click()
    expect(steps.first).to_have_attribute("aria-current", "step")
    expect(page.locator("#previous-step")).to_be_disabled()
    # The step rail is hidden on phones and tablets. Their back button still works.
    if steps.last.is_visible():
        steps.last.click()
        previous = 4
    else:
        page.locator("#next-step").click()
        previous = 0
    page.locator("#previous-step").click()
    expect(steps.nth(previous)).to_have_attribute("aria-current", "step")
    expect(page.locator("#release-remaining")).to_contain_text(snapshots[previous][0])
    page.locator('a[href="/verify"]').click()
    page.wait_for_url(origin + "/verify")
    expect(page.locator("#audit-file")).to_be_visible()
    layout(page, "Public verifier", errors)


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
    session = initial.value.json()
    page.wait_for_url(origin + "/review#review=" + session["session_id"])
    expect(page.locator("#review-home")).to_have_attribute("href", "/login")
    expect(page.locator("#review-scenario")).to_have_attribute("href", "/scenario")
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
    return settings.value.json(), session


def signed_in_landing(page: Page, origin: str, errors: list[str]) -> None:
    """Both landing URLs remain usable. Opening the demo resumes this tab's checkpoint."""
    review = page.url
    page.locator("#review-home").click()
    for route in ("/login", "/"):
        if route == "/":
            page.goto(origin)
        page.wait_for_url(origin + route)
        expect(page.locator("#try-campaign")).to_be_visible()
        expect(page.locator("#personal-agent")).to_be_visible()
        expect(page.locator("#try-scenario")).to_have_attribute("href", "/scenario")
        expect(page.locator("#compare")).to_be_hidden()
        layout(page, "Signed-in landing", errors)
    page.goto(origin + "/#review=bad")
    page.locator("#personal-verify").click()
    expect(page.locator("#personal-result")).to_contain_text("Blocked")
    require(page.url == origin + "/#review=bad", "A malformed legacy link opened a review.")
    with page.expect_response(origin + "/api/read") as restored:
        page.locator("#try-campaign").click()
    page.wait_for_url(review)
    require(restored.value.ok, "Could not resume the active review from the landing page.")
    expect(page.locator("#count")).to_have_text("1")


def sign_out(page: Page, origin: str) -> None:
    page.locator("#logout").click()
    page.wait_for_url(origin + "/login")
    page.locator("#try-campaign").wait_for()
    require(
        not page.evaluate(
            """() => sessionStorage.getItem('santashield:active-review') !== null ||
               Object.keys(localStorage).some(k => k.startsWith('santashield:review:'))"""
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
    with page.expect_response(origin + "/api/start") as restart:
        page.locator("#restart").click()
    require(restart.value.ok, "Could not start another review.")
    new_id = restart.value.json()["session_id"]
    require(new_id not in (initial["session_id"], fresh["session_id"]), "Restart reused a review.")
    page.wait_for_url(origin + "/review#review=" + new_id)
    expect(page.locator("#count")).to_have_text("1")


def campaign(page: Page, origin: str, keys: dict, errors: list[str]) -> None:
    page.locator("#primary").click()
    page.locator("body[data-state=ready]").wait_for()
    layout(page, "Ready", errors)
    page.locator("#primary").click()
    page.locator("body[data-state=active]").wait_for()
    expect(page.locator("#count")).to_have_text("3")
    href = page.locator("#other").evaluate("link => link.href")
    require(
        re.fullmatch(re.escape(origin) + r"/review#judge=[a-f0-9]{32}", href) is not None,
        "Unexpected publisher link.",
    )
    publisher = page.context.new_page()
    publisher.goto(href)
    publisher.locator("#budget-input").wait_for()
    # Previously shared links should still reopen the same publisher after the move.
    publisher.goto(origin + "/#" + urlsplit(href).fragment)
    publisher.wait_for_url(href)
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
        if req.url == origin + "/mcp":
            allowed = allowed and phase == "Grok Bot"
        elif phase == "personal order":
            allowed = False
        elif phase in ("open", "scenario", "Grok Bot"):
            allowed = allowed and req.method == "GET" and req.url != origin + "/config"
        elif phase == "signed-in landing":
            allowed = allowed and (
                req.method == "GET" or req.url in (origin + "/api/read", origin + "/api/sync")
            )
        elif phase == "public files":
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
                page.goto(origin, wait_until="networkidle")
                page.wait_for_url(origin + "/login")
                page.locator("#try-campaign").wait_for()
                screenshot("login")
                anonymous(context, origin)
                restricted = context.request.get(origin + "/review", max_redirects=0)
                require(
                    restricted.status in (303, 307, 308)
                    and urlsplit(restricted.headers.get("location", "")).path == "/login",
                    "Signed-out visitors could enter the review desk.",
                )
                phase = "personal order"
                personal_order(page, errors)
                phase = "Grok Bot"
                grok_bot(page, origin, errors)
                phase = "scenario"
                scenario(page, origin, errors)
                anonymous(context, origin)
                page.goto(origin + "/login", wait_until="networkidle")
                page.locator("#try-campaign").wait_for()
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
                phase = "signed-in landing"
                signed_in_landing(page, origin, errors)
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
        f"PASS {label} · personal order, Grok Bot MCP, six-step limit, login{operator}, two-tab change, proof, files, "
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
