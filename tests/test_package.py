import os
from zipfile import ZipFile

import pytest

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
        ".git/config",
        ".local/ledger.sqlite3",
        ".local/budget/issuer.seed",
        ".local/budget/exchange.sqlite3",
        ".local/budget/ledger.sqlite3",
        "docs/private.md",
        "preview/.env",
        "preview/witness.pem",
        "preview/web/debug.js",
        "preview/proof.json",
        "scripts/private.py",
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
        "preview/web/desk.css",
        "preview/web/desk.js",
        "preview/web/files.js",
        "preview/web/index.html",
        "preview/web/race.css",
        "preview/web/race.js",
        "preview/web/verify.js",
        "preview/web/winter.png",
        "preview/worker.py",
    }
    assert {
        "docs/portfolio.md",
        "scripts/budget_drill.py",
        "scripts/check_preview.py",
        "scripts/check_tools.py",
        "scripts/portfolio.py",
        "scripts/preview_drill.py",
        "tests/test_budget_ledger.py",
        "tests/test_exchange.py",
        "tests/test_instructions.py",
        "tests/test_portfolio.py",
        "tests/test_preview_app.py",
        "tests/test_preview_engine.py",
        "tests/test_proof.py",
        "tests/test_race.py",
        "tests/test_reconcile.py",
        "tests/test_seal.py",
    } <= files


def test_output_is_reproducible(project):
    first = package(project).read_bytes()
    demo = project / "demo"
    demo.chmod(0o700)
    os.utime(demo, (1234567890, 1234567890))
    assert package(project).read_bytes() == first


@pytest.mark.parametrize("name", ["demo", "preview/web", "santashield/static", "artifacts"])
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
        ("preview/web/desk.js", "ops_" + "b" * 40),
        ("preview/web/files.js", "sk-" + "b" * 40),
        ("preview/manifest.json", "-----BEGIN " + "PRIVATE KEY-----"),
    ],
)
def test_possible_credential_rejected_without_echo(project, name, fake):
    (project / name).write_text(fake)
    with pytest.raises(ValueError, match="Possible credential") as error:
        package(project)
    assert fake not in str(error.value)
