"""Exercise the offline sample campaign across four browser widths in parallel."""

import base64
import hashlib
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

import httpx
from capture import check_local
from playwright.sync_api import Error, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8125"
CONFIG = f"{URL}/api/campaign"
SIZES = ((390, 844), (1280, 720), (1440, 900), (1920, 1080))
CASES = {
    "copy": ("hold", "copy", "hold"),
    "url": ("block", "destination", "block"),
    "spend": ("block", "budget", "block-spend"),
    "file": ("hold", "creative", "hold-creative"),
}
# Tiny valid PNG, independent of the bundled campaign artwork.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def require_sample(settings: dict) -> None:
    if (
        settings.get("source") != "Sample evaluation"
        or settings.get("grok") is not False
        or settings.get("signer") != "Local key"
    ):
        raise RuntimeError(
            "Use ./demo local local on port 8125 with the bundled sample evaluation."
        )


def verify_download(path: Path, record: dict) -> None:
    payload = json.loads(path.read_bytes())["payload"]
    assert payload == {"kind": "ad-clearance-v1", **record, "signed_at": payload["signed_at"]}, (
        "Manifest differs from the sample approval"
    )
    check = subprocess.run(
        [
            "uv",
            "run",
            "--python",
            "3.14",
            "--offline",
            "--frozen",
            "--no-sync",
            "python",
            "-m",
            "santashield.ad_signer",
            str(path),
        ],
        cwd=ROOT,
        check=False,
        timeout=20,
        capture_output=True,
        text=True,
    )
    assert check.returncode == 0 and "Valid signature" in check.stdout, (
        "Offline CLI rejected the downloaded manifest"
    )


def exercise(page: Page, case: str, folder: Path) -> None:
    def shot(name: str, selector: str) -> None:
        page.locator(selector).wait_for(state="visible")
        page.mouse.move(2, 2)
        page.evaluate("document.fonts.ready")
        overflow = page.evaluate(
            """() => Math.max(...[document.documentElement, ...document.querySelectorAll('dialog[open]')]
                .map(el => el.scrollWidth - el.clientWidth))"""
        )
        page.screenshot(
            path=folder / f"{name}.png", full_page=True, animations="disabled", caret="hide"
        )
        assert overflow <= 1, f"{name} has {overflow}px horizontal overflow"

    with page.expect_response(CONFIG) as config:
        page.goto(f"{URL}/campaign")
    settings = config.value.json()
    require_sample(settings)
    page.locator("#check:enabled").wait_for()
    if case == "copy":
        shot("initial", "#check:enabled")
    elif case == "file":
        page.locator('[data-preset="original"]').click()
        page.locator("#check:enabled").wait_for()
        # A failed replacement must never leave the old image eligible to sign.
        page.locator("#file").set_input_files(
            {"name": "corrupt.png", "mimeType": "image/png", "buffer": b"not an image"}
        )
        page.locator("#alert").wait_for(state="visible")
        assert page.locator("#check").is_disabled()
        assert page.locator("#creative").is_hidden()
        page.locator("#file").set_input_files(
            {"name": "different.png", "mimeType": "image/png", "buffer": PNG}
        )
    else:
        page.locator(f'[data-preset="{case}"]').click()

    expected, cause, name = CASES[case]
    with page.expect_response(f"{CONFIG}/check") as checked:
        page.locator("#check:enabled").click()
    shot(name, f'#verdict[data-state="{expected}"]')
    result = checked.value.json()
    assert result["verdict"] == expected and result["review_id"] is None, "Unexpected permission"
    assert any(c["code"] == cause and c["status"] == expected for c in result["checks"]), (
        f"Missing {cause} finding"
    )
    if case == "file":
        draft = checked.value.request.post_data_json["draft"]
        assert draft["creative_sha256"] == hashlib.sha256(PNG).hexdigest(), "Incorrect file hash"
        assert draft["copy"] == settings["copy"], "File check also changed the copy"
    if case != "copy":
        return

    with page.expect_response(f"{CONFIG}/check") as restored:
        page.locator("#fix").click()
    shot("allow", '#verdict[data-state="allow"]')
    assert restored.value.json()["verdict"] == "allow", "Restored proposal did not pass"
    page.locator("#sign").click()
    shot("signed", '#verdict[data-state="signed"]')
    with page.expect_download() as saved:
        page.locator("#save").click()
    path = folder / "manifest.json"
    saved.value.save_as(path)
    verify_download(path, settings["record"])


def run(job: tuple[tuple[int, int], str]) -> str:
    (width, height), case = job
    label = f"{width}x{height}"
    folder = ROOT / "artifacts" / "campaign" / label
    errors = []
    try:
        folder.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
            )
            try:
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    service_workers="block",
                    reduced_motion="reduce",
                    accept_downloads=True,
                )
                page.route(
                    "**/*",
                    lambda r: r.continue_() if r.request.url.startswith(f"{URL}/") else r.abort(),
                )
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.set_default_timeout(12_000)
                exercise(page, case, folder)
            finally:
                browser.close()
    except (
        Error,
        AssertionError,
        KeyError,
        ValueError,
        OSError,
        RuntimeError,
        subprocess.TimeoutExpired,
    ) as exc:
        errors.append(str(exc))
    if errors:
        return f"FAIL {label} {case}\n" + "\n".join(errors)
    return f"PASS {label} {case}"


if __name__ == "__main__":
    check_local(URL)
    require_sample(httpx.get(CONFIG, trust_env=False, timeout=5).raise_for_status().json())
    with ThreadPoolExecutor(max_workers=os.process_cpu_count() or 1) as pool:
        reports = list(pool.map(run, product(SIZES, CASES)))
    print("\n".join(reports))
    raise SystemExit(any(report.startswith("FAIL") for report in reports))
