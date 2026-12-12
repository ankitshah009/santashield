"""A minimal end-to-end rehearsal using two fictional messages, no real purchases."""

import argparse
from time import monotonic

import httpx

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--port", type=int, default=8127)
parser.add_argument("--live", action="store_true", help="Allow real analyst or signing calls")
args = parser.parse_args()
with httpx.Client(
    base_url=f"http://127.0.0.1:{args.port}",
    headers={"X-Workshop": "santa"},
    trust_env=False,
    timeout=60,
) as client:
    settings = client.get("/api/workshop").raise_for_status().json()
    print(settings["analyst"], "·", settings["vault"], flush=True)
    if not args.live and (settings["analyst_live"] or settings["vault_live"]):
        raise SystemExit("Use --live to send the two fictional messages.")
    session = client.post("/api/session", json={}).raise_for_status().json()
    case = settings["cases"]["redirect"]
    body = session | {"case_id": "redirect", "order": case["incoming"]}
    for endpoint, expected in [("review", "blocked"), ("rescue", "released")]:
        start = monotonic()
        result = client.post("/api/" + endpoint, json=body).raise_for_status().json()
        risk = (result["assessment"] or {}).get("risk", "unavailable")
        print(
            endpoint,
            result["outcome"],
            "analyst",
            risk,
            "signing attempts",
            int(result["attempted"]),
            f"{monotonic() - start:.2f}s",
            flush=True,
        )
        if result["outcome"] != expected or result["assessment"] is None:
            raise SystemExit("Check provider configuration and try again.")
        if endpoint == "review" and result["attempted"]:
            raise SystemExit("Unexpected signature request.")
        body = session | {"event_id": result["id"]}
    if len(result["receipts"]) != 1 or result["receipt"]["payload"]["account"] != "NP-1225":
        raise SystemExit("Check the release ledger.")
    print("Confirmed one signed sandbox release for 100 toys to the original account.")
