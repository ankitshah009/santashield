"""No real op, npm, Node, provider, or network operations in these launcher tests."""

import asyncio
import os
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastapi.testclient import TestClient

from preview import app, serve
from santashield import providers
from scripts import doctor

PRIVATE = "fake-private-value"
HEADERS = {"X-SantaShield": "preview", "Origin": "http://testserver"}


@pytest.fixture(autouse=True)
def sandbox(monkeypatch):
    monkeypatch.setattr(
        os,
        "environ",
        {
            "XAI_API_KEY": PRIVATE,
            "OP_SERVICE_ACCOUNT_TOKEN": PRIVATE,
            "AUBRIC_API_KEY": PRIVATE,
            "NEXT_PUBLIC_SECRET": PRIVATE,
            "NODE_OPTIONS": PRIVATE,
        },
    )
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=AssertionError("Unexpected process")))
    cli = Mock(side_effect=AssertionError("Unexpected CLI"))
    monkeypatch.setattr(subprocess, "run", cli)
    return cli


@pytest.mark.parametrize(
    ("args", "grok", "vault"),
    [
        ([], True, True),
        (["live"], True, True),
        (["offline"], False, False),
        (["xai", "local"], True, False),
        (["xai", "1password"], True, True),
    ],
)
def test_provider_modes(args, grok, vault, sandbox):
    assert serve.configure(args) == 8130
    assert serve.instructions.available() == grok
    assert (os.environ["PREVIEW_SEAL"] == "1") == vault
    assert (os.environ["SANTASHIELD_VAULT"] == "1password") == vault
    if vault:
        assert os.environ["SANTASHIELD_OP_REF"] == "op://SantaShield/Orders/password"
        assert os.environ["SANTASHIELD_CLOSEOUT_REF"] == "op://SantaShield/Closeout/password"
    else:
        with TestClient(app.create_app(), headers=HEADERS) as client:
            config = client.get("/config").json()
            assert config["grok"] == grok and not config["sealing"]
            assert client.post("/api/connect", json={}).json() == {"vault_status": "disabled"}
    sandbox.assert_not_called()


def test_configuration_refuses_silent_provider_changes():
    with pytest.raises(SystemExit):
        serve.configure(["mistyped"])
    os.environ.update(
        PORT="8131",
        SANTASHIELD_OP_REF="op://Test/Operator/key",
        SANTASHIELD_CLOSEOUT_REF="op://Test/Finance/key",
    )
    assert serve.configure([]) == 8131
    assert os.environ["SANTASHIELD_OP_REF"] == "op://Test/Operator/key"
    assert os.environ["SANTASHIELD_CLOSEOUT_REF"] == "op://Test/Finance/key"
    os.environ["SANTASHIELD_CLOSEOUT_REF"] = os.environ["SANTASHIELD_OP_REF"]
    with pytest.raises(SystemExit, match="different"):
        serve.configure([])
    os.environ["XAI_API_KEY"] = ""
    with pytest.raises(SystemExit, match="XAI_API_KEY"):
        serve.configure(["xai", "local"])
    for value in ("0", "-1", "65536", "8080/other", "١٢"):
        os.environ["PORT"] = value
        with pytest.raises(SystemExit, match="PORT"):
            serve.configure(["offline"])


def test_private_bridge_required_before_every_route():
    serve.configure(["offline"])
    os.environ["SANTA_BRIDGE_TOKEN"] = PRIVATE
    with TestClient(app.create_app(), headers=HEADERS) as client:
        for path in ("/config", "/creative", "/example.zip", "/missing"):
            assert client.get(path).status_code == 403
            assert client.get(path, headers={"X-Santa-Bridge": "wrong"}).status_code == 403
            duplicate = [("X-Santa-Bridge", PRIVATE)] * 2
            assert client.get(path, headers=duplicate).status_code == 403
        assert client.post("/api/start", json={}).status_code == 403
        client.headers["X-Santa-Bridge"] = PRIVATE
        config = client.get("/config")
        assert config.status_code == 200 and PRIVATE not in config.text
        assert client.post("/api/start", json={}).status_code == 200
        assert (
            client.post("/api/start", json={}, headers={"Origin": "http://bad"}).status_code == 403
        )


def test_passive_cache_and_explicit_connection_never_read_fields(sandbox, monkeypatch):
    serve.configure([])
    os.environ["SANTA_BRIDGE_TOKEN"] = PRIVATE
    passive = subprocess.CompletedProcess([], 0, stdout=b'[{"email":"fake-private-value"}]')
    sandbox.side_effect = [
        passive,
        subprocess.CompletedProcess([], 1),
        subprocess.CompletedProcess([], 0),
        passive,
    ]
    clock = Mock(return_value=100)
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=clock))
    headers = HEADERS | {"X-Santa-Bridge": PRIVATE}
    with TestClient(app.create_app(), headers=headers) as client:
        for _ in range(2):
            response = client.get("/config")
            assert response.json()["vault_status"] == "configured" and PRIVATE not in response.text
        assert client.post("/api/connect", json={"reference": PRIVATE}).status_code == 422
        assert sandbox.call_count == 1
        assert client.post("/api/connect", json={}).json() == {"vault_status": "needs_unlock"}
        assert client.get("/config").json()["vault_status"] == "needs_unlock"
        assert client.post("/api/connect", json={}).json() == {"vault_status": "configured"}
        clock.return_value += 31
        assert client.get("/config").json()["vault_status"] == "configured"
    assert sandbox.call_count == 4
    for i, call in enumerate(sandbox.call_args_list):
        active = i in (1, 2)
        assert call.args[0] == (
            ["op", "whoami"]
            if active
            else ["op", "account", "list", "--format=json", "--cache=false"]
        )
        options = call.kwargs
        assert options["stdin"] == options["stderr"] == subprocess.DEVNULL
        assert options["stdout"] == (subprocess.DEVNULL if active else subprocess.PIPE)
        assert options["timeout"] <= (12 if active else 2)
        assert ("OP_SERVICE_ACCOUNT_TOKEN" in options["env"]) is active
        assert not ({"SANTA_BRIDGE_TOKEN", "XAI_API_KEY", "AUBRIC_API_KEY"} & options["env"].keys())


@pytest.mark.parametrize(
    ("platform", "override", "expected"),
    [
        ("darwin", {}, "true"),
        ("darwin", {"OP_BIOMETRIC_UNLOCK_ENABLED": "false"}, "false"),
        ("darwin", {"OP_SERVICE_ACCOUNT_TOKEN": PRIVATE}, None),
        ("darwin", {"OP_CONNECT_TOKEN": PRIVATE}, None),
        ("darwin", {"OP_SESSION_demo": PRIVATE}, None),
        ("linux", {}, None),
        ("linux", {"OP_BIOMETRIC_UNLOCK_ENABLED": "true"}, "true"),
    ],
)
def test_desktop_account_selection_matches_across_all_cli_operations(
    platform, override, expected, sandbox, monkeypatch
):
    monkeypatch.setattr(providers, "sys", SimpleNamespace(platform=platform))
    os.environ.pop("OP_SERVICE_ACCOUNT_TOKEN")
    os.environ.update(override)
    serve.configure([])
    biometric = "OP_BIOMETRIC_UNLOCK_ENABLED"
    accounts = subprocess.CompletedProcess([], 0, stdout=b'[{"name":"test"}]')
    sandbox.side_effect = [
        accounts,
        accounts,
        subprocess.CompletedProcess([], 0),
        subprocess.CompletedProcess([], 0, stdout=b"a" * 40),
    ]
    assert doctor.account_count("op") == 1
    assert app._vault_probe(connect=False) == "configured"
    assert app._vault_probe(connect=True) == "configured"
    providers.Providers().sign(b"fictional order")
    assert [call.args[0][1] for call in sandbox.call_args_list] == [
        "account",
        "account",
        "signin" if expected == "true" else "whoami",
        "read",
    ]
    explicit = sandbox.call_args_list[2].kwargs
    assert explicit["stdin"] == explicit["stdout"] == explicit["stderr"] == subprocess.DEVNULL
    assert explicit["timeout"] == (24 if expected == "true" else 12)
    assert sandbox.call_args_list[3].kwargs["timeout"] == 24
    for index, call in enumerate(sandbox.call_args_list):
        env = call.kwargs["env"]
        assert env.get(biometric) == expected
        assert "XAI_API_KEY" not in env
        if index < 2:
            assert PRIVATE not in env.values()
        else:
            assert override.items() <= env.items()
    assert os.getenv(biometric) == override.get(biometric)
    assert biometric not in serve.node_env()


@pytest.mark.parametrize(
    "credential",
    [
        "OP_SERVICE_ACCOUNT_TOKEN",
        "OP_CONNECT_TOKEN",
        "OP_CONNECT_HOST",
        "OP_SESSION_demo",
        "OP_SESSION",
    ],
)
def test_explicit_desktop_flag_does_not_override_other_auth(credential, sandbox):
    os.environ.pop("OP_SERVICE_ACCOUNT_TOKEN")
    os.environ.update({"OP_BIOMETRIC_UNLOCK_ENABLED": "true", credential: PRIVATE})
    sandbox.side_effect = [subprocess.CompletedProcess([], 0)]
    assert app._vault_probe(connect=True) == "configured"
    assert sandbox.call_args.args[0] == ["op", "whoami"]
    assert sandbox.call_args.kwargs["stdout"] == subprocess.DEVNULL


def test_connect_desktop_prompt_timeout_stays_locked(sandbox):
    os.environ.pop("OP_SERVICE_ACCOUNT_TOKEN")
    os.environ["OP_BIOMETRIC_UNLOCK_ENABLED"] = "true"
    serve.configure([])
    sandbox.side_effect = [subprocess.TimeoutExpired(PRIVATE, 24)]
    with TestClient(app.create_app(), headers=HEADERS) as client:
        assert client.post("/api/connect", json={}).json() == {"vault_status": "needs_unlock"}
        assert client.get("/config").json()["vault_status"] == "needs_unlock"
    assert sandbox.call_count == 1
    assert sandbox.call_args.args[0] == ["op", "signin"]
    assert sandbox.call_args.kwargs["timeout"] == 24


@pytest.mark.parametrize(
    ("result", "status"),
    [
        (FileNotFoundError(PRIVATE), "unavailable"),
        (subprocess.TimeoutExpired(PRIVATE, 2), "unavailable"),
        (subprocess.CompletedProcess([], 0, stdout=b"[]"), "needs_unlock"),
        (subprocess.CompletedProcess([], 0, stdout=b"[false]"), "unavailable"),
        (subprocess.CompletedProcess([], 0, stdout=PRIVATE.encode()), "unavailable"),
        (subprocess.CompletedProcess([], 1, stdout=PRIVATE.encode()), "needs_unlock"),
    ],
)
def test_probe_errors_are_redacted_and_never_enable_local_mode(sandbox, result, status):
    serve.configure([])
    sandbox.side_effect = [result, subprocess.TimeoutExpired(PRIVATE, 12)]
    with TestClient(app.create_app(), headers=HEADERS) as client:
        config = client.get("/config")
        assert config.json()["sealing"] and config.json()["vault_status"] == status
        assert PRIVATE not in config.text
        response = client.post("/api/connect", json={})
        assert response.json() == {"vault_status": "needs_unlock"}


def test_prepare_builds_missing_and_stale_inputs_only(tmp_path, sandbox):
    def write(name, mtime):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
        os.utime(target, (mtime, mtime))

    sandbox.side_effect = None
    os.environ["SANTA_BRIDGE_TOKEN"] = PRIVATE
    write("package.json", 1)
    write("package-lock.json", 1)
    serve.prepare(tmp_path)
    assert [call.args[0][:2] for call in sandbox.call_args_list] == [["npm", "ci"], ["npm", "run"]]
    for call in sandbox.call_args_list:
        assert call.kwargs["check"] and call.kwargs["cwd"] == tmp_path
        assert PRIVATE not in call.kwargs["env"].values()
    sandbox.reset_mock()
    for name in (serve.NEXT, "node_modules/typescript/bin/tsc", "node_modules/.package-lock.json"):
        write(name, 2)
    write("components/Editor.tsx", 3)
    os.utime(tmp_path / "components", (3, 3))
    write(".next/BUILD_ID", 4)
    serve.prepare(tmp_path)
    sandbox.assert_not_called()
    write("components/Editor.tsx", 5)
    serve.prepare(tmp_path)
    assert sandbox.call_count == 1 and sandbox.call_args.args[0] == ["npm", "run", "build"]
    sandbox.reset_mock()
    write("package-lock.json", 6)
    serve.prepare(tmp_path)
    assert sandbox.call_count == 2


@pytest.mark.parametrize("failure", ["ui", "backend"])
def test_loopback_startup_and_exit_watchdog(monkeypatch, failure):
    serve.configure([])
    listener = MagicMock()
    listener.__enter__.return_value = listener
    listener.getsockname.return_value = ("127.0.0.1", 50123)
    monkeypatch.setattr(
        serve,
        "socket",
        SimpleNamespace(socket=Mock(return_value=listener), AF_INET=1, SOCK_STREAM=2),
    )
    child = Mock()
    child.returncode = 7 if failure == "ui" else None
    child.poll.return_value = child.returncode
    child.wait.side_effect = [subprocess.TimeoutExpired("node", 5), 0]
    spawn = Mock(return_value=child)
    monkeypatch.setattr(subprocess, "Popen", spawn)
    server = Mock(should_exit=False)

    def run(*, sockets):
        assert sockets == [listener]
        asyncio.run(factory.call_args.args[0].callback_notify())
        assert server.should_exit == (failure == "ui")

    server.run.side_effect = run
    factory = Mock(return_value=server)
    monkeypatch.setattr(serve.uvicorn, "Server", factory)
    assert serve.serve(8131) == (7 if failure == "ui" else 1)
    listener.bind.assert_called_once_with(("127.0.0.1", 0))
    assert spawn.call_args.args[0] == [
        "node",
        serve.NEXT,
        "start",
        "--hostname",
        "127.0.0.1",
        "--port",
        "8131",
    ]
    opts = spawn.call_args.kwargs
    assert opts["cwd"] == serve.SITE
    env = opts["env"]
    assert env["NODE_ENV"] == "production" and env["SANTA_API_PORT"] == "50123"
    assert env["SANTA_BRIDGE_TOKEN"] == os.environ["SANTA_BRIDGE_TOKEN"]
    assert len(env["SANTA_BRIDGE_TOKEN"]) == 64 and PRIVATE not in env.values()
    assert env["SANTA_BRIDGE_TOKEN"] not in str(spawn.call_args.args)
    if failure == "backend":
        child.terminate.assert_called_once()
        child.kill.assert_called_once()
    else:
        child.terminate.assert_not_called()
