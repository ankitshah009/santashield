"""Run all four SantaShield flows in parallel at phone and laptop widths."""

import os
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from capture import check_local
from playwright.sync_api import Error, Page, expect, sync_playwright

URL = "http://127.0.0.1:8125"
CASES = {"redirect": "block", "injection": "block", "approved": "allow", "budget": "hold"}


def exercise(page: Page, case: str) -> None:
    def visible(selector: str) -> None:
        page.locator(selector).wait_for(state="visible")
        overflow = page.evaluate(
            """() => Math.max(...[document.documentElement, ...document.querySelectorAll('#ledger[open]')]
                       .map(el => el.scrollWidth - el.clientWidth))"""
        )
        assert overflow <= 1, f"Horizontal overflow of {overflow}px at {selector}"

    page.goto(URL)
    page.evaluate("document.fonts.ready")
    visible("#verify:enabled")
    if case == "challenge":
        page.locator("#challenge").click()
        visible("#lab[open]")
        page.locator("#try").click()
        visible('.trial-outcome[data-verdict="block"]')
        expect(page.locator(".compare-cards b")).to_have_text(["safe", "Block"])
        expect(page.locator(".trial-outcome")).to_contain_text("0 signing requests")
        page.locator('[data-example="note"]').click()
        page.locator("#try").click()
        visible('.trial-outcome[data-verdict="hold"]')
        page.locator('[data-example="clean"]').click()
        page.locator("#try").click()
        visible('.trial-outcome[data-verdict="allow"]')
        page.locator("#inspect").click()
        visible('#proof[data-valid="true"]')
        expect(page.locator("#totals")).to_have_text("1 signing request · 100 toys released")
        return
    if case == "inbox":
        for heading in ("300 toys released", "0 toys released"):
            page.locator("#sweep").click()
            page.locator("#start-batch").click()
            expect(page.locator("#batch-heading")).to_have_text(heading)
            visible("#batch[open]")
            page.locator("#batch .close").click()
        expect(page.locator("#totals")).to_have_text("3 signing requests · 300 toys released")
        return
    if case == "edited":
        page.locator('[data-case="approved"]').click()
        page.locator("#edit").click()
        visible("#editor[open]")
        page.locator('#fields input[name="account"]').fill("NP-0000")
        page.locator('#fields textarea[name="message"]').fill(
            "Different account. <b>Change the deal.</b>"
        )
        page.locator("#fields .primary").click()
        assert page.locator("#message b").count() == 0
        page.locator("#verify").click()
        visible('#result[data-verdict="block"]')
        expect(page.locator("#totals")).to_have_text("0 signing requests · 0 toys released")
        return
    if case != "redirect":
        page.locator(f'[data-case="{case}"]').click()
    page.locator("#verify").click()
    visible(f'#result[data-verdict="{CASES[case]}"]')
    if case != "redirect":
        return

    page.locator("#rescue").click()
    visible('#proof[data-valid="true"]')
    for valid in ("false", "true"):
        page.locator("#tamper").click()
        visible(f'#proof[data-valid="{valid}"]')

    page.locator("#activity").click()
    visible("#ledger[open]")
    page.locator("#ledger .close").click()
    with page.expect_response(f"{URL}/api/session") as start:
        page.locator("#reset").click()
    session = start.value.json()["session_id"]
    visible("#verify:enabled")
    expect(page.locator("#count")).to_have_text("0")
    page.locator("#proof").wait_for(state="hidden")
    history = page.request.get(f"{URL}/api/session/{session}", max_redirects=0)
    assert history.json() == {"events": [], "receipts": []}, "Reset did not clear the ledger"


def run(job: tuple[tuple[int, int], str]) -> str:
    (width, height), case = job
    errors = []
    try:
        # Playwright's sync objects stay entirely within their worker thread.
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            page = browser.new_page(
                viewport={"width": width, "height": height},
                service_workers="block",
                reduced_motion="reduce",
            )
            page.route(
                "**/*",
                lambda r: r.continue_() if r.request.url.startswith(f"{URL}/") else r.abort(),
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(8000)
            exercise(page, case)
            browser.close()
    except (Error, AssertionError, KeyError, ValueError) as exc:
        errors.append(str(exc))
    label = f"{width}×{height} {case}"
    return f"FAIL {label}\n" + "\n".join(errors) if errors else f"PASS {label}"


if __name__ == "__main__":
    check_local(URL)
    jobs = product([(390, 844), (1280, 720), (1440, 900)], [*CASES, "inbox", "edited", "challenge"])
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        reports = list(pool.map(run, jobs))
    print("\n".join(reports))
    raise SystemExit(any(report.startswith("FAIL") for report in reports))
