"""Record the app and on-screen narration. Provider calls require explicit opt-in."""

import argparse
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import Page, sync_playwright

SIZE = {"width": 1440, "height": 1000}


def check_local(url: str, live: bool = False) -> dict:
    parts = urlsplit(url)
    if (
        parts.scheme != "http"
        or parts.hostname not in {"127.0.0.1", "localhost"}
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise SystemExit("Use a loopback HTTP origin, such as http://127.0.0.1:8125")
    response = httpx.get(f"{url}/api/workshop", trust_env=False, timeout=5)
    response.raise_for_status()
    status = response.json()
    if not live and (
        status.get("analyst_live") is not False or status.get("vault_live") is not False
    ):
        raise SystemExit("Use offline mode, or specify --live for provider calls.")
    return status


def perform(page: Page, out: Path, settings: dict, inbox: bool, campaign: bool) -> None:
    def caption(title: str, text: str) -> None:
        page.evaluate(
            """([title,text]) => {
            const bar = document.querySelector('#film-caption') || document.createElement('aside');
            bar.id = 'film-caption';
            const label = document.createElement('b');
            label.textContent = title;
            bar.replaceChildren(label, document.createTextNode(text));
            (document.querySelector("dialog[open]") || document.body).append(bar);
        }""",
            [title, text],
        )

    # Selectors synchronize app state. Pauses set reading time for the audience.
    def hold(selector: str, duration: int, shot: str | None = None) -> None:
        page.locator(selector).wait_for(state="visible")
        page.wait_for_timeout(800)
        if shot:
            page.screenshot(
                path=out / f"{shot}.png",
                caret="hide",
                clip={"x": 0, "y": 0, "width": 1440, "height": 900},
            )
        page.wait_for_timeout(duration - 800)

    def click(selector: str) -> None:
        button = page.locator(selector)
        button.hover()
        page.wait_for_timeout(400)
        button.click()
        page.mouse.move(8, 8)

    page.evaluate("document.fonts.ready")
    caption("THE REQUEST", "Santa wants to reroute $500. Can you spot the fake?")
    hold("#verify:enabled", 4200, "ready")
    caption(
        "THE CHECK",
        f"{settings['analyst']} reviews the message. SantaShield checks the order against the ledger.",
    )
    click("#verify")
    page.locator("#rescue").wait_for()
    if "No valid assessment" in page.locator(".assessment").inner_text():
        raise RuntimeError("Incomplete analyst review. No demo video produced.")
    caption("BLOCKED", "A look-alike sender. One changed digit. Zero requests for a signing key.")
    hold("#rescue", 4700, "blocked")
    caption("THE RESCUE", "Discard the email. Recheck the original order from Santa’s ledger.")
    click("#rescue")
    page.locator("#tamper").wait_for(state="visible")
    source = (
        "a key derived from a 1Password secret" if settings["vault_live"] else "a local demo key"
    )
    caption("100 TOYS SAVED", f"The workshop signs the approved order with {source}.")
    hold('#proof[data-valid="true"]', 4600, "released")
    click("#tamper")
    caption("THE PROOF", "Change one digit on a copy. The browser rejects the signature.")
    hold('#proof[data-valid="false"]', 4200, "tampered")
    click("#tamper")
    caption("VERIFIED", "Restore the digit. The original receipt still checks out.")
    hold('#proof[data-valid="true"]', 2000)
    with page.expect_download() as download:
        page.locator("#download").click()
    download.value.save_as(out / "NP-042-receipt.json")
    if campaign:
        click('a[href="/campaign"]')
        page.locator("#check:enabled").wait_for()
        if page.locator("#source").inner_text() != "Sample evaluation":
            raise RuntimeError("Only the fictional sample may be recorded.")
        caption(
            "AUBRIC.AI", "This $5,000 ad passed review. Then an editor added a delivery guarantee."
        )
        hold('[data-preset="claim"][aria-pressed="true"]', 4900, "campaign")
        click("#check")
        caption("ON HOLD", "The new promise was never reviewed. No signing key was requested.")
        hold('#verdict[data-state="hold"] #fix', 4200, "hold")
        click("#fix")
        caption("RESTORED", "Recheck the original files, copy, account, destination and budget.")
        hold('#verdict[data-state="allow"] #sign', 3600, "approval")
        click("#sign")
        caption("SIGNED", "A media buyer can now verify the files before upload. No ad went live.")
        hold('#verdict[data-state="signed"] #save', 4900, "manifest")
        with page.expect_download() as download:
            page.locator("#save").click()
        download.value.save_as(out / "manifest.json")
    elif inbox:
        click("#reset")
        hold("#verify:enabled", 800)
        caption("FRESH INBOX", "Now let the same agent handle four orders on its own.")
        click("#sweep")
        hold("#batch[open]", 1800)
        click("#start-batch")
        page.locator("#start-batch:enabled").wait_for()
        if page.locator("#batch-heading").inner_text() != "300 toys released":
            raise RuntimeError("Unexpected inbox result. Review Activity.")
        caption(
            "STORM CLEARED",
            "Two bad requests blocked. One order held. Three signed releases for 300 toys.",
        )
        hold("#batch[open]", 4800, "inbox")
    else:
        click("#activity")
        caption("ACTIVITY", "One blocked request. One signed rescue. No money moved.")
        hold("#ledger[open]", 3000)


def capture(
    url: str, out: Path, live: bool = False, inbox: bool = False, campaign: bool = False
) -> Path:
    settings = check_local(url, live)
    if campaign:
        config = httpx.get(f"{url}/api/campaign", trust_env=False, timeout=5)
        if config.raise_for_status().json().get("source") != "Sample evaluation":
            raise SystemExit("Record the bundled sample only. Unset SANTASHIELD_CAMPAIGN_DIR.")
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as scratch, sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome" if Path("/Applications/Google Chrome.app").exists() else None
        )
        context = browser.new_context(
            viewport=SIZE,
            device_scale_factor=1,
            record_video_dir=scratch,
            record_video_size=SIZE,
            service_workers="block",
        )
        try:
            context.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(f"{url}/") else route.abort()
                ),
            )
            page = context.new_page()
            page.set_default_timeout(60000 if live else 8000)
            page.goto(url)
            perform(page, out, settings, inbox, campaign)
            video = page.video
        finally:
            context.close()
            browser.close()

        if executable := shutil.which("ffmpeg"):
            mp4 = Path(scratch) / "santashield.mp4"
            result = subprocess.run(
                [
                    executable,
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video.path()),
                    "-an",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "16",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(mp4),
                ],
                check=False,
            )
            if result.returncode == 0:
                return mp4.replace(out / mp4.name)
            print("MP4 conversion failed. Keeping the original WebM.")
        return video.path().replace(out / "santashield.webm")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8125")
    parser.add_argument("--out", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--live", action="store_true", help="Allow the server's configured providers"
    )
    endings = parser.add_mutually_exclusive_group()
    endings.add_argument("--inbox", action="store_true", help="Finish with an autonomous inbox run")
    endings.add_argument("--campaign", action="store_true", help="Finish with the sample campaign")
    args = parser.parse_args()
    print(capture(args.url.rstrip("/"), args.out, args.live, args.inbox, args.campaign))
