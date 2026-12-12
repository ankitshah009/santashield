"""No credentials or network access needed for the Aubric report adapter."""

from contextlib import closing
from unittest.mock import Mock

import httpx
import pytest

from santashield.aubric import AubricError, fetch_verdict

ORIGIN = "https://clearance.example:8443"
ID = "eval_A.01-2"
KEY = "test-read-only"


@pytest.fixture(autouse=True)
def stream(monkeypatch):
    monkeypatch.setenv("AUBRIC_PLATFORM_URL", ORIGIN + "/")
    monkeypatch.setenv("AUBRIC_API_KEY", KEY)
    request = Mock()
    monkeypatch.setattr(httpx, "stream", request)
    return request


@pytest.mark.parametrize("verdict", ["pass", "revise", "block"])
def test_only_reports_for_requested_id(stream, verdict):
    body = {
        "data": {"evaluation_id": ID, "verdict": verdict, "reason": "private text"},
        "meta": {"evaluation_id": ID},
    }
    stream.return_value = closing(httpx.Response(200, json=body))
    assert fetch_verdict(ID) == verdict
    stream.assert_called_once()
    assert stream.call_args.args == ("GET", f"{ORIGIN}/v1/sessions/evaluations/{ID}")
    kwargs = stream.call_args.kwargs
    assert kwargs["headers"]["Authorization"] == f"Bearer {KEY}"
    assert kwargs["headers"]["Cache-Control"] == "no-cache"
    assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
    assert kwargs["timeout"] > 0
    assert not {"data", "json", "content", "params"} & kwargs.keys()


def test_refetches_instead_of_reusing_a_pass(stream, monkeypatch):
    monkeypatch.setenv("AUBRIC_PLATFORM_URL", "https://tenant.example")
    stream.side_effect = [
        closing(httpx.Response(200, json={"data": {"evaluation_id": ID, "verdict": verdict}}))
        for verdict in ("pass", "block")
    ]
    assert fetch_verdict(ID) == "pass"
    assert fetch_verdict(ID) == "block"
    assert stream.call_count == 2


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "",
        "http://test.example",
        "https://",
        "https://user@test.example",
        ORIGIN + "//",
        ORIGIN + "/api",
        ORIGIN + "?q=a",
        ORIGIN + "#foo",
        "https://test.example:0",
        "https://test.example:65536",
        "https://tes t.example",
        "https://a..example",
        "https://test.example\n",
        "https://test.example\\extra",
    ],
)
def test_requires_an_operator_configured_https_origin(stream, monkeypatch, origin):
    if origin is None:
        monkeypatch.delenv("AUBRIC_PLATFORM_URL")
    else:
        monkeypatch.setenv("AUBRIC_PLATFORM_URL", origin)
    with pytest.raises(AubricError):
        fetch_verdict(ID)
    stream.assert_not_called()


@pytest.mark.parametrize("key", [None, "", " ", "a b", "key\nextra", "☃"])
def test_invalid_key_never_reaches_transport(stream, monkeypatch, key):
    if key is None:
        monkeypatch.delenv("AUBRIC_API_KEY")
    else:
        monkeypatch.setenv("AUBRIC_API_KEY", key)
    with pytest.raises(AubricError):
        fetch_verdict(ID)
    stream.assert_not_called()


@pytest.mark.parametrize("bad_id", [None, "", ".", "..", "x/y", "x%20y", "x?q", "x#z", "a" * 129])
def test_id_is_one_bounded_path_segment(stream, bad_id):
    with pytest.raises(AubricError):
        fetch_verdict(bad_id)
    stream.assert_not_called()


@pytest.mark.parametrize("status", [201, 301, 302, 307, 401, 404, 429, 500])
def test_only_200_is_a_lookup_result(stream, status):
    stream.return_value = closing(
        httpx.Response(
            status,
            headers={"Location": "https://elsewhere.example"},
            json={"data": {"verdict": "pass", "evaluation_id": ID}},
        )
    )
    with pytest.raises(AubricError):
        fetch_verdict(ID)
    stream.assert_called_once()


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {"data": []},
        {"data": {"verdict": "pass"}},
        {"data": {"evaluation_id": "other", "verdict": "pass"}},
        {"data": {"evaluation_id": ID, "verdict": "pass"}, "meta": {"evaluation_id": "other"}},
        {"data": {"evaluation_id": ID, "verdict": "Ship"}},
        {"data": {"evaluation_id": ID, "verdict": ["pass"]}},
        {"data": {"evaluation_id": ID, "verdict": "pass "}},
    ],
)
def test_ambiguous_or_mismatched_report(stream, body):
    stream.return_value = closing(httpx.Response(200, json=body))
    with pytest.raises(AubricError):
        fetch_verdict(ID)


@pytest.mark.parametrize(
    "body",
    [
        b"private text",
        b"\xff",
        b" " * (1024 * 1024 + 1),
        b'{"data":{"evaluation_id":"eval_A.01-2","verdict":"block","verdict":"pass"}}',
        b'{"data":{"evaluation_id":"eval_A.01-2","verdict":"pass","verdict_score":NaN}}',
    ],
)
def test_invalid_report_is_not_echoed(stream, body):
    stream.return_value = closing(httpx.Response(200, content=body))
    with pytest.raises(AubricError) as exc:
        fetch_verdict(ID)
    assert "private text" not in str(exc.value)


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout, httpx.ConnectError, httpx.StreamError, OSError]
)
def test_transport_errors_do_not_echo_secrets_or_retry(stream, error, capsys):
    stream.side_effect = error(f"{KEY} private")
    with pytest.raises(AubricError) as exc:
        fetch_verdict(ID)
    assert KEY not in str(exc.value) and "private" not in str(exc.value)
    assert capsys.readouterr() == ("", "")
    stream.assert_called_once()
