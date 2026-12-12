"""Assemble the local judge handoff from the approved demo and evidence files."""

import stat
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from scripts.package import FILES, SENSITIVE, source

INPUTS = {
    "preview.png": "final/ready.png",
    "SantaShield.mp4": "final/santashield.mp4",
    "NP-042-receipt.json": "final/NP-042-receipt.json",
    "NP-042-receipt.html": "final/NP-042-receipt.html",
    "manifest.json": "final/manifest.json",
    "santashield-source.zip": "santashield-source.zip",
    "evaluation.md": "evaluation.md",
    "evaluation.json": "evaluation.json",
    "campaign-drill.md": "campaign-drill.md",
}
START = "START-HERE.html"

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:;
media-src 'self' file:; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>SantaShield · Santa’s Agenthon</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#faf7ee;color:#153e39;font:17px/1.5 system-ui,sans-serif}
main{max-width:1280px;margin:auto;padding:clamp(20px,3vw,42px) clamp(18px,4vw,52px)}
header,.links,footer{display:flex;align-items:center;flex-wrap:wrap;gap:8px 20px}
header,footer{justify-content:space-between}
header{border-bottom:1px solid #cdd6cb;padding-bottom:16px}
header strong,h1,h2{font-family:Georgia,serif;letter-spacing:-.045em;line-height:1.04}
header strong{font-size:clamp(24px,2.6vw,34px)}
small{color:#a73828;font-size:12px;font-weight:750;text-transform:uppercase;letter-spacing:.1em}
section{display:grid;grid-template-columns:minmax(0,1.38fr) minmax(0,1fr);
gap:clamp(24px,3.5vw,48px);align-items:center;margin:clamp(22px,3.3vw,42px) 0}
video{display:block;width:100%;border-radius:15px;background:#103d36;
box-shadow:0 10px 22px #1f362922}
h1{font-size:clamp(34px,3.85vw,49px);margin:10px 0 18px}
h2{font-size:clamp(26px,2.65vw,36px);margin:8px 0 10px}
p{margin:12px 0;color:#415e56;text-wrap:pretty}
a{color:#124b41;text-underline-offset:4px;font-weight:660;padding:5px 0}
a:hover{text-decoration-thickness:2px}
a:focus-visible,video:focus-visible{outline:3px solid #ce862e;outline-offset:4px}
.primary{display:inline-block;background:#b8382a;color:#fff;text-decoration:none;
padding:13px 19px;margin:6px 0 10px;border-radius:11px}
.primary:hover{background:#972f22}
.links,footer{font-size:15px}
.business{background:#103d36;color:#fff6e3;padding:clamp(20px,3vw,34px);
border-radius:16px;grid-template-columns:1.6fr 1fr;gap:14px 42px;margin-bottom:22px}
.business p{color:#e3ede5;margin-bottom:0;font-size:16px}
.business small,.business a{color:#ffda8d}
.business q{color:#fff6e3;font-weight:650}
.business .links{flex-direction:column;align-items:flex-start;gap:4px}
footer{border-bottom:1px solid #cdd6cb;padding:0 0 14px}
.limits{font-size:14px;margin:16px 0 0}
@media(max-width:880px){
section,.business{grid-template-columns:1fr;gap:18px}
h1{font-size:clamp(32px,7.7vw,44px)}
header small{font-size:10px;letter-spacing:.06em}
body{font-size:16px}
.links{gap:4px 16px}
.links a{padding:10px 0}
.business .links{gap:0}
}
</style>
</head>
<body><main>
<header><strong>SantaShield</strong><small>Santa’s Agenthon · 2026</small></header>
<section aria-labelledby="title">
<video controls playsinline preload="metadata" src="SantaShield.mp4" poster="preview.png"
aria-label="SantaShield demo with captions"></video>
<div>
<small>Workshop demo · Captions on</small>
<h1 id="title">Stop the scam.<br>Save the shipment.</h1>
<p>“Santa” wants to redirect $500 before takeoff. Can you spot the two characters
that give him away?</p>
<p>Watch the agent rescue the order for 100 toys. Then change one digit on a copy
of the signed receipt. Your browser checks the signature offline.</p>
<a class="primary" href="NP-042-receipt.html">Try the one-digit test →</a>
<nav class="links" aria-label="Workshop files">
<a href="SantaShield.mp4">Play video</a>
<a href="NP-042-receipt.json" download>Receipt JSON</a>
<a href="santashield-source.zip" download>Source code</a>
</nav>
</div>
</section>
<section class="business" aria-labelledby="case">
<div>
<small>Campaign check · Aubric</small>
<h2 id="case">Four words changed the ad.</h2>
<p>The sample Aubric review says Ship. Someone then adds
<q>Guaranteed delivery by Christmas.</q> SantaShield holds the changed draft.
Restore the approved copy and the media buyer can sign the $5,000 launch record.</p>
</div>
<nav class="links" aria-label="Campaign files">
<a href="manifest.json" download>Signed launch manifest · JSON</a>
<a href="campaign-drill.md" download>Offline verification results · MD</a>
</nav>
</section>
<footer>
<strong>Workshop tests</strong>
<nav class="links" aria-label="Workshop test files">
<a href="evaluation.md" download>Test summary · MD</a>
<a href="evaluation.json" download>All cases · JSON</a>
</nav>
</footer>
<p class="limits">The workshop recording uses the live Grok API and a temporary local
Ed25519 key. The campaign uses a sample evaluation. The source includes optional
1Password CLI signing and read-only Aubric verdict checks. All examples are fictional.
No goods ship, no money moves and no ad is published.</p>
</main></body></html>
"""


def _check_source(data: bytes) -> None:
    # The nested archive must also contain only the reviewed source paths.
    with ZipFile(BytesIO(data)) as archive:
        expected = {f"santashield/{name}" for name in FILES}
        if set(archive.namelist()) != expected or len(archive.infolist()) != len(expected):
            raise ValueError("Rebuild the source ZIP using scripts.package.")
        for item in archive.infolist():
            if not stat.S_ISREG(item.external_attr >> 16) or SENSITIVE.search(archive.read(item)):
                raise ValueError("Invalid file in the source ZIP.")


def build(root: Path) -> Path:
    out = root / "artifacts"
    folder = out / "SantaShield"
    destination = out / "SantaShield-judges.zip"
    if any(path.is_symlink() for path in (root, out, folder, destination)):
        raise ValueError("Refusing symlink in the judge output path.")
    names = (START, *INPUTS)
    with TemporaryDirectory(dir=out) as temporary:
        stage = Path(temporary)
        archive = stage / destination.name
        with ZipFile(archive, "x") as bundle:
            for name in names:
                data = PAGE.encode() if name == START else source(out, INPUTS[name])
                if not data:
                    raise ValueError(f"Empty judge file: {name}")
                if name == "santashield-source.zip":
                    _check_source(data)
                (stage / name).write_bytes(data)
                item = ZipInfo(f"SantaShield/{name}")
                item.create_system = 3
                item.external_attr = (stat.S_IFREG | 0o644) << 16
                compressed = name.endswith((".png", ".mp4", ".zip"))
                bundle.writestr(item, data, ZIP_STORED if compressed else ZIP_DEFLATED)
        # Publish only after every input has been read and checked. The ZIP never
        # walks the output directory, which can contain files from a previous run.
        folder.mkdir(exist_ok=True)
        for name in names:
            (stage / name).replace(folder / name)
        return archive.replace(destination)


if __name__ == "__main__":
    print(build(Path(__file__).absolute().parents[1]))
