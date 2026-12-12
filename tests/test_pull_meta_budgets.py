"""Exercise the Meta read-only adapter without a vault, proxy or live account."""

import csv
import os
import subprocess
from unittest.mock import Mock

import httpx
import pytest

from scripts import pull_meta_budgets as meta

TOKEN = "fake-opaque-bearer-token"
ACCOUNT = {"id": "act_123", "account_id": "123", "currency": "USD"}
CAMPAIGN = {"id": "456", "account_id": "123", "name": 'Winter, "sale" ☃', "daily_budget": "501"}
ARGS = ["--account", "act_123", "--currency", "USD"]
REF = "op://Agency/Meta/access_token"
NEXT = {"next": "https://untrusted.invalid/?access_token=" + TOKEN, "cursors": {"after": "A+/="}}


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "environ", {"META_ACCESS_TOKEN": TOKEN, "XAI_API_KEY": "unrelated"})
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("Unexpected op call")))
    monkeypatch.chdir(tmp_path)
    original = httpx.Client

    def simulate(*responses):
        requests = []
        replies = iter(responses)

        def handler(request):
            assert request.method == "GET"
            assert request.url.scheme == "https" and request.url.host == "graph.facebook.com"
            assert request.headers["Authorization"] == "Bearer " + TOKEN
            assert TOKEN not in str(request.url)
            assert not request.content
            requests.append(request)
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

        def client(**options):
            assert options["trust_env"] is options["follow_redirects"] is False
            assert 0 < options["timeout"] <= 30
            return original(transport=httpx.MockTransport(handler), **options)

        monkeypatch.setattr(httpx, "Client", client)
        return requests

    simulate()
    return simulate


def run(*args):
    return meta.main([*ARGS, "--output", "check.csv", *args])


def test_read_only_cursor_paging_exact_decimal_and_csv(isolate, tmp_path, capsys):
    lifetime = {"id": "001", "name": "Launch", "account_id": "123", "lifetime_budget": "999999"}
    requests = isolate(
        ACCOUNT,
        {"data": [], "paging": NEXT},
        {"data": [CAMPAIGN, lifetime, {"id": "2", "account_id": "123", "daily_budget": "0"}]},
    )
    assert run() == 0
    assert [r.url.path for r in requests] == [
        "/v27.0/act_123",
        "/v27.0/act_123/campaigns",
        "/v27.0/act_123/campaigns",
    ]
    assert requests[0].url.params["fields"] == "id,account_id,currency"
    assert requests[1].url.params["fields"] == "id,account_id,name,daily_budget,lifetime_budget"
    assert "after" not in requests[1].url.params
    assert requests[2].url.params["after"] == "A+/="
    assert set(requests[2].url.params) == {"fields", "limit", "after"}
    path = tmp_path / "check.csv"
    assert path.read_bytes().decode() == (
        "Account ID,Campaign ID,Campaign name,Currency,Budget type,Budget\r\n"
        '123,456,"Winter, ""sale"" ☃",USD,daily,5.01\r\n'
        "123,001,Launch,USD,lifetime,9999.99\r\n"
    )
    assert path.stat().st_mode & 0o077 == 0
    result = capsys.readouterr()
    assert "Skipped 1" in result.err and "Exported 2" in result.out
    assert TOKEN not in result.err + result.out


@pytest.mark.parametrize("currency", meta.CURRENCIES)
def test_supported_currencies_all_have_100_minor_units(currency, isolate, tmp_path):
    isolate(ACCOUNT | {"currency": currency}, {"data": [CAMPAIGN | {"daily_budget": 1}]})
    assert meta.main(["--account", "123", "--currency", currency, "--output", "check.csv"]) == 0
    assert (tmp_path / "check.csv").read_bytes().endswith(f",{currency},daily,0.01\r\n".encode())


def test_1password_reference_precedes_environment_and_keeps_secrets_out_of_arguments(
    isolate, monkeypatch, capsys
):
    monkeypatch.setenv("META_ACCESS_TOKEN", "wrong-token")
    op = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=TOKEN.encode()))
    monkeypatch.setattr(subprocess, "run", op)
    isolate(ACCOUNT, {"data": [CAMPAIGN]})
    assert run("--token-ref", REF) == 0
    assert op.call_args.args == (["op", "read", REF, "--no-newline"],)
    kwargs = op.call_args.kwargs
    assert kwargs["stdin"] == kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["stdout"] == subprocess.PIPE and kwargs["check"]
    assert "META_ACCESS_TOKEN" not in kwargs["env"] and "XAI_API_KEY" not in kwargs["env"]
    assert TOKEN not in str(capsys.readouterr())


def test_fail_closed_on_locked_vault_and_reject_raw_tokens(capsys, monkeypatch, tmp_path):
    op = Mock(side_effect=subprocess.TimeoutExpired(TOKEN, 24))
    monkeypatch.setattr(subprocess, "run", op)
    assert run("--token-ref", TOKEN) == 1
    op.assert_not_called()
    assert run("--token-ref", REF) == 1
    assert TOKEN not in str(capsys.readouterr())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("value", ["", "secret with spaces", TOKEN + "\r\nX-Test: private"])
def test_invalid_token_before_network(value, monkeypatch, capsys):
    monkeypatch.setenv("META_ACCESS_TOKEN", value)
    assert run() == 1
    assert TOKEN not in str(capsys.readouterr())


def test_bad_arguments_rejected_before_unlock():
    assert run("--account", "123/other", "--token-ref", REF) == 1
    assert run("--account", "act_000", "--token-ref", REF) == 1
    with pytest.raises(SystemExit) as error:
        run("--currency", "JPY", "--token-ref", REF)
    assert error.value.code == 2


@pytest.mark.parametrize(
    "account",
    [
        ACCOUNT | {"currency": "GBP"},
        ACCOUNT | {"account_id": "987"},
        ACCOUNT | {"id": "act_999"},
        {"currency": "USD"},
        {"error": {"message": TOKEN}},
        httpx.Response(302, headers={"Location": "https://untrusted.invalid/"}),
        httpx.Response(403, text=TOKEN),
        httpx.Response(429),
        httpx.Response(500),
        httpx.Response(200, content=b'{"account_id":"9","account_id":"123"}'),
        httpx.Response(200, content=b"x" * 2_097_153),
        httpx.TimeoutException(TOKEN),
    ],
)
def test_account_checks_and_redaction_before_campaign_read(account, isolate, tmp_path, capsys):
    requests = isolate(account)
    assert run() == 1 and len(requests) == 1
    assert TOKEN not in str(capsys.readouterr())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "change",
    [
        {"id": "1-2"},
        {"id": "000"},
        {"account_id": "1234"},
        {"daily_budget": "1.00"},
        {"daily_budget": 50.0},
        {"daily_budget": "5e2"},
        {"daily_budget": "-1"},
        {"daily_budget": None},
        {"daily_budget": True},
        {"daily_budget": meta.MAX_CENTS + 1},
        {"lifetime_budget": 1},
        {"name": "  "},
        {"name": "@danger"},
        {"name": "  =1+2"},
        {"name": "＋formula"},
        {"name": "day\nnight"},
        {"name": "\u202etest"},
        {"name": "broken\ufffd"},
        {"name": "x" * 201},
        {"name": TOKEN},
    ],
)
def test_bad_record_aborts_entire_export(change, isolate, tmp_path, capsys):
    isolate(ACCOUNT, {"data": [CAMPAIGN | {"id": "321"}, CAMPAIGN | change]})
    assert run() == 1
    assert not list(tmp_path.iterdir())
    assert TOKEN not in str(capsys.readouterr())


@pytest.mark.parametrize(
    "final",
    [
        {"data": [CAMPAIGN]},
        {"data": [], "paging": NEXT},
        {"data": [], "paging": {"next": "url"}},
        {"data": [], "paging": NEXT | {"cursors": {"after": TOKEN}}},
        {"data": [], "paging": NEXT | {"cursors": {"after": "id&access_token=secret"}}},
        {"data": [], "paging": None},
        {"data": None},
        httpx.Response(503),
    ],
)
def test_no_partial_files_after_paging_error(isolate, tmp_path, final):
    isolate(ACCOUNT, {"data": [CAMPAIGN], "paging": NEXT}, final)
    assert run() == 1
    assert not list(tmp_path.iterdir())


def test_zero_campaign_budgets_disallow_empty_import(isolate, tmp_path):
    isolate(ACCOUNT, {"data": [CAMPAIGN | {"daily_budget": 0, "lifetime_budget": "0"}]})
    assert run() == 1
    assert not list(tmp_path.iterdir())


def test_register_rows_limit_and_no_overwrite(isolate, tmp_path):
    rows = [CAMPAIGN | {"id": str(i), "daily_budget": meta.MAX_CENTS} for i in range(1, 202)]
    isolate(ACCOUNT, {"data": rows})
    assert run() == 1
    assert not list(tmp_path.iterdir())
    isolate(ACCOUNT, {"data": rows[:-1]})
    assert run() == 0
    path = tmp_path / "check.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        parsed = list(csv.DictReader(handle))
    assert len(parsed) == 200
    assert parsed[-1]["Budget"] == "90071992547409.91"
    original = path.read_bytes()
    assert run() == 1
    with pytest.raises(FileExistsError):
        meta._save(path, b"other")
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
