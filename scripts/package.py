"""Build the source distribution with an explicit, reviewed file list."""

import re
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

FILES = (
    ".github/workflows/verify.yml",
    ".gitignore",
    ".python-version",
    "README.md",
    "demo",
    "docs/architecture.md",
    "docs/architecture.svg",
    "docs/aubric.md",
    "docs/event.md",
    "docs/grok-bot.jpg",
    "docs/grok-bot.md",
    "docs/landing.jpg",
    "docs/pilot.md",
    "docs/pitch.md",
    "docs/portfolio.md",
    "docs/preview.jpg",
    "docs/releases.jpg",
    "docs/submission.md",
    "docs/workspace.jpg",
    "examples/campaign/clearance.json",
    "examples/campaign/copy.txt",
    "examples/campaign/creative.png",
    "examples/campaign/launch.json",
    "preview/PLAYBOOK.md",
    "preview/__init__.py",
    "preview/activation.py",
    "preview/app.py",
    "preview/audit.py",
    "preview/engine.py",
    "preview/exchange.py",
    "preview/instructions.py",
    "preview/ledger.py",
    "preview/manifest.json",
    "preview/proof.py",
    "preview/race.py",
    "preview/reconcile.py",
    "preview/run",
    "preview/seal.py",
    "preview/serve.py",
    "preview/worker.py",
    "pyproject.toml",
    "santashield/__init__.py",
    "santashield/ad_signer.py",
    "santashield/agent.py",
    "santashield/app.py",
    "santashield/aubric.py",
    "santashield/campaign.py",
    "santashield/clearance.py",
    "santashield/inbox.py",
    "santashield/models.py",
    "santashield/policy.py",
    "santashield/providers.py",
    "santashield/static/app.js",
    "santashield/static/campaign.css",
    "santashield/static/campaign.html",
    "santashield/static/campaign.js",
    "santashield/static/dm-sans-LICENSE.txt",
    "santashield/static/dm-sans.woff2",
    "santashield/static/fraunces-LICENSE.txt",
    "santashield/static/fraunces.woff2",
    "santashield/static/icons.svg",
    "santashield/static/index.html",
    "santashield/static/lucide-LICENSE.txt",
    "santashield/static/mark.svg",
    "santashield/static/north.svg",
    "santashield/static/style.css",
    "santashield/static/vault.svg",
    "santashield/verify.py",
    "santashield/workshop.py",
    "scripts/budget_drill.py",
    "scripts/campaign_drill.py",
    "scripts/capture.py",
    "scripts/check_campaign.py",
    "scripts/check_grok.py",
    "scripts/check_hosted.py",
    "scripts/check_preview.py",
    "scripts/check_receipts.py",
    "scripts/check_releases.py",
    "scripts/check_tools.py",
    "scripts/check_ui.py",
    "scripts/check_workspace.py",
    "scripts/doctor.py",
    "scripts/evaluate.py",
    "scripts/export_proof.py",
    "scripts/judges.py",
    "scripts/package.py",
    "scripts/portfolio.py",
    "scripts/preview_drill.py",
    "scripts/pull_meta_budgets.py",
    "scripts/rehearse.py",
    "scripts/screens.py",
    "scripts/stage_vercel.py",
    "scripts/verify_launch.py",
    "scripts/verify_release.py",
    "site/app/api/[action]/route.ts",
    "site/app/approve/page.tsx",
    "site/app/auth/Logout.tsx",
    "site/app/auth/callback/route.ts",
    "site/app/auth/logout/route.ts",
    "site/app/auth/session/route.ts",
    "site/app/auth/workos/route.ts",
    "site/app/budget.css",
    "site/app/config/route.ts",
    "site/app/creative/route.ts",
    "site/app/dialogs.css",
    "site/app/example.zip/route.ts",
    "site/app/globals.css",
    "site/app/grok/Grok.tsx",
    "site/app/grok/grok.module.css",
    "site/app/grok/page.tsx",
    "site/app/layout.tsx",
    "site/app/login/login.module.css",
    "site/app/login/page.tsx",
    "site/app/mcp/route.ts",
    "site/app/operator/Inspector.tsx",
    "site/app/operator/operator.css",
    "site/app/operator/page.tsx",
    "site/app/page.tsx",
    "site/app/review/page.tsx",
    "site/app/scenario/page.tsx",
    "site/app/static/[name]/route.ts",
    "site/app/verify/Verify.tsx",
    "site/app/verify/page.tsx",
    "site/app/verify/verify.module.css",
    "site/app/workspace/Controls.tsx",
    "site/app/workspace/Register.tsx",
    "site/app/workspace/Releases.tsx",
    "site/app/workspace/Reports.tsx",
    "site/app/workspace/api/route.ts",
    "site/app/workspace/page.tsx",
    "site/app/workspace/public-key/route.ts",
    "site/app/workspace/releases.module.css",
    "site/app/workspace/workspace.module.css",
    "site/components/Budget.tsx",
    "site/components/Desk.tsx",
    "site/components/DesktopEntry.tsx",
    "site/components/Editor.tsx",
    "site/components/Evidence.tsx",
    "site/components/Files.tsx",
    "site/components/PersonalAgent.tsx",
    "site/components/UseCase.tsx",
    "site/components/personal.module.css",
    "site/components/types.ts",
    "site/components/ui.tsx",
    "site/eslint.config.mjs",
    "site/lib/allocate.ts",
    "site/lib/assets.ts",
    "site/lib/auth.ts",
    "site/lib/bridge.ts",
    "site/lib/browser-session.ts",
    "site/lib/budget-import.ts",
    "site/lib/check-export.ts",
    "site/lib/files.ts",
    "site/lib/grok-tools.ts",
    "site/lib/hosted.ts",
    "site/lib/mcp.ts",
    "site/lib/personal.ts",
    "site/lib/proof.ts",
    "site/lib/receipts.ts",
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
    "site/next.config.ts",
    "site/package-lock.json",
    "site/package.json",
    "site/proxy.ts",
    "site/tests/allocate.test.mjs",
    "site/tests/budget-import.test.mjs",
    "site/tests/check-export.test.mjs",
    "site/tests/grok-tools.test.mjs",
    "site/tests/mcp.test.mjs",
    "site/tests/personal.test.mjs",
    "site/tests/register-api.test.mjs",
    "site/tests/register-engine.test.mjs",
    "site/tests/register-store.test.mjs",
    "site/tests/release-drill.test.mjs",
    "site/tests/release-engine.test.mjs",
    "site/tests/release-proof.test.mjs",
    "site/tests/verify-audit.test.mjs",
    "site/tsconfig.json",
    "site/vercel.json",
    "tests/test_activation.py",
    "tests/test_ad_signer.py",
    "tests/test_app.py",
    "tests/test_aubric.py",
    "tests/test_budget_ledger.py",
    "tests/test_campaign.py",
    "tests/test_check_grok.py",
    "tests/test_clearance.py",
    "tests/test_doctor.py",
    "tests/test_evaluate.py",
    "tests/test_exchange.py",
    "tests/test_hosted.py",
    "tests/test_inbox.py",
    "tests/test_instructions.py",
    "tests/test_launch.py",
    "tests/test_package.py",
    "tests/test_policy.py",
    "tests/test_portfolio.py",
    "tests/test_preview_app.py",
    "tests/test_preview_engine.py",
    "tests/test_proof.py",
    "tests/test_providers.py",
    "tests/test_pull_meta_budgets.py",
    "tests/test_race.py",
    "tests/test_reconcile.py",
    "tests/test_seal.py",
    "tests/test_serve.py",
    "tests/test_site.py",
    "tests/test_stage_vercel.py",
    "tests/test_verify.py",
    "tests/test_verify_release.py",
    "uv.lock",
)

# Fail without printing the match if a credential or active invitation is
# pasted into an approved file. Generated state stays outside FILES.
SENSITIVE = re.compile(
    rb"\b(?:xai-|ops_|opsv_|sk-|vcp_|vercel_blob_rw_)[A-Za-z0-9_.-]{24,}"
    rb"|-----BEGIN [ A-Z]*PRIVATE KEY-----"
    rb"|/approve#[a-f0-9]{64}\.[a-f0-9]{32}\.[A-Za-z0-9_-]{43}"
    rb"""|(?i:\b(?:__Host-santa-workspace|workspace[-_ ](?:access[-_ ])?code))"""
    rb"""['"]?\s*[:=]\s*['"]?[a-f0-9]{64}"""
    rb"|\b(?:SANTA_(?:SESSION_SECRET|BRIDGE_TOKEN|OPERATOR_CODE|OPERATOR_HASH)"
    rb"|VERCEL_TOKEN|XAI_API_KEY|OP_SERVICE_ACCOUNT_TOKEN|WORKOS_API_KEY"
    rb"|META_ACCESS_TOKEN|BLOB_READ_WRITE_TOKEN)"
    rb"""['"]?\s*[:=]\s*['"]?[A-Za-z0-9+/_=.\-]{24,}"""
)


def source(root: Path, name: str) -> bytes:
    path = root
    for part in Path(name).parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"Refusing symlink: {name}")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Expected an unlinked regular file: {name}")
    data = path.read_bytes()
    if SENSITIVE.search(data):
        raise ValueError(f"Possible credential in {name}")
    return data


def package(root: Path) -> Path:
    out = root / "artifacts"
    destination = out / "santashield-source.zip"
    if root.is_symlink() or out.is_symlink() or destination.is_symlink():
        raise ValueError("Refusing symlink in the output path")
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as staging:
        archive = Path(staging) / destination.name
        with ZipFile(archive, "x") as bundle:
            for name in FILES:
                # ZipInfo defaults to a fixed epoch, independent of local mtimes.
                entry = ZipInfo(f"santashield/{name}")
                entry.create_system = 3
                mode = 0o755 if name in {"demo", "preview/run"} else 0o644
                entry.external_attr = (stat.S_IFREG | mode) << 16
                bundle.writestr(entry, source(root, name), ZIP_DEFLATED, compresslevel=9)
        return archive.replace(destination)


if __name__ == "__main__":
    print(package(Path(__file__).absolute().parents[1]))
