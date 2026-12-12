"""Prepare an isolated Next.js project for Vercel without desktop credentials or state."""

from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from preview.audit import Auditor, verify
from preview.engine import DEMO_PIN
from preview.race import BudgetDemo
from santashield.verify import canonical
from scripts.package import FILES, source
from scripts.verify_launch import check_launch

SAMPLE = {
    "manifest.json": "preview/manifest.json",
    "creative.png": "examples/campaign/creative.png",
    "copy.txt": "examples/campaign/copy.txt",
    "launch.json": "examples/campaign/launch.json",
}
STATIC = ("icons.svg", "mark.svg", "dm-sans.woff2")
ENTRY_POINTS = {
    "site/app/page.tsx",
    "site/app/review/page.tsx",
    "site/app/scenario/page.tsx",
    "site/app/verify/Verify.tsx",
    "site/app/verify/page.tsx",
    "site/app/verify/verify.module.css",
    "site/app/grok/Grok.tsx",
    "site/app/grok/grok.module.css",
    "site/app/grok/page.tsx",
    "site/app/login/page.tsx",
    "site/app/mcp/route.ts",
    "site/app/auth/session/route.ts",
    "site/app/api/[action]/route.ts",
    "site/app/operator/page.tsx",
    "site/app/approve/page.tsx",
    "site/app/workspace/page.tsx",
    "site/app/workspace/Register.tsx",
    "site/app/workspace/Releases.tsx",
    "site/app/workspace/Reports.tsx",
    "site/app/workspace/Controls.tsx",
    "site/app/workspace/releases.module.css",
    "site/app/workspace/workspace.module.css",
    "site/app/workspace/api/route.ts",
    "site/app/workspace/public-key/route.ts",
    "site/components/PersonalAgent.tsx",
    "site/components/personal.module.css",
    "site/lib/allocate.ts",
    "site/lib/budget-import.ts",
    "site/lib/check-export.ts",
    "site/lib/grok-tools.ts",
    "site/lib/mcp.ts",
    "site/lib/register-auth.ts",
    "site/lib/register-engine.ts",
    "site/lib/register-store.ts",
    "site/lib/register-types.ts",
    "site/lib/release-drill.ts",
    "site/lib/release-engine.ts",
    "site/lib/release-proof.ts",
    "site/lib/release-replay.ts",
    "site/lib/release-types.ts",
    "site/lib/verify-audit.ts",
    "site/lib/hosted.ts",
    "site/lib/personal.ts",
    "site/lib/auth.ts",
    "site/lib/assets.ts",
    "site/next.config.ts",
    "site/package.json",
    "site/package-lock.json",
    "site/proxy.ts",
}
SITE_CONFIG = {
    "eslint.config.mjs",
    "next.config.ts",
    "package-lock.json",
    "package.json",
    "proxy.ts",
    "tsconfig.json",
    "vercel.json",
}


def _race() -> bytes:
    # The temporary issuer, ledger and exchange never enter the deployment directory.
    with TemporaryDirectory(prefix="santashield-race-") as directory:
        buyer = BudgetDemo(Path(directory))
        auditor = Auditor()
        run = auditor.issue(buyer.run())
        recovered = auditor.issue(buyer.recover(run["pool"]))
        revoked = auditor.issue(buyer.revoke(run["pool"]))
        stages = {"run": run, "recover": recovered, "revoke": revoked}
        for audit in stages.values():
            if not verify(audit, public_key=auditor.public_key, approval_key=DEMO_PIN):
                raise ValueError("Could not verify the example budget audit.")
        return canonical({"audit_key": auditor.public_key, **stages})


def _fixtures(root: Path, destination: Path) -> None:
    destination.mkdir()
    for name, original in SAMPLE.items():
        (destination / name).write_bytes(source(root, original))
    if check_launch(
        destination / "manifest.json",
        public_key=DEMO_PIN,
        creative=destination / "creative.png",
        copy=destination / "copy.txt",
        settings=destination / "launch.json",
    ):
        raise ValueError("Sample campaign does not match the signed approval.")
    with ZipFile(destination / "example.zip", "x") as archive:
        for name in SAMPLE:
            archive.writestr(ZipInfo(name), (destination / name).read_bytes())
    (destination / "race.json").write_bytes(_race())


def stage(root: Path) -> Path:
    """Return a fresh, verified project root. Never deploy the source checkout."""
    if not ENTRY_POINTS.issubset(FILES):
        raise ValueError("Incomplete hosted source manifest.")
    out = root / ".local"
    if root.is_symlink() or out.is_symlink():
        raise ValueError("Refusing symlink in the output path.")
    out.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=out) as workspace:
        project = Path(workspace) / "project"
        project.mkdir(mode=0o700)
        for name in FILES:
            if not name.startswith("site/"):
                continue
            path = Path(name).relative_to("site")
            if any(part.startswith(".") or part == "node_modules" for part in path.parts):
                raise ValueError("Hidden files and dependencies must stay outside the deployment.")
            # Tests ship with the reviewed source, never with the hosted application.
            if path.parts[0] == "tests":
                continue
            if path.as_posix() not in SITE_CONFIG and (
                path.parts[0] not in {"app", "components", "lib"}
                or path.suffix not in {".ts", ".tsx", ".css"}
            ):
                raise ValueError("Only runtime source and project config belong in the site.")
            target = project / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source(root, name))
        assets = project / "static-assets"
        assets.mkdir()
        for name in STATIC:
            (assets / name).write_bytes(source(root, "santashield/static/" + name))
        _fixtures(root, project / "fixtures")
        return project.rename(out / ("vercel-" + token_hex(8)))


if __name__ == "__main__":
    print(stage(Path(__file__).absolute().parents[1]))
