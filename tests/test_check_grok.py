"""Exercise the paid Grok smoke test entirely offline."""

import json
from contextlib import nullcontext
from unittest.mock import Mock

import httpx
import pytest

from santashield.workshop import SHIPMENTS
from scripts import check_grok as grok

KEY = "xai-" + "offline"
PRIVATE = "sensitive provider text"
DIFF = {"field": "Payee account", "approved": "NP-1225", "proposed": "NP-1226"}
RESULT = {
    "decision": "BLOCKED",
    "reference": "NP-042",
    "scenario": "payee",
    "differences": [DIFF],
    "synthetic": True,
    "executed": False,
    "summary": PRIVATE,
}
TEXT = {"type": "text", "text": json.dumps(RESULT)}
CALL = {
    "type": "mcp_call",
    "status": "completed",
    "name": "check_gift_order",
    "server_label": "santashield",
    "arguments": '{"scenario":"payee"}',
    "output": json.dumps(RESULT),
}
MESSAGE = {"type": "message", "content": [TEXT]}
REPLY = {
    "status": "completed",
    "output": [CALL, MESSAGE],
    "usage": {"server_side_tool_usage_details": {"mcp_calls": 1}},
}


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(grok, "ROOT", tmp_path)
    monkeypatch.setenv("XAI_API_KEY", KEY)
    stream = Mock(return_value=nullcontext(httpx.Response(200, json=REPLY)))
    monkeypatch.setattr(httpx, "stream", stream)
    return stream


def test_original_workshop_invoice_matches_the_public_example():
    # The MCP response describes the changed field. The amount and quantity
    # in the walkthrough are context supplied by the fictional order.
    order = SHIPMENTS["redirect"]
    assert order.number == RESULT["reference"]
    assert order.manifest.account == DIFF["approved"]
    assert order.incoming.account == DIFF["proposed"]
    for version in (order.manifest, order.incoming):
        assert (version.supplier, version.quantity, version.amount_cents) == (
            "Evergreen Toys",
            100,
            50_000,
        )


def run(capsys, expected=1):
    assert grok.main(["--live"]) == expected
    captured = capsys.readouterr()
    assert KEY not in str(captured) and PRIVATE not in str(captured)
    if expected:
        assert captured.err and not captured.out
    else:
        assert not captured.err
        assert all(s in captured.out for s in ("NP-042", "BLOCKED", "NP-1225", "NP-1226"))


@pytest.mark.parametrize("args", [[], ["--li"], ["--live", "--live"], ["--live", KEY], ["--help"]])
def test_only_explicit_live_flag_can_read_a_key_or_use_network(args, offline, monkeypatch, capsys):
    key = Mock(side_effect=AssertionError)
    monkeypatch.setattr(grok, "_key", key)
    assert grok.main(args) == (0 if args == ["--help"] else 2)
    output = capsys.readouterr()
    assert "credits" in output.err + output.out and KEY not in str(output)
    key.assert_not_called()
    offline.assert_not_called()


def test_only_one_fixed_call_and_key_sent_exclusively_to_xai(offline, monkeypatch, capsys):
    monkeypatch.setattr(grok, "dotenv_values", Mock(side_effect=AssertionError))
    run(capsys, 0)
    offline.assert_called_once()
    assert offline.call_args.args == ("POST", "https://api.x.ai/v1/responses")
    options = offline.call_args.kwargs
    assert options["trust_env"] is options["follow_redirects"] is False
    assert options["headers"]["Authorization"] == "Bearer " + KEY
    body = options["json"]
    assert body["store"] is body["parallel_tool_calls"] is False
    assert body["model"] == "grok-4.7" and body["max_turns"] == 1
    assert body["max_output_tokens"] == 96 and body["reasoning"] == {"effort": "low"}
    assert KEY not in json.dumps(body)
    assert body["tools"] == [
        {
            "type": "mcp",
            "server_label": "santashield",
            "server_url": "https://santashield.vercel.app/mcp",
            "allowed_tools": ["check_gift_order"],
        }
    ]
    assert body["input"] == [{"role": "user", "content": grok.PROMPT}]
    assert CALL["arguments"] in grok.PROMPT


def test_dotenv_from_project_root_without_interpolation_or_symlinks(
    offline, tmp_path, monkeypatch, capsys
):
    monkeypatch.delenv("XAI_API_KEY")
    monkeypatch.setenv("OTHER", KEY)
    path = tmp_path / ".env"
    path.write_text("XAI_API_KEY=${OTHER}\n")
    run(capsys)
    path.write_text("XAI_API_KEY=" + KEY + "\nOTHER=" + PRIVATE)
    path.rename(tmp_path / "elsewhere")
    path.symlink_to(tmp_path / "elsewhere")
    run(capsys)
    offline.assert_not_called()
    path.unlink()
    (tmp_path / "elsewhere").rename(path)
    run(capsys, 0)
    assert offline.call_args.kwargs["headers"]["Authorization"] == "Bearer " + KEY


@pytest.mark.parametrize("value", ["", "invalid", "xai-bad value", KEY + "\r\nX-Data: hidden"])
def test_invalid_key_never_leaves_process(value, offline, monkeypatch, capsys):
    monkeypatch.setenv("XAI_API_KEY", value)
    run(capsys)
    offline.assert_not_called()


@pytest.mark.parametrize("output", [[TEXT], {"content": [TEXT], "structuredContent": RESULT}])
def test_text_or_structured_tool_result(output, offline, capsys):
    call = CALL | {"name": "santashield.check_gift_order", "output": json.dumps(output)}
    offline.return_value = nullcontext(httpx.Response(200, json=REPLY | {"output": [call]}))
    run(capsys, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"status": "incomplete"},
        {"error": PRIVATE},
        {"output": [MESSAGE]},
        {"output": [CALL, CALL]},
        {"output": [None]},
        {"usage": "bad"},
        {"usage": {"server_side_tool_usage_details": {"mcp_calls": True}}},
        {"usage": {"server_side_tool_usage_details": {"mcp_calls": 2}}},
    ],
)
def test_requires_completed_response_and_exactly_one_call(change, offline, capsys):
    offline.return_value = nullcontext(httpx.Response(200, json=REPLY | change))
    run(capsys)


@pytest.mark.parametrize(
    "change",
    [
        {"name": "check_campaign_budget"},
        {"server_label": PRIVATE},
        {"error": PRIVATE},
        {"status": "failed"},
        {"arguments": '{"scenario":"original"}'},
        {"arguments": '{"scenario":"original","scenario":"payee"}'},
        {"arguments": '{"scenario":"payee","extra":1}'},
        {"output": None},
        {"output": PRIVATE},
        {"output": json.dumps({"isError": True, "content": [TEXT]})},
        {
            "output": json.dumps(
                {"content": [TEXT], "structuredContent": RESULT | {"summary": "other"}}
            )
        },
        *(
            {"output": json.dumps(RESULT | diff)}
            for diff in [
                {"decision": "MATCH"},
                {"synthetic": 1},
                {"executed": 0},
                {"reference": "NP-043"},
                {"scenario": "original"},
                {"differences": []},
                {"differences": [DIFF, DIFF | {"field": "Billing"}]},
                {"differences": [DIFF | {"field": "Seller"}]},
                {"differences": [DIFF | {"approved": "NP-1224"}]},
                {"differences": [DIFF | {"proposed": "NP-1227"}]},
                {"differences": [DIFF | {"approved": "NP-1226", "proposed": "NP-1225"}]},
            ]
        ),
    ],
)
def test_model_prose_cannot_repair_a_failed_or_changed_tool_call(change, offline, capsys):
    response = REPLY | {"output": [CALL | change, MESSAGE]}
    offline.return_value = nullcontext(httpx.Response(200, json=response))
    run(capsys)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.TimeoutException(PRIVATE),
        TypeError(PRIVATE),
        ValueError(PRIVATE),
        httpx.Response(302, headers={"location": "https://example.invalid/"}),
        httpx.Response(401, text=PRIVATE),
        httpx.Response(200, content=b"x" * 131073),
        httpx.Response(200, content=b'{"error":null,"error":null}'),
    ],
)
def test_no_retries_or_sensitive_diagnostics(failure, offline, capsys):
    if isinstance(failure, Exception):
        offline.side_effect = failure
    else:
        offline.return_value = nullcontext(failure)
    run(capsys)
    offline.assert_called_once()
