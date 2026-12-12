"""Exercise a synthetic release ledger on an isolated HTTP loopback stage.

Use SANTA_HOSTED=1, a throwaway SANTA_SESSION_SECRET and a fresh SANTA_REGISTER_DIR
on the server. No real accounts, ad platform credentials or live approvals are used.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from playwright.sync_api import Browser, Error, Page, Route, expect, sync_playwright

from santashield.verify import _unique, canonical
from scripts.check_hosted import CheckFailure, require
from scripts.check_preview import NEXT_ASSET, layout
from scripts.check_workspace import (
    APPROVER,
    CLIENT,
    HEADERS,
    SIZES,
    action,
    assert_guest,
    create,
    erase,
    history,
    profile,
    target,
)

LIMIT = 500_000
AMOUNT = 200_000
TOTALS = ("reservedCents", "uncertainCents", "confirmedCents", "remainingCents")
PLANS = (
    ("0123456789", "98765432101234561", "Holiday collection"),
    ("1234567890", "98765432101234562", "Winter outerwear"),
    ("2345678901", "98765432101234563", "Gift subscriptions"),
)


def approve(buyer: Page, guest: Page, origin: str, plan: tuple[str, str, str]) -> str:
    """Use the real approval UI, in separate browser profiles, for every account."""
    account, campaign, name = plan
    buyer.locator("#new-request").click()
    fields = {
        "client": CLIENT,
        "name": name,
        "accountId": account,
        "campaignId": campaign,
        "amount": "2000.00",
        "validThrough": (datetime.now(UTC).date() + timedelta(days=7)).isoformat(),
    }
    for key, value in fields.items():
        buyer.locator(f'input[name="{key}"]').fill(value)
    buyer.locator('select[name="currency"]').select_option("USD")
    buyer.locator('select[name="basis"]').select_option("lifetime")
    invitation = action(buyer, origin, "add", buyer.locator("#request-link").click)["guest"]
    link = buyer.locator("#approval-link").input_value()
    require(
        link
        == origin + "/approve#" + ".".join(invitation[k] for k in ("workspaceId", "id", "token")),
        "Unexpected review link.",
    )
    buyer.locator("#close-link").click()
    # Replacing just the fragment would keep the previous review component mounted.
    guest.goto("about:blank")
    preview = action(guest, origin, "preview", lambda: guest.goto(link))["approval"]["campaign"]
    require(
        preview["client"] == CLIENT
        and (preview["accountId"], preview["campaignId"], preview["name"]) == plan
        and preview["basis"] == "lifetime"
        and preview["currency"] == "USD"
        and preview["cents"] == AMOUNT
        and preview["id"] == invitation["id"],
        "Guest and buyer saw different campaign details.",
    )
    guest.locator("#reviewer-name").fill(APPROVER)
    action(guest, origin, "decide", guest.locator("#approve-budget").click)
    guest.locator("#decision-recorded").wait_for()
    buyer.bring_to_front()
    return preview["id"]


def source_csv() -> bytes:
    csv = HEADERS + "".join(
        f"{account},{campaign},{name},USD,Lifetime,2000.00\r\n" for account, campaign, name in PLANS
    )
    return csv.encode()


def compare(buyer: Page, origin: str, ids: list[str]) -> tuple[str, dict]:
    buyer.locator("#refresh-workspace").click()
    expect(buyer.locator('[data-status="approved"]')).to_have_count(len(PLANS))
    csv = source_csv()
    buyer.locator("#compare-budgets").click()
    buyer.locator("#budget-file").set_input_files(
        {"name": "accounts.csv", "mimeType": "text/csv", "buffer": csv}
    )
    response = action(buyer, origin, "compare", buyer.locator("#run-comparison").click)
    check = response["workspace"]["checks"][0]
    rows = check["rows"]
    require(
        check["digest"] == hashlib.sha256(csv).hexdigest()
        and len(rows) == len(ids)
        and {row["plan"]["id"] for row in rows} == set(ids)
        and all(row["reasons"] == [] and row["actual"]["cents"] == AMOUNT for row in rows),
        "Expected one matching comparison per approved account.",
    )
    expect(buyer.locator("#check-result")).to_contain_text("All matched")
    buyer.locator("#close-report").click()
    return response["workspaceId"], check


def post(page: Page, workspace: str, *commands: dict) -> list[tuple[int, dict]]:
    """Start all HTTP requests before awaiting any response. Cookies stay in Chromium."""
    results = page.evaluate(
        """({workspace, commands}) => Promise.all(commands.map(async command => {
            const reply = await fetch('/workspace/api', {
                method: 'POST', redirect: 'error', credentials: 'same-origin',
                headers: {'Content-Type': 'application/json', 'X-SantaShield': 'workspace',
                          'X-SantaShield-Workspace': workspace},
                body: JSON.stringify(command)
            });
            return [reply.status, reply.headers.get('cache-control'), await reply.text()];
        }))""",
        {"workspace": workspace, "commands": commands},
    )
    replies = []
    for status, cache, raw in results:
        require("no-store" in (cache or ""), "A release response was cacheable.")
        body = json.loads(raw, object_pairs_hook=_unique)
        require(isinstance(body, dict), "Malformed workspace response.")
        if status == 200:
            require(
                body.get("workspaceId") == workspace and set(body) == {"workspaceId", "workspace"},
                "Mutation response crossed the workspace boundary.",
            )
        else:
            require(set(body) == {"error"}, "A failed request exposed workspace data.")
        replies.append((status, body))
    return replies


def balances(view: dict, reserved: int, uncertain: int, confirmed: int) -> None:
    expected = [reserved, uncertain, confirmed, LIMIT - reserved - uncertain - confirmed]
    require(
        view["policy"] == {"client": CLIENT, "currency": "USD", "limitCents": LIMIT}
        and [view[field] for field in TOTALS] == expected
        and min(expected) >= 0,
        "Release amounts did not reconcile to the shared lifetime limit.",
    )


def status(view: dict, reservation: str) -> str:
    (entry,) = [item for item in view["reservations"] if item["id"] == reservation]
    return entry["status"]


def mutate(buyer: Page, origin: str, name: str, selector: str) -> dict:
    response = action(buyer, origin, name, buyer.locator(selector).click)
    return response["workspace"]["releases"]


def set_limit(buyer: Page, origin: str, ids: list[str], errors: list[str]) -> None:
    buyer.locator("#release-tab").click()
    buyer.locator("#limit-client").select_option(CLIENT)
    buyer.locator("#limit-currency").select_option("USD")
    buyer.locator("#limit-amount").fill("5000")
    layout(buyer, "Release policy", errors)
    view = mutate(buyer, origin, "setLimit", "#set-limit")
    balances(view, 0, 0, 0)
    require(set(view["eligible"]) == set(ids), "Eligible account set was incomplete.")


def race(
    buyer: Page, workspace: str, check_id: str, contenders: list[str], prior: dict
) -> tuple[dict, str, dict]:
    """Only one of the two remaining accounts fits, including the uncertain dispatch."""
    commands = [
        {
            "action": "reserve",
            "campaignId": campaign,
            "requestId": secrets.token_hex(16),
            "checkId": check_id,
        }
        for campaign in contenders
    ]
    # Both buyers double-submit before either has a response. Promise.all preserves
    # the order of the requests so each duplicate must agree with the original.
    results = post(buyer, workspace, *commands, *commands)
    require(results[:2] == results[2:], "Concurrent duplicates gave inconsistent results.")
    results = results[:2]
    codes = [code for code, _ in results]
    require(sorted(codes) == [200, 409], "Concurrent reservations did not yield one winner.")
    winner = codes.index(200)
    committed = commands[winner]
    blocked = commands[1 - winner]
    view = results[winner][1]["workspace"]["releases"]
    balances(view, AMOUNT, AMOUNT, 0)
    require(
        view["eventCount"] == prior["eventCount"] + 1
        and len(view["reservations"]) == 2
        and status(view, committed["requestId"]) == "reserved",
        "The winning request was not recorded exactly once.",
    )
    # A transient write conflict must still lose to the cap when retried on fresh state.
    require(post(buyer, workspace, blocked)[0][0] == 409, "An over-limit retry succeeded.")
    for code, reply in post(buyer, workspace, committed, committed, {"action": "load"}):
        require(
            code == 200 and reply["workspace"]["releases"] == view,
            "Read-back or simultaneous idempotent retries changed the ledger.",
        )
    return committed, blocked["campaignId"], view


def dispatch(buyer: Page, origin: str, reservation: str, errors: list[str]) -> dict:
    buyer.locator("#dispatch-" + reservation).click()
    layout(buyer, "Dispatch confirmation", errors)
    view = mutate(buyer, origin, "dispatch", "#confirm-dispatch")
    require(status(view, reservation) == "uncertain", "Dispatch skipped manual resolution.")
    return view


def settle(buyer: Page, origin: str, reservation: str, outcome: str, errors: list[str]) -> dict:
    buyer.locator("#resolve-" + reservation).click()
    buyer.locator("#platform-ref").fill("QA platform " + outcome)
    layout(buyer, "Manual settlement", errors)
    view = mutate(buyer, origin, "settle", "#settle-" + outcome)
    require(status(view, reservation) == outcome, "Settlement recorded the wrong outcome.")
    return view


def revoke_and_cancel(
    buyer: Page, origin: str, workspace: str, winner: dict, name: str, blocked: str
) -> None:
    buyer.goto(origin + "/workspace")
    buyer.locator('[data-status="approved"]').filter(has_text=name).click()
    buyer.get_by_role("button", name="Revoke", exact=True).click()
    reply = action(
        buyer,
        origin,
        "revoke",
        buyer.get_by_role("button", name="Revoke request", exact=True).click,
    )
    view = reply["workspace"]["releases"]
    held = winner["requestId"]
    balances(view, AMOUNT, 0, AMOUNT)
    denied = {"action": "dispatch", "reservationId": held, "requestId": secrets.token_hex(16)}
    require(
        status(view, held) == "reserved" and post(buyer, workspace, denied)[0][0] == 409,
        "Revoking an approval released capacity or still allowed dispatch.",
    )
    buyer.locator("#release-tab").click()
    expect(buyer.locator("#dispatch-" + held)).to_have_count(0)
    buyer.locator("#cancel-" + held).click()
    view = mutate(buyer, origin, "cancel", "#confirm-cancel")
    balances(view, 0, 0, AMOUNT)
    require(status(view, held) == "cancelled", "A cancelled hold stayed active.")

    # The other campaign now fits. Reusing the committed request ID must still fail.
    changed = {**winner, "campaignId": blocked}
    (replay, restored), (conflict, _) = post(buyer, workspace, winner, changed)
    require(
        replay == 200 and restored["workspace"]["releases"] == view and conflict == 409,
        "Key reuse changed a final reservation or accepted a different payload.",
    )


def download(
    buyer: Page,
    origin: str,
    key: str,
    workspace: str,
    view: dict,
    check: dict,
    previous: Path | None = None,
) -> Path:
    with buyer.expect_download() as saved:
        reply = action(buyer, origin, "audit", buyer.locator("#download-audit").click)
    proof = saved.value.path()
    audit = json.loads(proof.read_bytes(), object_pairs_hook=_unique)
    require(
        audit == reply["audit"] and audit["public_key"] == key,
        "Download differed from the release audit or the independently fetched key.",
    )
    payload = audit["payload"]
    expected_hash = hashlib.sha256(("SantaShield release workspace v1\0" + workspace).encode())
    require(
        payload["workspaceHash"] == expected_hash.hexdigest()
        and payload["tip"] == view["tip"]
        and len(payload["events"]) == view["eventCount"]
        and all(payload[field] == view[field] for field in TOTALS),
        "The audit did not match the workspace, recorded events or current balances.",
    )
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
        bytes.fromhex(audit["signature"]), canonical(payload)
    )
    reservations = [event for event in payload["events"] if event["action"] == "reserve"]
    expected = PLANS if previous else PLANS[:1]
    require(
        len(reservations) == len(expected)
        and all(
            event["checkId"] == check["id"] and event["evidence"]["digest"] == check["digest"]
            for event in reservations
        )
        and {
            (item["accountId"], item["platformCampaignId"], item["name"])
            for item in (event["evidence"] for event in reservations)
        }
        == set(expected),
        "Signed reservations did not preserve the original account IDs or CSV evidence.",
    )
    # Exercise the actual offline verifier, including continuity from the earlier download.
    command = [
        "uv",
        "run",
        "--offline",
        "--python",
        "3.14",
        "--frozen",
        "--no-sync",
        "--no-env-file",
        "python",
        "-m",
        "scripts.verify_release",
        str(proof),
        "--public-key",
        key,
        "--tip",
        view["tip"],
    ]
    if previous is not None:
        command.extend(["--previous", str(previous)])
    result = subprocess.run(command, capture_output=True, timeout=30, check=False)
    require(result.returncode == 0, "The offline release verification CLI rejected a download.")
    return proof


def verify_in_browser(
    browser: Browser,
    size: tuple[int, int],
    origin: str,
    issuer: str,
    latest: Path,
    prior: Path,
    errors: list[str],
) -> None:
    """Open an anonymous verifier, then cut all network access before choosing any file."""
    width, height = size
    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=width < 500,
        has_touch=width < 500,
        service_workers="block",
        reduced_motion="reduce",
    )
    assets = {
        "/verify",
        "/workspace/public-key",
        "/static/mark.svg",
        "/static/icons.svg",
        "/static/dm-sans.woff2",
    }
    loaded = False

    def guard(route: Route) -> None:
        request = route.request
        path = request.url.removeprefix(origin)
        if (
            not loaded
            and request.method == "GET"
            and request.url.startswith(origin + "/")
            and (path in assets or NEXT_ASSET.fullmatch(path))
        ):
            route.continue_()
        else:
            errors.append("The verifier attempted an unexpected network request.")
            route.abort()

    context.set_default_timeout(12_000)
    context.route("**/*", guard)
    context.route_web_socket("**/*", lambda ws: (errors.append("Verifier WebSocket"), ws.close()))
    try:
        page = context.new_page()
        page.on("pageerror", lambda _: errors.append("Verifier page error"))
        response = page.goto(origin + "/verify", wait_until="networkidle")
        require(
            response is not None
            and response.status == 200
            and page.url == origin + "/verify"
            and not context.cookies(),
            "Verification required a session or navigated away from the verifier.",
        )
        page.locator("#audit-sample").wait_for()
        page.evaluate("document.fonts.ready")
        loaded = True
        context.set_offline(True)
        result = page.locator("#audit-result")
        error = page.locator("#audit-error")
        expect(page.locator("#issuer-key")).to_have_value(issuer)
        for selector in ("#audit-file", "#prior-file"):
            require(
                page.locator(selector).evaluate("input => input.files.length === 0"),
                "The verifier opened with a file already selected.",
            )
        page.locator("#audit-sample").click()
        expect(result).to_contain_text("Fictional example")
        displayed_key = (
            result.locator("details").filter(has_text="Verification details").locator("code").first
        )
        expect(displayed_key).to_have_text(re.compile("[a-f0-9]{64}"))
        expect(displayed_key).not_to_have_text(issuer)
        layout(page, "Verifier sample", errors)
        page.locator("#alter-audit").click()
        expect(error).to_contain_text("Example rejected")
        expect(error).to_contain_text("signature is invalid")

        def check(current: bytes, previous: bytes) -> None:
            for selector, raw in (("#audit-file", current), ("#prior-file", previous)):
                page.locator(selector).set_input_files(
                    {"name": selector[1:] + ".json", "mimeType": "application/json", "buffer": raw}
                )
            page.locator("#verify-audit").click()

        current, previous = latest.read_bytes(), prior.read_bytes()
        check(current, previous)
        expect(result).to_contain_text("Earlier history matches")
        expect(result.locator("#release-remaining")).to_contain_text("3,000")
        expect(displayed_key).to_have_text(issuer)
        expect(result).not_to_contain_text("Fictional example")
        expect(error).to_be_hidden()
        raw = source_csv()
        for csv, notice in (
            (raw, "Exact file match for 3 reservations"),
            (raw.replace(b"2000.00", b"2000.01", 1), "does not match any signed CSV digest"),
        ):
            page.locator("#audit-source").set_input_files(
                {"name": "accounts.csv", "mimeType": "text/csv", "buffer": csv}
            )
            expect(result).to_contain_text(notice)
        layout(page, "Verified release audit", errors)

        # The files each have valid signatures but an older audit cannot extend a newer one.
        check(previous, current)
        expect(error).to_contain_text("older or shorter")
        expect(result).to_be_hidden()
        edited = json.loads(current, object_pairs_hook=_unique)
        edited["payload"]["remainingCents"] += 1
        check(canonical(edited), previous)
        expect(error).to_contain_text("signature is invalid")
        expect(result).to_be_hidden()
        layout(page, "Rejected release audit", errors)
    finally:
        context.close()


def run(size: tuple[int, int], origin: str, capture: bool = False) -> str:
    label = f"{size[0]}x{size[1]}"
    owner = f"Release QA {label}"
    errors: list[str] = []
    phase = "setup"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                buyer = profile(browser, origin, size, errors)
                guest = profile(browser, origin, size, errors)
                key_response = guest.context.request.get(
                    origin + "/workspace/public-key", max_redirects=0
                )
                require(key_response.status == 200, "The release key endpoint was unavailable.")
                key = key_response.json()["public_key"]
                require(re.fullmatch("[a-f0-9]{64}", key) is not None, "Invalid public key.")
                code = create(buyer, origin, owner, errors)
                phase = "approvals"
                ids = [approve(buyer, guest, origin, plan) for plan in PLANS]
                assert_guest(guest, origin)
                phase = "CSV"
                workspace, check = compare(buyer, origin, ids)
                require(
                    post(guest, workspace, {"action": "audit"})[0][0] == 401,
                    "A reviewer was allowed to download the owner's ledger.",
                )
                require(
                    post(buyer, secrets.token_hex(32), {"action": "audit"})[0][0] == 401,
                    "A stale workspace tab could request an unrelated audit.",
                )

                phase = "shared limit"
                set_limit(buyer, origin, ids, errors)
                phase = "reserve and dispatch"
                view = mutate(buyer, origin, "reserve", "#reserve-" + ids[0])
                balances(view, AMOUNT, 0, 0)
                (first,) = view["reservations"]
                require(
                    first["campaignId"] == ids[0] and first["checkId"] == check["id"],
                    "Reservation used the wrong approval.",
                )
                view = dispatch(buyer, origin, first["id"], errors)
                balances(view, 0, AMOUNT, 0)
                phase = "first signed download"
                prior = download(buyer, origin, key, workspace, view, check)
                phase = "concurrent reservations"
                winner, blocked, raced = race(buyer, workspace, check["id"], ids[1:], view)
                buyer.locator("#refresh-workspace").click()
                buyer.locator("#release-tab").click()
                expect(buyer.locator("#release-remaining")).to_contain_text("1,000")
                expect(buyer.locator('[data-stage="over"]')).to_contain_text(
                    PLANS[ids.index(blocked)][2]
                )
                expect(buyer.locator("#reserve-" + blocked)).to_have_count(0)
                layout(buyer, "Capacity race", errors)
                if capture and "CI" not in os.environ:
                    text = buyer.locator("body").inner_text()
                    require(
                        buyer.url == origin + "/workspace"
                        and not buyer.locator("dialog[open], input[type=password]").count()
                        and not any(value in text for value in (code, workspace, "/approve#")),
                        "Unexpected credentials or another view in capture.",
                    )
                    buyer.mouse.move(1, 1)
                    buyer.screenshot(
                        path=f".local/releases-{label}.png",
                        full_page=True,
                        animations="disabled",
                        caret="hide",
                    )
                phase = "confirm"
                view = settle(buyer, origin, first["id"], "confirmed", errors)
                balances(view, AMOUNT, 0, AMOUNT)
                require(view["eventCount"] == raced["eventCount"] + 1, "Lost a concurrent update.")

                phase = "revocation and cancellation"
                name = PLANS[ids.index(winner["campaignId"])][2]
                revoke_and_cancel(buyer, origin, workspace, winner, name, blocked)

                phase = "failed launch"
                view = mutate(buyer, origin, "reserve", "#reserve-" + blocked)
                balances(view, AMOUNT, 0, AMOUNT)
                (last,) = [r for r in view["reservations"] if r["campaignId"] == blocked]
                view = dispatch(buyer, origin, last["id"], errors)
                balances(view, 0, AMOUNT, AMOUNT)
                view = settle(buyer, origin, last["id"], "failed", errors)
                balances(view, 0, 0, AMOUNT)
                phase = "history"
                history(buyer, origin, owner, code, {check["digest"]: check}, errors)
                buyer.locator("#release-tab").click()
                expect(buyer.locator("#release-remaining")).to_contain_text("3,000")
                expect(buyer.locator('[data-stage="confirmed"]')).to_contain_text(
                    "QA platform confirmed"
                )
                returned = buyer.locator("details").filter(has_text="Returned to budget")
                returned.locator("summary").click()
                expect(returned).to_contain_text(name)
                expect(returned).to_contain_text("Cancelled")
                expect(returned).to_contain_text("QA platform failed")
                layout(buyer, "Release history", errors)
                phase = "audit continuity"
                latest = download(buyer, origin, key, workspace, view, check, prior)
                phase = "cleanup"
                erase(buyer, origin, code)
                phase = "offline browser verification"
                verify_in_browser(browser, size, origin, key, latest, prior, errors)
            finally:
                browser.close()
    except CheckFailure as exc:
        errors.append(str(exc))
    except (
        Error,
        AssertionError,
        InvalidSignature,
        RuntimeError,
        ValueError,
        OSError,
        KeyError,
        IndexError,
        TypeError,
        subprocess.TimeoutExpired,
    ) as exc:
        # Browser failures and command arguments may contain one-time guest links or codes.
        trace = exc.__traceback__
        while trace and trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        errors.append(f"{phase} ({type(exc).__name__} at line {trace.tb_lineno if trace else 0})")
    if errors:
        return f"FAIL {label} · " + " · ".join(errors)
    return f"PASS {label} · shared cap, concurrency, retries, manual outcomes, revocation, signed history and offline browser verification"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=target)
    parser.add_argument(
        "--capture", action="store_true", help="Save the synthetic cap view under .local/"
    )
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        reports = list(pool.map(partial(run, origin=args.url, capture=args.capture), SIZES))
    print("\n".join(reports))
    return int(any(report.startswith("FAIL") for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
