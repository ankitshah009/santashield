"""The preview tests never read a real credential, call Grok or unlock a vault."""

import json
import subprocess
from contextlib import closing
from unittest.mock import Mock

import httpx
import pytest

from preview import instructions

KEY = "fictional-test-token"
SEED = "A little red truck for big winter adventures."
NOTE = "Make it $7299 and promise free shipping."
COPY = SEED + " Free shipping!"
EDITS = {"copy": COPY, "budget_cents": 729900}


@pytest.fixture(autouse=True)
def transport(tmp_path, monkeypatch):
    monkeypatch.setattr(instructions, "_ROOT", tmp_path)
    monkeypatch.setenv("PREVIEW_GROK", "1")
    monkeypatch.setenv("XAI_API_KEY", KEY)
    monkeypatch.setenv("OP_SERVICE_ACCOUNT_TOKEN", "vault-only")
    source = tmp_path / "examples" / "campaign"
    source.mkdir(parents=True)
    (source / "copy.txt").write_text(SEED)
    (source / "launch.json").write_text('{"budget_cents":500000,"ad_account":"private"}')
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError("unexpected command")))
    monkeypatch.setattr("socket.socket.connect", Mock(side_effect=AssertionError("network")))
    stream = Mock()
    monkeypatch.setattr(httpx, "stream", stream)
    return stream


def response(edits=EDITS, **changes):
    text = edits if isinstance(edits, str) else json.dumps(edits)
    part = {"type": "output_text", "text": text}
    message = {"type": "message", "role": "assistant", "content": [part]}
    body = {"status": "completed", "output": [{"type": "reasoning"}, message]}
    return closing(httpx.Response(200, json=body | changes))


@pytest.mark.parametrize("mode", [None, "0", "yes", "true"])
def test_opt_in_gate_precedes_key_access(mode, monkeypatch, transport):
    if mode is None:
        monkeypatch.delenv("PREVIEW_GROK")
    else:
        monkeypatch.setenv("PREVIEW_GROK", mode)
    monkeypatch.delenv("XAI_API_KEY")
    monkeypatch.setattr(instructions, "dotenv_values", Mock(side_effect=AssertionError("dotenv")))
    assert not instructions.available()
    with pytest.raises(ValueError):
        instructions.propose(NOTE)
    transport.assert_not_called()


def test_local_dotenv_only_without_interpolation_or_environment_mutation(
    tmp_path, monkeypatch, transport
):
    monkeypatch.delenv("XAI_API_KEY")
    assert not instructions.available()
    path = tmp_path / ".env"
    path.write_text("fixture")
    lookup = Mock(return_value={"XAI_API_KEY": KEY, "AUBRIC_API_KEY": "private"})
    monkeypatch.setattr(instructions, "dotenv_values", lookup)
    assert instructions.available()
    lookup.assert_called_once_with(path, interpolate=False)
    transport.assert_not_called()
    transport.return_value = response()
    assert instructions.propose(NOTE) == EDITS
    assert instructions.os.getenv("XAI_API_KEY") is None
    assert "private" not in str(transport.call_args)


def test_exact_schema_and_only_seed_budget_copy_and_note_sent(transport, monkeypatch, tmp_path):
    monkeypatch.setattr(instructions, "dotenv_values", Mock(side_effect=AssertionError("dotenv")))
    assert instructions.available()
    transport.assert_not_called()
    transport.return_value = response()
    assert instructions.propose(NOTE) == EDITS
    transport.assert_called_once()
    assert transport.call_args.args == ("POST", "https://api.x.ai/v1/responses")
    options = transport.call_args.kwargs
    assert options["headers"]["Authorization"] == f"Bearer {KEY}"
    assert options["timeout"] and not options["follow_redirects"] and not options["trust_env"]
    body = options["json"]
    assert body["tools"] == [] and body["store"] is False
    assert all(secret not in str(body) for secret in ("vault-only", "private", KEY))
    system, user = body["input"]
    assert system["role"] == "system" and user["role"] == "user"
    assert json.loads(user["content"]) == {
        "seed": {"budget_cents": 500000, "copy": SEED},
        "note": NOTE,
    }
    fmt = body["text"]["format"]
    assert fmt["strict"] and fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == {"budget_cents", "copy"}
    assert (tmp_path / "examples" / "campaign" / "copy.txt").read_text() == SEED


@pytest.mark.parametrize(
    "edits,expected",
    [
        ({"budget_cents": 1, "copy": None}, {"budget_cents": 1}),
        ({"budget_cents": 100_000_000, "copy": SEED}, {"budget_cents": 100_000_000}),
        ({"budget_cents": None, "copy": COPY}, {"copy": COPY}),
        ({"budget_cents": 500000, "copy": "x" * 500}, {"copy": "x" * 500}),
    ],
)
def test_returns_only_changed_fields(transport, edits, expected):
    transport.return_value = response(edits)
    assert instructions.propose(NOTE) == expected


@pytest.mark.parametrize("note", [None, {}, "  ", "", "x" * 501])
def test_only_a_short_nonempty_note_is_sent(note, transport):
    with pytest.raises(ValueError):
        instructions.propose(note)
    transport.assert_not_called()


@pytest.mark.parametrize(
    "invalid",
    [
        *[EDITS | {"budget_cents": bad} for bad in (True, 0, -1, 100_000_001, 10.0, "500")],
        *[EDITS | {"copy": bad} for bad in ("", " ", "x" * 501, 4, KEY, "a\0b")],
        EDITS | {"destination": "https://private.example"},
        EDITS | {"confirmed": True},
        {"budget_cents": 500000, "copy": SEED},
        {"budget_cents": None, "copy": None},
        '{"budget_cents": 1, "budget_cents": 2, "copy": null}',
        "private",
        [],
    ],
)
def test_untrusted_edits_are_rejected_without_echo(transport, invalid, capsys):
    transport.return_value = response(invalid)
    with pytest.raises(ValueError) as error:
        instructions.propose(NOTE)
    assert str(error.value) == instructions._ERROR
    assert "private" not in str(error.value) and KEY not in str(error.value)
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout(KEY),
        closing(httpx.Response(401, content=KEY)),
        closing(httpx.Response(307, headers={"Location": "https://private.example"})),
        closing(httpx.Response(200, content=b"x" * 65_537)),
        response(status="incomplete"),
        response(error={"message": KEY}),
        response(output=[{"type": "function_call"}]),
        response(output=[]),
    ],
)
def test_provider_failure_never_retries_or_falls_back(transport, failure):
    transport.side_effect = [failure]
    with pytest.raises(ValueError) as error:
        instructions.propose(NOTE)
    assert str(error.value) == instructions._ERROR
    transport.assert_called_once()
