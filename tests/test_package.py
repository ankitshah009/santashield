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
        "docs/private.md",
        "scripts/private.py",
        "santashield/static/debug.js",
        "artifacts/receipt.json",
    ):
        path = project / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("never bundle")
    archive = package(project)
    assert archive == project / "artifacts/santashield-source.zip"
    with ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        assert bundle.namelist() == [f"santashield/{name}" for name in FILES]
        for entry in bundle.infolist():
            mode = entry.external_attr >> 16
            assert mode == (0o100755 if entry.filename == "santashield/demo" else 0o100644)
            assert b"never bundle" not in bundle.read(entry)


def test_output_is_reproducible(project):
    first = package(project).read_bytes()
    demo = project / "demo"
    demo.chmod(0o700)
    os.utime(demo, (1234567890, 1234567890))
    assert package(project).read_bytes() == first


@pytest.mark.parametrize("name", ["demo", "santashield/static", "artifacts"])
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


def test_possible_token_rejected_without_echo(project):
    fake = "xai-" + "a" * 40
    (project / "README.md").write_text(fake)
    with pytest.raises(ValueError, match="Possible credential") as error:
        package(project)
    assert fake not in str(error.value)
