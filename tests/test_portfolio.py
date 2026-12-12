"""Real, independently signed local files through the agency CLI."""

import hashlib
import json
import multiprocessing
import os
import shutil
import sqlite3
from contextlib import closing

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from santashield.verify import canonical
from scripts import portfolio

PRIVATE = "sensitive-agency-field"


@pytest.fixture
def batch(tmp_path):
    root = tmp_path / PRIVATE / "portfolio"
    root.mkdir(parents=True)
    key = Ed25519PrivateKey.generate()
    pin = key.public_key().public_bytes_raw().hex()

    def add(name, cents=500_000, evaluation=None, verdict="pass"):
        folder = root / f"{PRIVATE}-{name}"
        folder.mkdir()
        image = b"\x89PNG\r\n\x1a\n" + PRIVATE.encode()
        text = f"{PRIVATE} holiday campaign\r\n".encode()
        settings = {
            "platform": "meta",
            "market": "US",
            "ad_account": PRIVATE,
            "destination": f"https://example.com/{PRIVATE}",
            "evaluation_id": evaluation or folder.name,
            "currency": "USD",
            "budget_cents": cents,
        }
        payload = {
            **settings,
            "kind": "ad-clearance-v1",
            "creative_sha256": hashlib.sha256(image).hexdigest(),
            "copy_sha256": hashlib.sha256(text).hexdigest(),
            "signed_at": "2026-12-12T19:02:00Z",
            "verdict": verdict,
        }
        manifest = {
            "payload": payload,
            "public_key": pin,
            "signature": key.sign(canonical(payload)).hex(),
        }
        (folder / "manifest.json").write_text(json.dumps(manifest))
        (folder / "launch.json").write_text(json.dumps(settings))
        (folder / "creative.png").write_bytes(image)
        (folder / "copy.txt").write_bytes(text)
        return folder

    return root, pin, add


def invoke(capsys, root, pin, expected):
    assert portfolio.main([str(root), "--public-key", pin]) == expected
    logs = capsys.readouterr()
    assert logs.err == ""
    assert PRIVATE not in logs.out and str(root) not in logs.out and pin not in logs.out
    return json.loads(logs.out)


def test_clean_read_only_and_offline(batch, capsys, monkeypatch):
    root, pin, add = batch
    add("beta", 7777)
    add("alpha", 1201)
    (root / "notes.txt").write_text(PRIVATE)

    def snapshot():
        return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    original = snapshot()

    def forbidden(*args, **kwargs):
        pytest.fail("No provider, vault or network access expected.")

    monkeypatch.setenv("SANTASHIELD_ANALYST", "xai")
    monkeypatch.setenv("SANTASHIELD_VAULT", "1password")
    monkeypatch.setattr("socket.socket.connect", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)
    assert invoke(capsys, root, pin, 0) == {
        "total": 2,
        "ready": 2,
        "held": 0,
        "ready_cents": 8978,
        "held_cents": 0,
        "unverified": 0,
        "reused_clearances": 0,
        "reused_evaluations": 0,
        "exports": [
            {"index": 1, "status": "ready", "reasons": []},
            {"index": 2, "status": "ready", "reasons": []},
        ],
    }
    assert snapshot() == original


def test_every_reuse_is_held_even_with_reformat_and_changed_files(batch, capsys):
    root, pin, add = batch
    source = add("a", 100)
    copy = shutil.copytree(source, root / f"{PRIVATE}-b")
    receipt = copy / "manifest.json"
    obj = json.loads(receipt.read_text())
    receipt.write_text(json.dumps(obj, indent=2, sort_keys=True))
    (copy / "copy.txt").write_text("changed")
    add("c", 150, evaluation=source.name)
    add("d", 190)
    result = invoke(capsys, root, pin, 1)
    assert result["ready"] == 1 and result["held"] == 3
    assert result["held_cents"] == 250 and result["ready_cents"] == 190
    assert result["reused_clearances"] == result["reused_evaluations"] == 1
    common = ["reused_clearance", "reused_evaluation_id"]
    assert [item["reasons"] for item in result["exports"]] == [
        common,
        ["changed_copy", *common],
        ["reused_evaluation_id"],
        [],
    ]


def test_unverified_claims_cannot_poison_a_valid_campaign_or_inflate_totals(batch, capsys):
    root, pin, add = batch
    valid = add("one", 12)
    invalid = add("two", 987654)
    path = invalid / "manifest.json"
    obj = json.loads(path.read_text())
    obj["payload"]["evaluation_id"] = valid.name
    path.write_text(json.dumps(obj))
    add("three", 444, verdict="revise")
    result = invoke(capsys, root, pin, 1)
    assert result["unverified"] == result["held"] == 2
    assert result["ready"] == 1 and result["ready_cents"] == 12 and not result["held_cents"]
    assert result["reused_evaluations"] == result["reused_clearances"] == 0
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    foreign = invoke(capsys, root, other, 1)
    assert foreign["unverified"] == 3 and foreign["ready"] == 0


@pytest.mark.parametrize(
    ("target", "reason"),
    [
        ("creative.png", "changed_creative"),
        ("copy.txt", "changed_copy"),
        ("launch.json", "invalid_settings"),
        ("manifest.json", "unverified_approval"),
    ],
)
def test_exact_bytes_and_unambiguous_json(batch, capsys, target, reason):
    root, pin, add = batch
    path = add("a") / target
    if target.endswith(".json"):
        path.write_bytes(b'{"budget_cents":1,"budget_cents":2,' + path.read_bytes()[1:])
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    assert invoke(capsys, root, pin, 1)["exports"][0]["reasons"] == [reason]


@pytest.mark.parametrize("name", portfolio.FIELDS)
def test_all_seven_launch_settings_are_checked(batch, capsys, name):
    root, pin, add = batch
    path = add("a", 1) / "launch.json"
    settings = json.loads(path.read_text())
    settings[name] = True if name == "budget_cents" else f"{PRIVATE}-changed"
    path.write_text(json.dumps(settings))
    result = invoke(capsys, root, pin, 1)
    assert result["exports"][0]["reasons"] == [f"changed_{name}"]
    assert result["held_cents"] == 1


@pytest.mark.parametrize("name", ["manifest.json", "creative.png", "copy.txt", "launch.json"])
@pytest.mark.parametrize("kind", ["missing", "symlink", "hardlink", "pipe"])
def test_missing_or_nonregular_input_always_held(batch, tmp_path, capsys, name, kind):
    root, pin, add = batch
    path = add("one") / name
    outside = path.rename(tmp_path / "outside")
    if kind == "symlink":
        path.symlink_to(outside)
    elif kind == "hardlink":
        path.hardlink_to(outside)
    elif kind == "pipe":
        os.mkfifo(path)
    result = invoke(capsys, root, pin, 1)
    assert result["held"] == 1 and result["ready"] == 0
    assert result["unverified"] == int(name == "manifest.json")


def test_symlink_in_root_or_immediate_subfolder(batch, tmp_path, capsys):
    root, pin, add = batch
    real = add("a")
    alias = tmp_path / "alias"
    alias.symlink_to(root.parent, target_is_directory=True)
    assert invoke(capsys, alias / root.name, pin, 2) == {"error": "invalid_input"}
    (root / "link").symlink_to(real, target_is_directory=True)
    result = invoke(capsys, root, pin, 1)
    assert result["ready"] == 1 and result["unverified"] == 1
    assert not result["reused_clearances"]


def test_invalid_input_is_structured_and_private(batch, capsys):
    root, pin, add = batch
    assert invoke(capsys, root, pin, 2) == {"error": "invalid_input"}
    add("test")
    assert invoke(capsys, root, PRIVATE, 2) == {"error": "invalid_input"}
    assert invoke(capsys, root / PRIVATE, pin, 2) == {"error": "invalid_input"}
    for args in ([str(root)], [str(root), "--public-key", pin, "--" + PRIVATE]):
        assert portfolio.main(args) == 2
        out = capsys.readouterr()
        assert not out.err and json.loads(out.out) == {"error": "invalid_input"}


def claim(root, pin, path, batch_id):
    return portfolio.check_portfolio(root, pin, registry=path, batch_id=batch_id)


def test_durable_claim_retry_and_privacy(batch, tmp_path, capsys):
    root, pin, add = batch
    folder = add("a")
    add("b", 1200)
    registry = tmp_path / "claims.sqlite3"
    batch_id = "confidential upload 2026-12"
    command = [str(root), "--public-key", pin, "--registry", str(registry), "--batch-id", batch_id]
    for expected in ("claimed", "replayed"):
        assert portfolio.main(command) == 0
        out = capsys.readouterr()
        assert not out.err and PRIVATE not in out.out and batch_id not in out.out
        report = json.loads(out.out)
        assert report["claim"] == expected and report["ready"] == report["total"] == 2
    signature = json.loads((folder / "manifest.json").read_bytes())["signature"]
    with closing(sqlite3.connect(registry)) as db:
        batches = db.execute("SELECT * FROM portfolio_batches").fetchall()
        claims = db.execute("SELECT * FROM portfolio_claims").fetchall()
        assert len(batches) == 1 and len(claims) == 2
        assert all(type(v) is bytes and len(v) == 32 for row in batches + claims for v in row)
    raw = registry.read_bytes()
    for value in (PRIVATE, signature, pin, batch_id, str(folder)):
        assert value.encode() not in raw
    assert portfolio.main([*command[:-1], "new upload"]) == 1
    refused = json.loads(capsys.readouterr().out)
    assert refused["claim"] == "held" and refused["held"] == 2
    assert all(r["reasons"] == ["claimed_clearance"] for r in refused["exports"])
    # The default command neither consults nor edits an existing registry.
    assert invoke(capsys, root, pin, 0)["ready"] == 2
    assert raw == registry.read_bytes()


def test_held_batch_cannot_consume_unused_approvals_or_batch_ids(batch, tmp_path):
    root, pin, add = batch
    registry = tmp_path / "claims.sqlite3"
    old = add("original", 125)
    assert claim(root, pin, registry, "first")["claim"] == "claimed"
    add("fresh", 100)
    report = claim(root, pin, registry, "other")
    assert report["claim"] == "held" and report["held"] == 2
    assert report["held_cents"] == 225 and report["ready_cents"] == 0
    assert [r["reasons"] for r in report["exports"]] == [["batch_held"], ["claimed_clearance"]]
    old.rename(tmp_path / "prior")
    assert claim(root, pin, registry, "other")["claim"] == "claimed"


def test_local_failure_and_in_batch_duplicates_claim_nothing(batch, tmp_path):
    root, pin, add = batch
    registry = tmp_path / "claims.sqlite3"
    first = add("a")
    copy = add("b") / "copy.txt"
    original = copy.read_bytes()
    copy.write_bytes(original + b"!")
    assert claim(root, pin, registry, "job")["held"] == 2
    assert not registry.exists()
    copy.write_bytes(original)
    duplicate = shutil.copytree(first, root / "duplicate")
    assert claim(root, pin, registry, "job")["held"] == 3
    assert not registry.exists()
    duplicate.rename(tmp_path / "duplicate")
    assert claim(root, pin, registry, "job")["ready"] == 2


@pytest.mark.parametrize("filename", ["manifest.json", "launch.json", "copy.txt", "creative.png"])
def test_same_id_requires_exact_verified_file_bytes(batch, tmp_path, filename):
    root, pin, add = batch
    registry = tmp_path / "claims.sqlite3"
    folder = add("one")
    assert claim(root, pin, registry, "attempt")["claim"] == "claimed"
    path = folder / filename
    before = path.read_bytes()
    path.write_bytes(before + b"\n")
    changed = claim(root, pin, registry, "attempt")
    assert changed["claim"] == "held" and changed["held"] == 1
    if filename.endswith(".json"):
        assert changed["exports"][0]["reasons"] == ["batch_id_conflict"]
    path.write_bytes(before)
    folder.rename(root / "renamed")
    assert claim(root, pin, registry, "attempt")["claim"] == "replayed"


def test_resigned_evaluation_is_scoped_to_reviewer_but_batch_id_is_global(batch, tmp_path):
    root, pin, add = batch
    registry = tmp_path / "registry.sqlite3"
    original = add("one", 100, evaluation=PRIVATE)
    assert claim(root, pin, registry, "first")["claim"] == "claimed"
    original.rename(tmp_path / "old")
    renewed = add("other", 200, evaluation=PRIVATE)
    held = claim(root, pin, registry, "second")
    assert held["claim"] == "held" and held["exports"][0]["reasons"] == ["claimed_evaluation_id"]
    key = Ed25519PrivateKey.generate()
    new_pin = key.public_key().public_bytes_raw().hex()
    receipt = renewed / "manifest.json"
    data = json.loads(receipt.read_text())
    data.update(public_key=new_pin, signature=key.sign(canonical(data["payload"])).hex())
    receipt.write_text(json.dumps(data))
    assert claim(root, new_pin, registry, "first")["claim"] == "held"
    assert claim(root, new_pin, registry, "second")["claim"] == "claimed"


def test_pair_required_and_registry_errors_are_redacted(batch, tmp_path, capsys):
    root, pin, add = batch
    add("a")
    registry = tmp_path / "registry.sqlite3"
    bad = tmp_path / "unrelated"
    bad.write_text(PRIVATE)
    link = tmp_path / "alias"
    link.symlink_to(bad)
    command = [str(root), "--public-key", pin]
    for flags in (
        ["--batch-id", PRIVATE],
        ["--registry", str(registry)],
        ["--registry", str(registry), "--batch-id", "   "],
        ["--registry", str(bad), "--batch-id", PRIVATE],
        ["--registry", str(link), "--batch-id", PRIVATE],
    ):
        assert portfolio.main(command + flags) == 2
        out = capsys.readouterr()
        assert not out.err and json.loads(out.out) == {"error": "invalid_input"}
    assert not registry.exists() and bad.read_text() == PRIVATE


def test_mid_transaction_write_failure_rolls_back_batch_and_claims(batch, tmp_path):
    root, pin, add = batch
    registry = tmp_path / "claims.sqlite3"
    prior = add("old")
    assert claim(root, pin, registry, "first")["claim"] == "claimed"
    prior.rename(tmp_path / "old")
    add("new one")
    add("new two")
    with closing(sqlite3.connect(registry, autocommit=True)) as db:
        db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON portfolio_claims
            WHEN (SELECT count(*) FROM portfolio_claims) = 2
            BEGIN SELECT RAISE(ABORT, 'test interruption'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            claim(root, pin, registry, "second")
        for table in ("portfolio_batches", "portfolio_claims"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
        db.execute("DROP TRIGGER fail_second")
    assert claim(root, pin, registry, "second")["claim"] == "claimed"


def _compete(root, pin, registry, batch_id, gate):
    gate.wait(timeout=20)
    result = claim(root, pin, registry, batch_id)
    raise SystemExit({"claimed": 0, "held": 17, "replayed": 19}[result["claim"]])


@pytest.mark.parametrize("same_id", [False, True])
def test_two_processes_can_only_claim_once(batch, tmp_path, same_id):
    root, pin, add = batch
    registry = tmp_path / "claims.sqlite3"
    add("one")
    add("two")
    spawn = multiprocessing.get_context("spawn")
    gate = spawn.Barrier(2)
    children = [
        spawn.Process(target=_compete, args=(root, pin, registry, name, gate))
        for name in ("A", "A" if same_id else "B")
    ]
    for child in children:
        child.start()
    try:
        for child in children:
            child.join(timeout=30)
            assert not child.is_alive()
        assert sorted(p.exitcode for p in children) == [0, 19 if same_id else 17]
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join(timeout=5)
            child.close()
    assert claim(root, pin, registry, "third")["held"] == 2
