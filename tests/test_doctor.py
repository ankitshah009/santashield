import json
import subprocess
from unittest.mock import Mock, call

import pytest

from scripts import doctor


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    # No test can inspect a real dotenv file, contact a local app or run the CLI.
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("OP_SERVICE_ACCOUNT_TOKEN", raising=False)
    monkeypatch.delenv("OP_BIOMETRIC_UNLOCK_ENABLED", raising=False)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/mock/{name}")
    monkeypatch.setattr(
        doctor, "HTTPConnection", Mock(side_effect=AssertionError("unexpected GET"))
    )
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("unexpected command")))


def test_import_failure_and_missing_cli_give_setup_advice_without_raw_errors(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "demo_status", lambda port: "unreachable")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: name if name == "uv" else None)
    monkeypatch.setattr(doctor.importlib, "import_module", Mock(side_effect=ImportError("private")))
    assert doctor.main() == 1
    output = capsys.readouterr().out
    assert "uv sync --python 3.14 --frozen" in output
    assert "Install 1Password CLI" in output
    assert "private" not in output


def test_dotenv_shape_and_environment_precedence(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    assert "absent" in doctor.key_status(path)
    key = "xai-" + "synthetic" * 5
    path.write_text(f"XAI_API_KEY='{key}'\n")
    status = doctor.key_status(path)
    assert "plausible in .env" in status and key not in status
    monkeypatch.setenv("XAI_API_KEY", "private-placeholder")
    status = doctor.key_status(path)
    assert "check XAI_API_KEY in environment" in status and "private-placeholder" not in status


def test_dotenv_interpolation_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("OTHER", "xai-" + "synthetic" * 5)
    path = tmp_path / ".env"
    path.write_text("XAI_API_KEY=${OTHER}\n")
    assert "check XAI_API_KEY in .env" in doctor.key_status(path)


def test_count_only_local_account_check_and_no_secret_in_output(monkeypatch, capsys):
    monkeypatch.setenv("XAI_API_KEY", "xai-" + "private" * 5)
    monkeypatch.setenv("OP_SERVICE_ACCOUNT_TOKEN", "private-service")
    monkeypatch.setenv("OP_SESSION_demo", "private-session")
    accounts = [{"email": "private@example.org"}, {"id": "private-uuid"}]
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(accounts)))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(doctor.importlib, "import_module", Mock())
    monkeypatch.setattr(doctor, "demo_status", Mock(return_value="unreachable"))
    assert doctor.main() == 0
    output = capsys.readouterr().out
    assert "Local accounts 2" in output and "token present, unchecked" in output
    assert "private" not in output and "./demo xai" in output
    assert run.call_count == 1
    assert run.call_args.args == (
        ["/mock/op", "account", "list", "--format=json", "--cache=false"],
    )
    options = run.call_args.kwargs
    assert not options.get("shell") and options["check"] and options["timeout"] <= 3
    assert options["stdin"] == options["stderr"] == subprocess.DEVNULL
    assert options["stdout"] == subprocess.PIPE
    # macOS temp projects often have /private/tmp on PATH. Check the actual
    # credential values and allowed names instead of matching a path segment.
    assert set(options["env"]) <= {"HOME", "PATH", "USER", "XDG_CONFIG_HOME", "OP_CONFIG_DIR"}
    for secret in ("xai-" + "private" * 5, "private-service", "private-session"):
        assert all(secret not in value for value in options["env"].values())
    assert doctor.demo_status.call_args_list == [call(port) for port in range(8125, 8129)]


@pytest.mark.parametrize(
    "result,count",
    [
        (subprocess.CompletedProcess([], 0, stdout=b"[]"), "0"),
        (subprocess.CompletedProcess([], 0, stdout=b"private"), "unknown"),
        (subprocess.CompletedProcess([], 0, stdout=b"{}"), "unknown"),
        (subprocess.TimeoutExpired("private", 3), "unknown"),
        (subprocess.CalledProcessError(1, "private"), "unknown"),
    ],
)
def test_unconfigured_or_unavailable_cli_never_signs_in(monkeypatch, result, count):
    run = Mock(side_effect=[result])
    monkeypatch.setattr(subprocess, "run", run)
    status = doctor.vault_status()
    assert f"Local accounts {count}" in status and "integration" in status
    assert "private" not in status
    run.assert_called_once()


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (200, {"analyst": "Grok API", "vault": "1Password"}, "Grok API · 1Password"),
        (200, {"analyst": "Local rules", "vault": "Local key"}, "Local rules · Local key"),
        (200, {"analyst": "Grok CLI", "vault": "private"}, "unrecognized response"),
        (302, {"location": "private"}, "unrecognized response"),
    ],
)
def test_only_allowlisted_provider_labels_reach_console(monkeypatch, status, body, expected):
    connection = Mock()
    response = connection.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = json.dumps(body).encode()
    monkeypatch.setattr(doctor, "HTTPConnection", connection)
    assert doctor.demo_status(8128) == expected
    connection.assert_called_once_with("127.0.0.1", 8128, timeout=0.6)
    connection.return_value.request.assert_called_once_with("GET", "/api/workshop")
    connection.return_value.close.assert_called_once()


def test_offline_loopback_is_nonfatal(monkeypatch):
    connection = Mock()
    connection.return_value.request.side_effect = ConnectionRefusedError("private")
    monkeypatch.setattr(doctor, "HTTPConnection", connection)
    assert doctor.demo_status(8127) == "unreachable"
    connection.return_value.close.assert_called_once()
