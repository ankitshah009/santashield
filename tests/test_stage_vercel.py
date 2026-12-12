"""The hosted replay carries only public assets, a sample manifest and signed audits."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from preview.audit import verify
from preview.engine import DEMO_PIN
from scripts import stage_vercel
from scripts.package import FILES
from scripts.stage_vercel import SAMPLE, STATIC, stage


@pytest.fixture
def project(tmp_path):
    checkout = Path(__file__).absolute().parents[1]
    root = tmp_path / "repo"
    for name in FILES:
        if name.startswith("site/"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
    for name in [*SAMPLE.values(), *("santashield/static/" + file for file in STATIC)]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((checkout / name).read_bytes())
    return root


def test_staging_only_selected_sources_and_verified_public_fixtures(project):
    for name in (
        ".env",
        "site/.env",
        "site/lib/hidden.ts",
        ".local/issuer.seed",
        "site/.npmrc",
        "site/.vercel/project.json",
        "site/register/users.bin",
        "site/app/verify/previous.json",
        "site/app/workspace/client.csv",
        "site/app/workspace/release-record.json",
        "site/lib/release-signing.key",
        "site/tests/fixture.data",
    ):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("private")
    output = stage(project)
    assert output.parent == project / ".local"
    assert {str(f.relative_to(output)) for f in output.rglob("*") if f.is_file()} == (
        {
            name.removeprefix("site/")
            for name in FILES
            if name.startswith("site/") and not name.startswith("site/tests/")
        }
        | {"static-assets/" + name for name in STATIC}
        | {"fixtures/" + name for name in (*SAMPLE, "example.zip", "race.json")}
    )
    with ZipFile(output / "fixtures/example.zip") as sample:
        assert sample.namelist() == list(SAMPLE)
        for name, src in SAMPLE.items():
            assert sample.read(name) == (project / src).read_bytes()
    reports = json.loads((output / "fixtures/race.json").read_bytes())
    assert reports.keys() == {"run", "recover", "revoke", "audit_key"}
    for action, phase in (("run", "interrupted"), ("recover", "recovered"), ("revoke", "revoked")):
        report = reports[action]
        assert verify(report, public_key=reports["audit_key"], approval_key=DEMO_PIN)
        assert report["phase"] == phase
        assert report["pool"] == reports["run"]["pool"]
        assert report["manifest"] == json.loads((project / SAMPLE["manifest.json"]).read_bytes())
        assert report["delivered_cents"] == 400_000 and report["receipts"] == 2


def test_changed_sample_stops_the_stage(project):
    (project / SAMPLE["copy.txt"]).write_text("New text")
    with pytest.raises(ValueError, match="Sample campaign"):
        stage(project)
    assert not list((project / ".local").iterdir())


def test_unsafe_source_or_output_stops_the_stage(project, monkeypatch):
    monkeypatch.setattr(stage_vercel, "FILES", (*FILES, "site/.env"))
    with pytest.raises(ValueError, match="Hidden files"):
        stage(project)
    monkeypatch.setattr(stage_vercel, "FILES", FILES)
    path = project / "site/lib/assets.ts"
    path.unlink()
    path.symlink_to(project / "site/package.json")
    with pytest.raises(ValueError, match="symlink"):
        stage(project)
    (project / ".local").rmdir()
    (project / ".local").symlink_to(project / "site", target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        stage(project)


@pytest.mark.parametrize(
    "name",
    [
        "site/app/grok/Grok.tsx",
        "site/app/grok/grok.module.css",
        "site/app/grok/page.tsx",
        "site/app/login/page.tsx",
        "site/app/mcp/route.ts",
        "site/app/approve/page.tsx",
        "site/app/review/page.tsx",
        "site/app/scenario/page.tsx",
        "site/app/verify/page.tsx",
        "site/app/workspace/public-key/route.ts",
        "site/components/PersonalAgent.tsx",
        "site/components/personal.module.css",
        "site/lib/allocate.ts",
        "site/lib/grok-tools.ts",
        "site/lib/mcp.ts",
        "site/lib/personal.ts",
        "site/lib/register-store.ts",
        "site/lib/release-engine.ts",
        "site/lib/release-proof.ts",
        "site/lib/release-replay.ts",
        "site/lib/verify-audit.ts",
    ],
)
def test_missing_entrypoint_blocks_staging(project, monkeypatch, name):
    monkeypatch.setattr(stage_vercel, "FILES", set(FILES) - {name})
    with pytest.raises(ValueError, match="Incomplete"):
        stage(project)


@pytest.mark.parametrize(
    "name",
    [
        "site/app/workspace/client.csv",
        "site/app/workspace/release-record.json",
        "site/app/verify/previous.json",
        "site/lib/release-signing.key",
        "site/register/state.bin",
    ],
)
def test_deployment_rejects_customer_data_even_on_an_expanded_source_list(
    project, monkeypatch, name
):
    monkeypatch.setattr(stage_vercel, "FILES", (*FILES, name))
    with pytest.raises(ValueError, match="runtime source"):
        stage(project)
