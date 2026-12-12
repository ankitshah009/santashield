"""Capture the offline workshop at phone, laptop and projector sizes."""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from capture import check_local
from playwright.sync_api import Error, Page, expect, sync_playwright

SIZES = ((390, 844), (1280, 720), (1440, 900), (1920, 1080))

# Measure before Playwright scrolls buttons into view to click them. Include
# the dialog's own clipping bounds when it has an internal scrollbar.
LAYOUT = """button => {
    const root = document.documentElement;
    const dialog = document.querySelector('dialog[open]');
    const frame = dialog?.getBoundingClientRect() ?? {
        top: 0, left: 0, right: root.clientWidth, bottom: root.clientHeight
    };
    const r = button.getBoundingClientRect();
    const overflow = el => el ? el.scrollWidth - el.clientWidth : 0;
    return {
        fits: r.top >= frame.top && r.bottom <= frame.bottom &&
              r.left >= frame.left && r.right <= frame.right &&
              r.top >= 0 && r.bottom <= root.clientHeight &&
              r.left >= 0 && r.right <= root.clientWidth,
        bottom: Math.ceil(r.bottom),
        overflow: Math.max(overflow(root), overflow(dialog))
    };
}"""


def exercise(page: Page, url: str, folder: Path, actions: dict, errors: list[str]) -> None:
    def shot(name: str, selector: str) -> None:
        button = page.locator(selector)
        button.wait_for(state="visible")
        page.mouse.move(2, 2)
        page.evaluate("document.fonts.ready")
        layout = button.evaluate(LAYOUT)
        actions[name] = {"selector": selector, **layout}
        if layout["overflow"]:
            errors.append(f"{name}: horizontal overflow of {layout['overflow']}px")
        page.screenshot(
            path=folder / f"{name}.png", full_page=True, animations="disabled", caret="hide"
        )

    page.goto(url)
    shot("initial", "#verify:enabled")
    page.locator("#verify").click()
    shot("blocked", "#rescue:enabled")
    page.locator("#rescue").click()
    page.locator('#proof[data-valid="true"]').wait_for()
    shot("released", "#tamper")
    page.locator("#tamper").click()
    page.locator('#proof[data-valid="false"]').wait_for()
    shot("tampered", "#tamper")
    page.locator("#tamper").click()
    page.locator('#proof[data-valid="true"]').wait_for()

    page.locator("#activity").click()
    shot("ledger", "#ledger[open] .close")
    page.locator("#ledger .close").click()
    page.locator("#challenge").click()
    page.locator("#try").click()
    page.locator('.trial-outcome[data-verdict="block"]').wait_for()
    shot("challenge", "#inspect")
    page.locator("#lab .close").click()

    # Start fresh so the inbox has all three sandbox releases outstanding.
    page.locator("#reset").click()
    expect(page.locator("#count")).to_have_text("0")
    page.locator("#sweep").click()
    page.locator("#start-batch").click()
    expect(page.locator("#batch-heading")).to_contain_text("300 toys")
    shot("inbox", "#start-batch:enabled")


def capture(size: tuple[int, int], url: str, out: Path) -> dict:
    width, height = size
    folder = out / f"{width}x{height}"
    folder.mkdir(parents=True, exist_ok=True)
    actions = {}
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    service_workers="block",
                    reduced_motion="reduce",
                )
                page.route(
                    "**/*",
                    lambda r: r.continue_() if r.request.url.startswith(f"{url}/") else r.abort(),
                )
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.set_default_timeout(8000)
                exercise(page, url, folder, actions, errors)
            finally:
                browser.close()
    except (Error, AssertionError) as exc:
        errors.append(str(exc))
    return {"actions": actions, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8125")
    parser.add_argument("--out", type=Path, default=Path("artifacts/screens"))
    args = parser.parse_args()
    url = args.url.rstrip("/")
    check_local(url)
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        jobs = {f"{w}x{h}": pool.submit(capture, (w, h), url, args.out) for w, h in SIZES}
        reports = {label: job.result() for label, job in jobs.items()}
    report = args.out / "report.json"
    report.write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    for label, result in reports.items():
        print("FAIL" if result["errors"] else "PASS", label)
        for name, action in result["actions"].items():
            if not action["fits"]:
                print(
                    f"  {name}: {action['selector']} needs scrolling (bottom {action['bottom']}px)"
                )
        for error in result["errors"]:
            print(f"  {error}")
    print(report)
    return int(any(result["errors"] for result in reports.values()))


if __name__ == "__main__":
    raise SystemExit(main())
