"""Independent, signed release fixtures. Invalid ledgers are re-signed to test replay itself."""

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.verify_release import MAX_CENTS, main, verify

KEY = Ed25519PrivateKey.generate()
PIN = KEY.public_key().public_bytes_raw().hex()
DAY = datetime(2026, 12, 12, 12, tzinfo=UTC)
LIMIT = {"action": "setLimit", "client": "Café Toys 🎄", "currency": "USD", "limitCents": 10_001}


def wire(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def when(seconds=0):
    return (
        (DAY + timedelta(seconds=seconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def ref(i):
    return f"{i:032x}"


def reserve(campaign=1, cents=6500, *, check=1, checked=0, seconds=0, **updates):
    return {
        "action": "reserve",
        "campaignId": ref(1000 + campaign),
        "checkId": ref(2000 + check),
        "at": when(seconds),
        "evidence": {
            "client": LIMIT["client"],
            "currency": "USD",
            "basis": "lifetime",
            "accountId": "123",
            "platformCampaignId": str(campaign),
            "name": "New Year, 雪 ❄",
            "cents": cents,
            "approvedAt": when(-15),
            "validThrough": "2026-12-12",
            "checkedAt": when(checked),
            "digest": "b" * 64,
            **updates,
        },
    }


def step(action="dispatch", reservation=2, seconds=0, **kwargs):
    return {
        "action": action,
        "reservationId": ref(reservation),
        "at": when(seconds),
        **kwargs,
    }


def settle(outcome="confirmed", reservation=2, seconds=0, reference="Invoice 123"):
    return step("settle", reservation, seconds, outcome=outcome, reference=reference)


def report(*actions, reserved=0, uncertain=0, confirmed=0, at=0, limit=None):
    events = []
    previous = "0" * 64
    policy = limit or LIMIT
    for i, entry in enumerate([policy, *actions], 1):
        raw = {
            "at": when(),
            "index": i,
            "requestId": ref(i),
            "previous": previous,
            **deepcopy(entry),
        }
        previous = hashlib.sha256(wire(raw)).hexdigest()
        events.append(raw | {"hash": previous})
    return {
        "kind": "santashield-release-v1",
        "workspaceHash": "f" * 64,
        "at": when(at),
        "events": events,
        "tip": previous,
        "reservedCents": reserved,
        "uncertainCents": uncertain,
        "confirmedCents": confirmed,
        "remainingCents": policy["limitCents"] - reserved - uncertain - confirmed,
    }


def sign(payload):
    return {"public_key": PIN, "payload": payload, "signature": KEY.sign(wire(payload)).hex()}


def check(payload, **kwargs):
    return verify(sign(payload), public_key=PIN, **kwargs)


def test_full_lifecycle_expiry_retry_failed_and_confirmed():
    assert check(report())
    assert check(report(reserve(), reserved=6500, at=599.999))
    assert check(report(reserve(), at=600))
    assert check(report(reserve(), step("cancel")))
    assert check(report(reserve(), step(), uncertain=6500, at=10 * 86400))
    assert check(report(reserve(), step(), settle(seconds=7 * 86400), confirmed=6500, at=7 * 86400))
    assert check(report(reserve(), step(), settle("failed"), reserve(), reserved=6500))
    assert check(report(reserve(), reserve(seconds=600), at=600, reserved=6500))
    assert check(
        report(
            reserve(),
            step(),
            settle(),
            reserve(2, 3500),
            step(reservation=5),
            reserve(3, 1),
            reserved=1,
            uncertain=3500,
            confirmed=6500,
        )
    )


def test_safe_integer_edge_and_freshness_boundaries():
    assert check(
        report(
            reserve(cents=MAX_CENTS), reserved=MAX_CENTS, limit=LIMIT | {"limitCents": MAX_CENTS}
        )
    )
    assert check(report(reserve(seconds=600), step(seconds=900), at=900, uncertain=6500))
    assert check(report(reserve(seconds=900), reserved=6500, at=900))
    assert check(report(reserve(seconds=43199.999, checked=43199), at=43199.999, reserved=6500))


def test_last_permitted_reservation_can_still_settle():
    actions = []
    for campaign in range(1, 101):
        reservation = len(actions) + 2
        actions.extend(
            [reserve(campaign, 1), step(reservation=reservation), settle(reservation=reservation)]
        )
    full = report(*actions, confirmed=100)
    assert len(full["events"]) == 301 and check(full)
    assert not check(report(*actions, reserve(101, 1), confirmed=100, reserved=1))


@pytest.mark.parametrize(
    "payload",
    [
        report(limit=LIMIT | {"client": "Café   Toys"}),
        report(limit=LIMIT | {"currency": "JPY"}),
        report(limit=LIMIT | {"limitCents": MAX_CENTS + 1}),
        report(limit=LIMIT | {"limitCents": 0}),
        report(limit=LIMIT | {"limitCents": True}),
        report(limit=LIMIT | {"index": True}),
        report(LIMIT),
        report(reserve(), reserved=6500, at=600),
        report(reserve(), step(seconds=600), at=600, uncertain=6500),
        report(reserve(), step("cancel", seconds=600), at=600),
        report(reserve(), settle("failed")),
        report(step()),
        report(step("cancel")),
        report(reserve(), step(), step("cancel")),
        report(reserve(), step(), settle(), settle("failed")),
        report(reserve(), step(), settle("declined")),
        report(reserve(), step(), settle(reference=""), confirmed=6500),
        report(reserve(), step(), settle(reference="=evil"), confirmed=6500),
        report(reserve(), step(), settle(reference="x" * 161), confirmed=6500),
        report(reserve(), step(), step(), uncertain=6500),
        report(reserve(), step("cancel"), step("dispatch"), uncertain=6500),
        report(reserve(), step(), at=600),
        report(reserve(seconds=900.001), reserved=6500, at=901),
        report(reserve(seconds=600), step(seconds=900.001), at=901, uncertain=6500),
        report(reserve(seconds=43200, checked=43199), at=43200, reserved=6500),
        report(
            reserve(seconds=43199, checked=43199), step(seconds=43200), at=43200, uncertain=6500
        ),
        report(reserve(), step(seconds=-1), uncertain=6500),
        report(reserve(seconds=1), reserved=6500),
        report(reserve(), step("cancel", requestId=ref(2))),
        report(reserve(), step("cancel", previous="e" * 64)),
        report(reserve(), step("cancel", extra=True)),
        report(reserve(), step("cancel", index=4)),
        report(reserve(), step("cancel"), reserve(1, 6100), reserved=6100),
        report(reserve(1, 5000), reserve(2, 5000, platformCampaignId="1"), reserved=10000),
        report(reserve(1, 5000), step(), reserve(1, 5000), uncertain=5000, reserved=5000),
        report(reserve(1, 5000), step(), settle(), reserve(1, 5000), confirmed=5000, reserved=5000),
        report(reserve(), reserve(2, 3502), step("cancel"), reserved=3502),
        report(reserve(1, 2000), reserve(2, 2000, digest="e" * 64), reserved=4000),
        report(reserve(1, 2000), reserve(2, 2000, checked=-1, check=2), reserved=4000),
        report(reserve(1, 2000), reserve(2, 2000, check=2), reserve(3, 2000), reserved=6000),
        report(reserve(1, 2000), reserve(2, 2000, check=2), step(), reserved=2000, uncertain=2000),
        report(*(reserve(i, 1) for i in range(1, 102)), reserved=101),
    ],
)
def test_impossible_even_if_signed_and_final_totals_seem_valid(payload):
    assert not check(payload)


@pytest.mark.parametrize(
    "bad",
    [
        {"campaignId": "wrong"},
        {"checkId": False},
        {"requestId": "A" * 32},
        {"action": "pay"},
        {"index": 2.0},
        {"at": when().replace("Z", "+00:00")},
    ],
)
def test_wrong_event_shape(bad):
    assert not check(report(reserve() | bad, reserved=6500))


@pytest.mark.parametrize(
    "updates",
    [
        {"currency": "GBP"},
        {"client": "Other"},
        {"basis": "daily"},
        {"digest": "f" * 63},
        {"accountId": "000"},
        {"platformCampaignId": "bad"},
        {"approvedAt": when(1)},
        {"checkedAt": when(1)},
        {"validThrough": "2026-12-11"},
        {"validThrough": "2026-02-29"},
        {"name": "=formula"},
        {"name": "a\nb"},
        {"name": "\ud800"},
        {"unused": 1},
    ],
)
def test_reservation_scope_and_evidence(updates):
    assert not check(report(reserve(**updates), reserved=6500))


@pytest.mark.parametrize("amount", [True, False, 0, -1, "1", 1.0, MAX_CENTS + 1])
def test_unsafe_amounts(amount):
    assert not check(report(reserve(cents=amount), step("cancel")))


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": 1},
        {"workspaceHash": "x" * 64},
        {"kind": "other"},
        {"tip": "0" * 64},
        {"events": []},
        {"at": when(-1)},
        {"at": 123},
        {"reservedCents": False},
        {"remainingCents": 10000},
        {"uncertainCents": 1, "remainingCents": 10000},
    ],
)
def test_payload_mismatch(changes):
    assert not check(report() | changes)


def test_signature_pin_and_chain():
    package = sign(report(reserve(), reserved=6500))
    assert verify(package, public_key=PIN, tip=package["payload"]["tip"])
    assert not verify(package, public_key=PIN, tip="1" * 64)
    assert not verify(package, public_key="1" * 64)
    assert not verify(package | {"public_key": "1" * 64}, public_key="1" * 64)
    assert not verify(package | {"other": False}, public_key=PIN)
    assert not verify(package | {"signature": "0" * 128}, public_key=PIN)
    package["payload"]["at"] = when(10)
    assert not verify(package, public_key=PIN)
    package["payload"]["events"][1]["evidence"]["name"] = "Different name"
    assert not check(package["payload"])


def test_continuity_enforces_prior_signature_prefix_and_workspace():
    original = sign(report(reserve(), reserved=6500, at=5))
    extension = report(reserve(), step(seconds=6), uncertain=6500, at=6)
    assert check(extension, previous=original)
    assert check(report(reserve(), at=605), previous=original)
    assert not check(report(at=6), previous=original)
    assert not check(report(reserve(), reserved=6500, at=4), previous=original)
    assert not check(report(reserve(2), reserved=6500, at=6), previous=original)
    assert not check(extension | {"workspaceHash": "d" * 64}, previous=original)
    assert not check(extension, previous=original | {"signature": "a" * 128})
    assert not check(report(reserve(), step(seconds=1), uncertain=6500, at=6), previous=original)


def test_cli_exact_totals_and_untrusted_inputs(tmp_path, capsys):
    path = tmp_path / "release.json"
    previous = tmp_path / "before.json"
    signed = sign(report(reserve(), step(), uncertain=6500))
    previous.write_bytes(wire(sign(report())))
    path.write_bytes(wire(signed))
    args = [str(path), "--public-key", PIN, "--previous", str(previous)]
    assert main(args) == 0
    assert (
        "USD limit 100.01, reserved 0.00, uncertain 65.00, confirmed 0.00, remaining 35.01"
        in capsys.readouterr().out
    )
    previous.write_text("null")
    assert main(args) == 1
    raw = wire(signed)
    for invalid in (
        raw.replace(b'"index":1', b'"index":0,"index":1'),
        raw.replace(b'"reservedCents":0', b'"reservedCents":-0'),
        raw.replace(b'"reservedCents":0', b'"reservedCents":0.0'),
        b"NaN",
        b"\xff",
        b"[" * 2000,
        b"{" * 4_194_305,
    ):
        path.write_bytes(invalid)
        assert main(args[:3]) == 1
    with pytest.raises(SystemExit) as e:
        main([str(path)])
    assert e.value.code == 2
