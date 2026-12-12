"""Test a throwaway hosted workspace on loopback using a buyer and a separate guest.

Start the staged build with SANTA_HOSTED=1, an ephemeral SANTA_SESSION_SECRET,
and a temporary SANTA_REGISTER_DIR. Use only synthetic budgets. This check creates
records, so it refuses public origins and never prints access codes or invite links.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Error,
    Page,
    Response,
    Route,
    expect,
    sync_playwright,
)

from santashield.verify import _unique
from scripts.check_hosted import CheckFailure, require
from scripts.check_preview import NEXT_ASSET, READS, layout

SIZES = ((390, 844), (1440, 900))
COOKIE = "__Host-santa-workspace"
API = "/workspace/api"
ACCOUNT = "1234567890"
CAMPAIGN = "12345678901234567"
NAME = "Holiday collection"
CLIENT = "Evergreen QA"
APPROVER = "Synthetic reviewer"
NOTE = "Approved for the fictional holiday campaign."
HEADERS = "Account ID,Campaign ID,Campaign Name,Currency,Budget Type,Budget\r\n"


def target(url: str) -> str:
    match = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):([1-9][0-9]{0,4})/?", url)
    if match and int(match[1]) <= 65535:
        return url.removesuffix("/")
    raise argparse.ArgumentTypeError("Supply the HTTP loopback origin of a temporary stage.")


def csv_export(cents: int) -> bytes:
    amount = f"{cents // 100}.{cents % 100:02d}"
    return (HEADERS + f"{ACCOUNT},{CAMPAIGN},{NAME},USD,Lifetime,{amount}\r\n").encode()


def action(page: Page, origin: str, name: str, perform: Callable[[], object]) -> dict:
    def matches(response: Response) -> bool:
        request = response.request
        return (
            response.url == origin + API
            and request.method == "POST"
            and request.post_data_json.get("action") == name
        )

    with page.expect_response(matches) as result:
        perform()
    response = result.value
    require(response.ok, f"Workspace action {name} returned HTTP {response.status}.")
    require(
        "no-store" in response.headers.get("cache-control", ""), "Workspace data was cacheable."
    )
    body = json.loads(response.body(), object_pairs_hook=_unique)
    require(isinstance(body, dict) and "error" not in body, f"Could not complete {name}.")
    require("code" not in body or name == "create", "A previous access code was returned.")
    require(
        "guest" not in body or name in ("add", "reissue"), "A previous guest link was returned."
    )
    return body


def api_status(page: Page, origin: str, body: dict) -> int:
    return page.context.request.post(
        origin + API,
        data=body,
        headers={"Origin": origin, "X-SantaShield": "workspace"},
        max_redirects=0,
    ).status


def assert_guest(page: Page, origin: str) -> None:
    """The isolated guest and a signed-out buyer must both be denied owner access."""
    require(
        not any(c["name"] == COOKIE for c in page.context.cookies()), "Unexpected owner cookie."
    )
    require(
        api_status(page, origin, {"action": "load"}) == 401,
        "Workspace returned an unexpected response to a signed-out visitor.",
    )


def assert_owner(context: BrowserContext) -> None:
    cookies = [c for c in context.cookies() if c["name"] == COOKIE]
    require(
        len(cookies) == 1
        and cookies[0]["secure"]
        and cookies[0]["httpOnly"]
        and cookies[0]["sameSite"] == "Strict"
        and cookies[0]["path"] == "/",
        "Missing or unprotected workspace session.",
    )


def profile(browser: Browser, origin: str, size: tuple[int, int], errors: list[str]) -> Page:
    width, height = size

    def guard(route: Route) -> None:
        req = route.request
        path = req.url.removeprefix(origin)
        if req.url.startswith(origin + "/") and (
            req.method == "GET"
            and (
                path in READS
                or path in {"/login", "/workspace", "/approve"}
                or NEXT_ASSET.fullmatch(path)
            )
            or req.method == "POST"
            and path == API
        ):
            route.continue_()
        else:
            errors.append("Blocked unexpected network request.")
            route.abort()

    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=width < 500,
        has_touch=width < 500,
        service_workers="block",
        reduced_motion="reduce",
    )
    context.set_default_timeout(12_000)
    context.route("**/*", guard)
    context.route_web_socket("**/*", lambda ws: (errors.append("WebSocket"), ws.close()))
    context.on("page", lambda page: page.on("pageerror", lambda _: errors.append("Page error")))
    return context.new_page()


def create(page: Page, origin: str, owner: str, errors: list[str]) -> str:
    # A desktop build redirects this route to the public service. Refuse it before navigation.
    probe = page.context.request.get(origin + "/workspace", max_redirects=0)
    require(probe.status == 200, "Expected a local hosted build with workspace support.")
    page.goto(origin + "/workspace")
    require(page.url == origin + "/workspace", "Workspace navigation left the local stage.")
    assert_guest(page, origin)
    page.locator("#workspace-name").fill(owner)
    layout(page, "New workspace", errors)
    reply = action(page, origin, "create", page.locator("#create-workspace").click)
    code = page.locator("#access-code").input_value()
    require(
        re.fullmatch("[a-f0-9]{64}", code) is not None
        and reply["code"] == code
        and reply["workspace"]["name"] == owner,
        "New workspace did not show its recovery code.",
    )
    assert_owner(page.context)
    layout(page, "Access code", errors)
    page.locator("#saved-code").click()
    return code


def request_approval(page: Page, origin: str, errors: list[str]) -> tuple[str, dict]:
    page.locator("#new-request").click()
    through = (datetime.now(UTC).date() + timedelta(days=7)).isoformat()
    for field, value in {
        "client": CLIENT,
        "name": NAME,
        "accountId": ACCOUNT,
        "campaignId": CAMPAIGN,
        "amount": "5000.00",
        "validThrough": through,
    }.items():
        page.locator(f'input[name="{field}"]').fill(value)
    for field, value in (("currency", "USD"), ("basis", "lifetime")):
        page.locator(f'select[name="{field}"]').select_option(value)
    layout(page, "Approval request", errors)
    reply = action(page, origin, "add", page.locator("#request-link").click)
    link = page.locator("#approval-link").input_value()
    guest = reply["guest"]
    require(
        link == origin + "/approve#" + ".".join(guest[k] for k in ("workspaceId", "id", "token"))
        and re.fullmatch(r"[a-f0-9]{64}\.[a-f0-9]{32}\.[a-zA-Z0-9_-]{43}", urlsplit(link).fragment)
        is not None,
        "Unexpected guest address.",
    )
    layout(page, "Share link", errors)
    page.locator("#close-link").click()
    return link, guest


def decide(
    buyer: Page, guest: Page, origin: str, link: str, invite: dict, errors: list[str]
) -> None:
    decision = {"result": "approved", "by": APPROVER, "note": NOTE}
    submitted = {"action": "decide", **invite, "decision": decision}
    require(api_status(buyer, origin, submitted) == 403, "A buyer approved their own request.")
    preview = action(guest, origin, "preview", lambda: guest.goto(link))
    require(guest.url == origin + "/approve", "Guest page retained its one-time link.")
    campaign = preview["approval"]["campaign"]
    require(
        campaign["status"] == "pending"
        and campaign["client"] == CLIENT
        and campaign["accountId"] == ACCOUNT
        and campaign["campaignId"] == CAMPAIGN
        and campaign["name"] == NAME
        and campaign["basis"] == "lifetime"
        and campaign["currency"] == "USD"
        and campaign["cents"] == 500_000,
        "Guest received a different approval.",
    )
    guest.locator("#reviewer-name").fill(APPROVER)
    guest.locator("#reviewer-note").fill(NOTE)
    layout(guest, "Guest review", errors)
    action(guest, origin, "decide", guest.locator("#approve-budget").click)
    guest.locator("#decision-recorded").wait_for()
    layout(guest, "Decision", errors)
    assert_guest(guest, origin)
    require(
        api_status(guest, origin, submitted) in (404, 409),
        "A spent link recorded a second decision.",
    )
    buyer.bring_to_front()
    buyer.locator("#refresh-workspace").click()
    buyer.locator('[data-status="approved"]').first.wait_for()


def export(page: Page, owner: str, checks: dict[str, dict]) -> str:
    with page.expect_download() as saved:
        page.locator("#export-json").click()
    report = json.loads(saved.value.path().read_bytes(), object_pairs_hook=_unique)
    digest = report["source"]["digest"]
    require(
        report["version"] == 1
        and report["workspaceName"] == owner
        and report["source"]["algorithm"] == "SHA-256"
        and digest in checks
        and report["check"] == checks[digest],
        "JSON export did not match the recorded comparison.",
    )
    return digest


def compare(page: Page, origin: str, owner: str, cents: int, errors: list[str]) -> dict:
    raw = csv_export(cents)
    digest = hashlib.sha256(raw).hexdigest()
    page.locator("#compare-budgets").click()
    page.locator("#budget-file").set_input_files(
        {"name": "sample-budget.csv", "mimeType": "text/csv", "buffer": raw}
    )
    layout(page, "CSV import", errors)
    reply = action(page, origin, "compare", page.locator("#run-comparison").click)
    (check,) = [c for c in reply["workspace"]["checks"] if c["digest"] == digest]
    (row,) = check["rows"]
    actual, plan = row["actual"], row["plan"]
    changed = cents != 500_000
    require(
        actual["cents"] == cents
        and plan["cents"] == 500_000
        and plan["status"] == "approved"
        and plan["decision"]["by"] == APPROVER
        and plan["decision"]["note"] == NOTE
        and plan["campaignId"] == actual["campaignId"] == CAMPAIGN
        and plan["accountId"] == actual["accountId"] == ACCOUNT
        and row["reasons"] == (["Above budget"] if changed else []),
        "Comparison did not preserve the approved plan, discrepancy or exact campaign IDs.",
    )
    expect(page.locator("#check-result")).to_contain_text(
        "Needs review" if changed else "All matched"
    )
    layout(page, "Comparison", errors)
    export(page, owner, {digest: check})
    with page.expect_download() as saved:
        page.locator("#export-csv").click()
    text = saved.value.path().read_bytes().decode("utf-8-sig")
    (record,) = csv.DictReader(io.StringIO(text))
    require(
        record["Export campaign ID"] == "'" + CAMPAIGN
        and record["Plan account ID"] == "'" + ACCOUNT
        and record["Export campaign"] == NAME
        and record["Result"] == ("Needs review" if changed else "Matched")
        and record["Net change (export minus plan)"] == ("0.01" if changed else "0.00")
        and record["Source CSV SHA-256"] == digest,
        "CSV export lost the source fingerprint or changed a campaign field.",
    )
    page.locator("#close-report").click()
    return check


def logout(page: Page, origin: str) -> None:
    action(page, origin, "logout", page.locator("#workspace-logout").click)
    page.locator("#returning-user").wait_for()
    assert_guest(page, origin)
    expect(page.locator("#check-result")).to_be_hidden()


def history(
    page: Page, origin: str, owner: str, code: str, checks: dict, errors: list[str]
) -> None:
    logout(page, origin)
    page.locator("#returning-user").click()
    page.locator("#workspace-code").fill(code)
    reply = action(page, origin, "login", page.locator("#open-workspace").click)
    assert_owner(page.context)
    require(
        reply["workspace"]["name"] == owner
        and {c["digest"]: c for c in reply["workspace"]["checks"]} == checks,
        "Signing back in did not restore the buyer's comparison history.",
    )
    page.locator("#history-tab").click()
    reports = page.locator(".check-link")
    expect(reports).to_have_count(len(checks))
    layout(page, "History", errors)
    reports.first.click()
    page.locator("#check-result").wait_for()
    export(page, owner, checks)
    page.locator("#close-report").click()


def erase(page: Page, origin: str, code: str) -> None:
    """Only erase the synthetic workspace created by this isolated browser."""
    page.locator("#manage-workspace").click()
    page.locator("#erase-code").fill(code)
    action(page, origin, "erase", page.locator("#erase-workspace").click)
    page.locator("#returning-user").wait_for()
    assert_guest(page, origin)
    require(
        api_status(page, origin, {"action": "login", "code": code}) == 401,
        "The erased workspace's access code still worked.",
    )


def run(size: tuple[int, int], origin: str) -> str:
    label = f"{size[0]}x{size[1]}"
    owner = f"QA Media {label}"
    errors: list[str] = []
    phase = "browser"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                buyer = profile(browser, origin, size, errors)
                guest = profile(browser, origin, size, errors)
                phase = "create"
                code = create(buyer, origin, owner, errors)
                phase = "request"
                link, invite = request_approval(buyer, origin, errors)
                phase = "decision"
                decide(buyer, guest, origin, link, invite, errors)
                phase = "budget CSV"
                checks = {}
                for amount in (500_000, 500_001):
                    check = compare(buyer, origin, owner, amount, errors)
                    checks[check["digest"]] = check
                phase = "history and sign-out"
                history(buyer, origin, owner, code, checks, errors)
                phase = "erase QA workspace"
                erase(buyer, origin, code)
            finally:
                browser.close()
    except CheckFailure as exc:
        errors.append(str(exc))
    except (
        Error,
        AssertionError,
        RuntimeError,
        ValueError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
    ) as exc:
        # Never echo browser diagnostics, which may contain invite fragments or access codes.
        trace = exc.__traceback__
        while trace and trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        line = trace.tb_lineno if trace else 0
        errors.append(f"{phase} ({type(exc).__name__} at line {line})")
    if errors:
        return f"FAIL {label} · " + " · ".join(errors)
    return f"PASS {label} · guest approval, exact and one-cent edits, exports, history, sign-out and erasure"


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
