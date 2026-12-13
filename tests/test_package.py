import os
from pathlib import Path
from zipfile import ZipFile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from preview import activation
from preview.engine import DEMO_PIN, Engine
from santashield.verify import canonical
from scripts.judges import INPUTS, PAGE, _check_source, build
from scripts.package import FILES, package


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "work"
    for name in FILES:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(f"source: {name}")
    return root


def test_only_reviewed_files_and_normalized_permissions(project):
    for name in (
        ".env",
        ".env.local",
        ".github/workflows/private.yml",
        ".git/config",
        ".local/ledger.sqlite3",
        ".local/budget/issuer.seed",
        ".local/budget/exchange.sqlite3",
        ".local/budget/ledger.sqlite3",
        "docs/private.md",
        "exports/current.csv",
        "exports/release-proof.json",
        ".local/register/record.bin",
        "preview/.env",
        "preview/witness.pem",
        "preview/web/index.html",
        "preview/proof.json",
        "scripts/private.py",
        "site/.env.local",
        "site/.vercel/.env.production.local",
        "site/.vercel/project.json",
        "site/fixtures/race.json",
        "site/fixtures/copy.txt",
        "site/static-assets/icons.svg",
        "site/.npmrc",
        "site/tests/private.test.mjs",
        "site/exports/meta.csv",
        "site/app/verify/previous.json",
        "site/app/workspace/release-record.json",
        "site/lib/release-signing.key",
        "site/current.csv",
        "site/.next/server/app/page.js",
        "site/node_modules/debug/index.js",
        "site/next-env.d.ts",
        "site/tsconfig.tsbuildinfo",
        "site/app/api/internal/route.ts",
        "site/lib/private.ts",
        "santashield/static/debug.js",
        "artifacts/receipt.json",
        "artifacts/publisher-drill.md",
    ):
        path = project / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("never bundle")
    archive = package(project)
    assert archive == project / "artifacts/santashield-source.zip"
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert bundle.namelist() == [f"santashield/{name}" for name in FILES]
        assert len(bundle.namelist()) == len(set(FILES))
        for entry in bundle.infolist():
            mode = entry.external_attr >> 16
            executable = entry.filename in {"santashield/demo", "santashield/preview/run"}
            assert mode == (0o100755 if executable else 0o100644)
            assert b"never bundle" not in bundle.read(entry)


def test_preview_includes_the_reviewed_app_drill_and_tests(project):
    with ZipFile(package(project)) as bundle:
        files = {name.removeprefix("santashield/") for name in bundle.namelist()}
    assert {name for name in files if name.startswith("preview/")} == {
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
    }
    assert {name for name in files if name.startswith("site/")} == {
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
    }
    assert {
        ".github/workflows/verify.yml",
        "docs/architecture.md",
        "docs/architecture.svg",
        "docs/grok-bot.jpg",
        "docs/grok-bot.md",
        "docs/landing.jpg",
        "docs/pilot.md",
        "docs/portfolio.md",
        "docs/preview.jpg",
        "docs/releases.jpg",
        "docs/workspace.jpg",
        "scripts/budget_drill.py",
        "scripts/check_grok.py",
        "scripts/check_hosted.py",
        "scripts/check_preview.py",
        "scripts/check_receipts.py",
        "scripts/check_releases.py",
        "scripts/check_tools.py",
        "scripts/check_workspace.py",
        "scripts/portfolio.py",
        "scripts/preview_drill.py",
        "scripts/pull_meta_budgets.py",
        "scripts/stage_vercel.py",
        "scripts/verify_release.py",
        "tests/test_activation.py",
        "tests/test_budget_ledger.py",
        "tests/test_check_grok.py",
        "tests/test_exchange.py",
        "tests/test_hosted.py",
        "tests/test_instructions.py",
        "tests/test_portfolio.py",
        "tests/test_preview_app.py",
        "tests/test_preview_engine.py",
        "tests/test_proof.py",
        "tests/test_pull_meta_budgets.py",
        "tests/test_race.py",
        "tests/test_reconcile.py",
        "tests/test_seal.py",
        "tests/test_serve.py",
        "tests/test_site.py",
        "tests/test_stage_vercel.py",
        "tests/test_verify_release.py",
    } <= files


def test_judges_get_the_offline_command_and_only_reviewed_sources(project):
    assert "./preview/run offline" in PAGE
    archive = package(project)
    _check_source(archive.read_bytes())
    with ZipFile(archive, "a") as bundle:
        bundle.writestr("santashield/site/.next/debug.js", "unreviewed")
    with pytest.raises(ValueError, match="Rebuild"):
        _check_source(archive.read_bytes())


def test_judges_reject_an_older_archive_with_the_same_filenames(project):
    archived = package(project).read_bytes()
    _check_source(archived, root=project)
    (project / "site/lib/auth.ts").write_text("changed after packaging")
    with pytest.raises(ValueError, match="stale"):
        _check_source(archived, root=project)


def test_judge_receipt_is_opt_in_and_pinned_to_the_recorded_sample(project):
    class Signer:
        vault_live = True
        key = Ed25519PrivateKey.generate()
        public_key = key.public_key().public_bytes_raw().hex()

        def sign(self, data):
            return self.key.sign(data).hex()

    engine = Engine()
    try:
        start = engine.start()
        ready = engine.act(start["session_id"], 1, "restore")
        receipt = activation.issue(ready, provider=Signer(), approval_key=DEMO_PIN)
    finally:
        engine.close()
    manifest = Path(__file__).resolve().parents[1] / "preview/manifest.json"
    (project / "preview/manifest.json").write_bytes(manifest.read_bytes())
    package(project)
    for name in INPUTS.values():
        path = project / "artifacts" / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("1\n00:00:00,000 --> 00:00:02,000\nTest caption")
    recorded = project / "artifacts/youtube/activation.json"
    recorded.write_bytes(canonical(receipt))
    with ZipFile(build(project)) as bundle:
        assert "SantaShield/activation.json" not in bundle.namelist()
        assert b"activation.json" not in bundle.read("SantaShield/START-HERE.html")
        assert b"In the campaign clip" not in bundle.read("SantaShield/START-HERE.html")
    with ZipFile(build(project, activation_key=Signer.public_key)) as bundle:
        assert bundle.read("SantaShield/activation.json") == recorded.read_bytes()
        html = bundle.read("SantaShield/START-HERE.html")
        assert Signer.public_key.encode() in html and DEMO_PIN.encode() in html
        assert b"preview.activation activation.json" in html
        assert b"In the campaign clip" in html and b"__SIGNING_SCOPE__" not in html

    with pytest.raises(ValueError, match="verified activation"):
        build(project, activation_key="0" * 64)
    recorded.write_bytes(canonical(receipt | {"extra": "private"}))
    with pytest.raises(ValueError, match="verified activation"):
        build(project, activation_key=Signer.public_key)
    recorded.write_bytes(b'{"unexpected": 2, "unexpected": 3}')
    with pytest.raises(ValueError, match="verified activation"):
        build(project, activation_key=Signer.public_key)


def test_output_is_reproducible(project):
    first = package(project).read_bytes()
    demo = project / "demo"
    demo.chmod(0o700)
    os.utime(demo, (1234567890, 1234567890))
    assert package(project).read_bytes() == first


@pytest.mark.parametrize(
    "name",
    [
        "demo",
        ".github/workflows",
        "site/app/api",
        "site/package-lock.json",
        "santashield/static",
        "artifacts",
    ],
)
def test_rejects_links_in_source_and_output(project, name):
    path = project / name
    target = project / "other"
    if path.exists():
        path.rename(target)
    path.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        package(project)


def test_missing_source_preserves_previous_archive(project):
    archive = package(project)
    contents = archive.read_bytes()
    (project / "docs/event.md").rename(project / "untracked.md")
    with pytest.raises(FileNotFoundError):
        package(project)
    assert archive.read_bytes() == contents


@pytest.mark.parametrize(
    ("name", "fake"),
    [
        ("README.md", "xai-" + "a" * 40),
        ("site/components/Desk.tsx", "ops_" + "b" * 40),
        ("site/lib/files.ts", "sk-" + "b" * 40),
        ("site/lib/auth.ts", "SANTA_SESSION_SECRET = '" + "c" * 64 + "'"),
        ("site/app/auth/session/route.ts", '"SANTA_OPERATOR_CODE": "' + "d" * 48 + '"'),
        ("site/next.config.ts", "VERCEL_TOKEN=" + "e" * 32),
        ("site/lib/register-store.ts", "vercel_blob_" + "rw_" + "b" * 44),
        ("scripts/pull_meta_budgets.py", "META_ACCESS_TOKEN=" + "m" * 55),
        ("docs/pilot.md", 'BLOB_READ_WRITE_TOKEN="' + "b" * 40 + '"'),
        ("docs/pilot.md", "Workspace access code: " + "f" * 64),
        ("site/tests/register-api.test.mjs", "__Host-santa-workspace=" + "4" * 64),
        ("README.md", "/approve#" + "0" * 64 + "." + "1" * 32 + "." + "X" * 43),
        ("preview/manifest.json", "-----BEGIN " + "PRIVATE KEY-----"),
    ],
)
def test_possible_credential_rejected_without_echo(project, name, fake):
    (project / name).write_text(fake)
    with pytest.raises(ValueError, match="Possible credential") as error:
        package(project)
    assert fake not in str(error.value)
