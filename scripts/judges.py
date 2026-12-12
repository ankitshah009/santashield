"""Assemble a judge handoff, optionally verifying the recorded operator receipt."""

import argparse
import json
import re
import stat
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from preview import activation
from preview.engine import DEMO_PIN
from santashield.verify import _unique, canonical
from scripts.package import FILES, SENSITIVE, source

INPUTS = {
    "SantaShield-88s.mp4": "youtube/SantaShield-88s.mp4",
    "SantaShield.en.srt": "youtube/SantaShield.en.srt",
    "SantaShield-thumbnail.jpg": "youtube/SantaShield-thumbnail.jpg",
    "preview.png": "final/ready.png",
    "SantaShield.mp4": "final/santashield.mp4",
    "NP-042-receipt.json": "final/NP-042-receipt.json",
    "NP-042-receipt.html": "final/NP-042-receipt.html",
    "manifest.json": "final/manifest.json",
    "santashield-source.zip": "santashield-source.zip",
    "evaluation.md": "evaluation.md",
    "evaluation.json": "evaluation.json",
    "campaign-drill.md": "campaign-drill.md",
    "publisher-drill.md": "publisher-drill.md",
    "budget-drill.md": "budget-drill.md",
}
START = "START-HERE.html"
ACTIVATION = "activation.json"

RECEIPT = """<div class="row">
<a href="activation.json" download>Activation receipt · JSON</a><span>Signed revision 3</span>
</div>
<details>
<summary>Verify the activation without a vault</summary>
<p>Save <strong>activation.json</strong> in the unzipped source folder, alongside
<strong>README.md</strong>. Run this command there. First setup may need internet access.</p>
<pre>uv run --python 3.14 --frozen python -m preview.activation activation.json --signer-key __SIGNER__ --approval-key __APPROVAL__</pre>
<p>The two public keys check the sample approval and the operator’s decision to activate
revision 3. Confirm public keys independently when verifying someone’s identity.
The receipt cannot establish where the signing secret was stored or whether an ad ran.</p>
</details>"""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:;
media-src 'self' file: data:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>Who added a zero? · SantaShield by Aubric</title>
<style>
:root{--pine:#08342f;--cream:#fffaf0;--gold:#ffd780;--ink:#143f37;--muted:#486259}
*{box-sizing:border-box}
body{margin:0;background:#f9f6ec;color:var(--ink);font:16px/1.5 system-ui,sans-serif}
.wrap{width:min(1232px,91vw);margin:auto}
header,nav,figcaption,.brand,.workshop,.row,footer{display:flex;align-items:center;
gap:9px 20px;flex-wrap:wrap}
header,figcaption,.workshop,.row{justify-content:space-between}
.hero{background:radial-gradient(ellipse at 12% 0,#1c5950,transparent 60%),var(--pine);
color:var(--cream)}
header{border-bottom:1px solid #ffffff30;padding:18px 0}
.brand{gap:10px;font-size:15px;color:#c6e0d5}
.brand b,h1,h2{font-family:Georgia,serif;color:inherit;line-height:1.07;letter-spacing:-.04em}
.brand b{font-size:30px;color:var(--cream)}
.brand svg{width:29px;height:32px;color:var(--gold)}
.kicker{font-size:12px;line-height:1.4;font-weight:760;text-transform:uppercase;letter-spacing:.12em}
.hero .kicker,.hero a,em{color:var(--gold)}
.intro,.proof{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);
gap:clamp(24px,4.2vw,58px);padding:clamp(26px,3.4vw,48px) 0}
.intro{align-items:center}
figure,h1,h2,p{margin:0}
video{display:block;width:100%;aspect-ratio:16/9;border-radius:16px;background:#041f1a;
box-shadow:0 0 0 1px #ffdf993d,0 14px 26px #00130c54}
figcaption{margin-top:14px}
h1{font-size:23px;letter-spacing:-.025em}
nav{font-size:14px;gap:4px 18px}
a{font-weight:680;color:#0a5745;text-decoration-thickness:1px;text-underline-offset:4px;
padding-block:5px}
a:hover{ text-decoration-thickness:2px}
:focus-visible{outline:3px solid #e99f30;outline-offset:4px}
.intro h2{font-size:clamp(39px,4.1vw,60px);margin:13px 0 18px;text-wrap:balance}
.intro p{max-width:44ch;font-size:clamp(16px,1.26vw,18px);color:#d7e8e0;text-wrap:pretty}
.intro p strong{color:var(--cream)}
.intro .primary{display:inline-flex;align-items:center;gap:18px;background:var(--gold);
padding:13px 20px;border-radius:10px;color:var(--pine);text-decoration:none;margin-top:22px}
.intro .primary:hover{background:#ffebbb}
.proof{grid-template-columns:1fr 1.08fr}
.proof .kicker{color:#846012}
.proof h2,.workshop h2{font-size:clamp(25px,2.3vw,34px);margin:9px 0 13px}
.proof p,.workshop p,footer{color:var(--muted)}
.proof p+p{margin-top:12px}
code{font:600 .92em ui-monospace,monospace;white-space:nowrap;color:var(--ink)}
details{padding:8px 0 12px}
summary{color:#0a5745;font-weight:680;cursor:pointer}
details p{font-size:14px;margin-top:9px}
pre{font:500 13px/1.5 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;
padding:12px;border-radius:10px;background:#e7eee2}
.row{border-top:1px solid #ced8c9;padding:8px 0;gap:0 14px}
.row span{font-size:14px;color:var(--muted)}
.row:last-child{border-bottom:1px solid #ced8c9}
.workshop{background:#e7eee2;border-radius:16px;padding:23px 27px}
.workshop h2{font-size:25px;margin:0 0 4px}
.workshop a:first-child{padding:10px 15px;color:var(--cream);background:var(--pine);
text-decoration:none;border-radius:8px}
.workshop a:first-child:hover{background:#236052}
footer{align-items:baseline;font-size:14px;padding:24px 0 34px}
footer strong{color:var(--ink)}
footer p{flex:1 1 420px}
@media(max-width:930px){
.intro,.proof{grid-template-columns:1fr;gap:26px}
.intro{grid-template-columns:minmax(0,1.3fr) minmax(0,1fr)}
.intro h2{font-size:36px}
.workshop{padding:20px}
}
@media(max-width:785px){
.wrap{width:min(630px,90vw)}
.intro{grid-template-columns:1fr}
.intro h2{font-size:clamp(35px,8vw,45px);margin:9px 0 13px}
.intro p{max-width:52ch}
.intro .primary{margin-top:16px}
.brand b{font-size:25px}
header{gap:7px 12px;padding:14px 0}
header .kicker{font-size:10px}
figcaption{gap:5px 12px}
nav a{padding-block:8px}
.workshop nav{gap:6px 14px}
.row{align-items:baseline}
}
</style>
</head>
<body>
<div class="hero"><div class="wrap">
<header>
<div class="brand">
<svg viewBox="0 0 30 34" fill="none" aria-hidden="true">
<path d="M15 2 28 6v10c0 8-7 13-13 16C9 29 2 24 2 16V6Z" stroke="currentColor" stroke-width="2"/>
<path d="m15 7 2.2 7.1L24 16l-6.8 2.2L15 25l-2.2-6.8L6 16l6.8-1.9Z" fill="currentColor"/>
</svg>
<b>SantaShield</b> by Aubric</div>
<span class="kicker">Santa’s Agenthon · 2026</span>
</header>
<section class="intro" aria-labelledby="title">
<figure>
<video controls playsinline preload="metadata" src="SantaShield-88s.mp4"
poster="SantaShield-thumbnail.jpg" aria-labelledby="title">
<track kind="captions" label="English" srclang="en" src="data:text/vtt;base64,__VTT__" default>
<a href="SantaShield-88s.mp4">Watch the 88-second film</a>
</video>
<figcaption>
<h1 id="title">Who added a zero?</h1>
<nav aria-label="Film files">
<a href="SantaShield-88s.mp4">Film · MP4</a>
<a href="SantaShield.en.srt" download>English captions · SRT</a>
<a href="SantaShield-thumbnail.jpg" download>Poster</a>
</nav>
</figcaption>
</figure>
<div>
<span class="kicker">88 seconds · Holiday ad simulation</span>
<h2>A valid signature.<br>A <em>$45,000</em> gap.</h2>
<p>Evergreen Toys approved a <strong>$5,000</strong> ad. The publisher saved
<strong>$50,000</strong>. The signature still verifies because it covers the original.
SantaShield reads back the creative, copy and seven launch settings, then pauses the changed ad.</p>
<a class="primary" href="santashield-source.zip" download>Download the demo · ZIP
<span aria-hidden="true">↓</span></a>
</div>
</section>
</div></div>
<main class="wrap">
<div class="proof">
<section aria-labelledby="try">
<span class="kicker">Try the simulator</span>
<h2 id="try">Can a retry charge twice?</h2>
<p>For a browser walkthrough, visit <code>https://santashield.vercel.app</code>
and choose <strong>Review flagged ad</strong>. The hosted race replays signed snapshots.</p>
<p>Install <strong>uv, Node.js 22.14 or newer and npm</strong>. Unzip the source and run
<code>./preview/run offline</code> from the <code>santashield</code> folder.
First setup may need internet access. Open <code>127.0.0.1:8130</code> in Chrome.</p>
<p>Choose <strong>Review flagged ad</strong>, then <strong>Shared budget → Start race</strong>.
Four buyers ask for $2,000 each.
Two fit. One worker crashes after delivery. Choose <strong>Retry safely</strong> and count
the receipts. Still two. Now <strong>Revoke approval</strong> and watch even $1 fail.</p>
</section>
<section aria-labelledby="evidence">
<span class="kicker">Local test results</span>
<h2 id="evidence">Check the evidence</h2>
<div class="row"><a href="manifest.json" download>Signed approval · JSON</a><span>Sample ad</span></div>
__ACTIVATION__
<div class="row"><a href="campaign-drill.md" download>Final files · MD</a><span>10 export cases</span></div>
<div class="row"><a href="publisher-drill.md" download>Publisher history · MD</a><span>512 checks</span></div>
<div class="row"><a href="budget-drill.md" download>Crash recovery · MD</a><span>128 simulated placements</span></div>
</section>
</div>
<section class="workshop" aria-labelledby="game">
<div><h2 id="game">One digit could reroute 100 toys.</h2>
<p>Change a receipt and check its signature offline.</p></div>
<nav aria-label="Original workshop">
<a href="NP-042-receipt.html">Try the one-digit test →</a>
<a href="SantaShield.mp4">Workshop film</a>
<a href="preview.png">Still</a>
<a href="NP-042-receipt.json" download>Receipt</a>
<a href="evaluation.md" download>Test summary</a>
<a href="evaluation.json" download>All cases</a>
</nav>
</section>
<footer>
<p>The film uses the <strong>Grok API</strong> to flag suspicious wording and draft an ad edit.
The toy workshop uses a temporary Ed25519 key. __SIGNING_SCOPE__
The offline rehearsal requires no credentials.</p>
<p>The <strong>Aubric verdict</strong> is a sample. The publisher and exchange run locally.
The $45,000 is a simulated budget difference. No ad ran, no money moved and no toys shipped.</p>
</footer>
</main></body></html>
"""


def _page(srt: bytes, receipt: str = "") -> bytes:
    # Inline the browser's WebVTT track so a file:// page needs no caption server.
    # The SRT itself stays untouched for players and editors that support it.
    text = srt.decode("utf-8-sig").replace("\r\n", "\n").strip()
    timecode = r"(\d{2}:\d{2}:\d{2}),(\d{3})"
    vtt, cues = re.subn(
        rf"^{timecode} --> {timecode}$", r"\1.\2 --> \3.\4", text, flags=re.MULTILINE
    )
    if not cues:
        raise ValueError("Expected timed English captions.")
    track = b64encode(("WEBVTT\n\n" + vtt + "\n\n").encode()).decode("ascii")
    scope = (
        "In the campaign clip, the desktop service reads a dedicated <strong>1Password</strong> "
        "field to sign the restored $5,000 revision."
        if receipt
        else "The desktop campaign simulator requires 1Password for live signing."
    )
    return (
        PAGE.replace("__VTT__", track)
        .replace("__ACTIVATION__", receipt)
        .replace("__SIGNING_SCOPE__", scope)
        .encode()
    )


def _activation(root: Path, signer_key: str) -> tuple[bytes, str]:
    """Accept only the public sample receipt, under a separately supplied signer pin."""
    data = source(root / "artifacts", "youtube/activation.json")
    if len(data) > 65_536 or not re.fullmatch("[0-9a-f]{64}", signer_key):
        raise ValueError("Invalid operator public key or activation size.")
    try:
        receipt = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        if (
            not activation.verify(receipt, signer_key=signer_key, approval_key=DEMO_PIN)
            or receipt["payload"]["revision"] != 2
            or canonical(receipt["manifest"])
            != canonical(
                json.loads(source(root, "preview/manifest.json"), object_pairs_hook=_unique)
            )
        ):
            raise ValueError
    except ValueError, RecursionError:
        raise ValueError("Expected a verified activation of the sample campaign.") from None
    return data, RECEIPT.replace("__SIGNER__", signer_key).replace("__APPROVAL__", DEMO_PIN)


def _check_source(data: bytes, *, root: Path | None = None) -> None:
    # The nested archive must also contain only the reviewed source paths.
    with ZipFile(BytesIO(data)) as archive:
        expected = {f"santashield/{name}" for name in FILES}
        if set(archive.namelist()) != expected or len(archive.infolist()) != len(expected):
            raise ValueError("Rebuild the source ZIP using scripts.package.")
        for item in archive.infolist():
            path = item.filename.removeprefix("santashield/")
            mode = 0o755 if path in {"demo", "preview/run"} else 0o644
            if item.external_attr >> 16 != (stat.S_IFREG | mode):
                raise ValueError("Invalid file in the source ZIP.")
            contents = archive.read(item)
            if SENSITIVE.search(contents):
                raise ValueError("Invalid file in the source ZIP.")
            if root is not None and contents != source(root, path):
                raise ValueError("Source ZIP is stale. Rebuild it using scripts.package.")


def build(root: Path, *, activation_key: str | None = None) -> Path:
    out = root / "artifacts"
    folder = out / "SantaShield"
    destination = out / "SantaShield-judges.zip"
    if any(path.is_symlink() for path in (root, out, folder, destination)):
        raise ValueError("Refusing symlink in the judge output path.")
    captions = source(out, INPUTS["SantaShield.en.srt"])
    generated = {"SantaShield.en.srt": captions}
    receipt = ""
    names = (START, *INPUTS)
    if activation_key is not None:
        generated[ACTIVATION], receipt = _activation(root, activation_key)
        names = (*names, ACTIVATION)
    generated[START] = _page(captions, receipt)
    with TemporaryDirectory(dir=out) as temporary:
        stage = Path(temporary)
        archive = stage / destination.name
        with ZipFile(archive, "x") as bundle:
            for name in names:
                data = generated[name] if name in generated else source(out, INPUTS[name])
                if not data:
                    raise ValueError(f"Empty judge file: {name}")
                if name == "santashield-source.zip":
                    _check_source(data, root=root)
                (stage / name).write_bytes(data)
                item = ZipInfo(f"SantaShield/{name}")
                item.create_system = 3
                item.external_attr = (stat.S_IFREG | 0o644) << 16
                compressed = name.endswith((".png", ".jpg", ".mp4", ".zip"))
                bundle.writestr(item, data, ZIP_STORED if compressed else ZIP_DEFLATED)
        # Publish only after every input has been read and checked. The ZIP never
        # walks the output directory, which can contain files from a previous run.
        folder.mkdir(exist_ok=True)
        for name in names:
            (stage / name).replace(folder / name)
        return archive.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--activation-key", help="Trusted public key for youtube/activation.json")
    args = parser.parse_args()
    print(build(Path(__file__).absolute().parents[1], activation_key=args.activation_key))
