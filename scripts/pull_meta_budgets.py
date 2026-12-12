"""Export one Meta ad account's current campaign budgets as a SantaShield CSV."""

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import httpx

from santashield.providers import OP_UNLOCK_TIMEOUT, op_environment
from santashield.verify import _unique

# Intersection of the register and Meta's offset-100 currency table.
# https://developers.facebook.com/docs/marketing-api/currencies
CURRENCIES = [
    "USD",
    "GBP",
    "EUR",
    "CAD",
    "AUD",
    "INR",
    "SGD",
    "NZD",
    "CHF",
    "BRL",
    "MXN",
    "HKD",
    "ZAR",
    "SEK",
    "NOK",
    "DKK",
    "PLN",
    "AED",
]
BASE = "https://graph.facebook.com/v27.0"
HEADER = ("Account ID", "Campaign ID", "Campaign name", "Currency", "Budget type", "Budget")
MAX_ROWS = 200
MAX_PAGES = 100
MAX_CENTS = 2**53 - 1
ID = re.compile(r"(?!0+$)[0-9]{1,40}")


class ExportError(Exception):
    """Only fixed, operator-safe messages may reach the console."""


def _token(reference: str | None) -> str:
    if reference is None:
        token = os.getenv("META_ACCESS_TOKEN", "")
    else:
        if not re.fullmatch(r"op://[\w .-]+(?:/[\w .-]+){2,3}", reference):
            raise ExportError("Use an op://vault/item/field reference, never a literal token.")
        try:
            token = subprocess.run(
                ["op", "read", reference, "--no-newline"],
                env=op_environment(passive=False),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=OP_UNLOCK_TIMEOUT,
                check=True,
            ).stdout.decode("ascii")
        except OSError, subprocess.SubprocessError, UnicodeError:
            raise ExportError("Unlock 1Password and verify the specified token field.") from None
    if len(token) > 4096 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
        raise ExportError("Provide an ads_read access token via --token-ref or META_ACCESS_TOKEN.")
    return token


def _read(client: httpx.Client, url: str, **params: str) -> dict:
    # Graph errors and paging links can contain credentials. Never echo them.
    try:
        with client.stream("GET", url, params=params) as response:
            if response.status_code == 429 or response.status_code >= 500:
                raise ExportError("Meta is temporarily unavailable or rate limited. Retry later.")
            if response.status_code != 200:
                raise ExportError("Meta refused the read. Check account access and ads_read.")
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > 2_097_152:
                    raise ExportError("Meta returned an oversized page.")
            obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    except httpx.HTTPError:
        raise ExportError("Could not reach Meta securely. Check the network and retry.") from None
    except ValueError, RecursionError:
        raise ExportError("Meta returned malformed or ambiguous JSON.") from None
    if not isinstance(obj, dict) or "error" in obj:
        raise ExportError("Unexpected Graph API response. Check the app and token permissions.")
    return obj


def _amount(campaign: dict, field: str) -> int:
    raw = campaign.get(field, "0")
    if type(raw) is int:
        raw = str(raw)
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,16}", raw) or int(raw) > MAX_CENTS:
        raise ExportError("Expected campaign budgets in exact integer minor units.")
    return int(raw)


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable() or "\ufffd" in value:
        raise ExportError("A campaign name contains unsupported characters.")
    name = value.strip()
    if not 1 <= len(name) <= 200 or unicodedata.normalize("NFKC", name).lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        raise ExportError("Campaign names must be 1–200 characters and safe for spreadsheets.")
    return name


def _cursor(page: dict, seen: set[str], token: str) -> str | None:
    paging = page.get("paging", {})
    if not isinstance(paging, dict):
        raise ExportError("Invalid Meta paging information.")
    if "next" not in paging:
        return None
    # Use next only as a continuation signal. Reconstruct the same fixed-origin
    # GET with the opaque cursor even when the previous page had zero results.
    cursors = paging.get("cursors")
    after = cursors.get("after") if isinstance(cursors, dict) else None
    if (
        not isinstance(paging["next"], str)
        or not paging["next"]
        or not isinstance(after, str)
        or not re.fullmatch(r"[A-Za-z0-9_+/=.-]{1,2048}", after)
        or after in seen
        or token in after
    ):
        raise ExportError("Invalid or repeated Meta cursor. Retry the entire export.")
    seen.add(after)
    return after


def export(client: httpx.Client, account: str, currency: str, token: str) -> tuple[bytes, int, int]:
    """Validate the complete snapshot before making any output visible."""
    if not ID.fullmatch(account) or currency not in CURRENCIES:
        raise ExportError("Check the numeric account ID and supported currency.")
    account_url = f"{BASE}/act_{account}"
    info = _read(client, account_url, fields="id,account_id,currency")
    if info.get("id") != f"act_{account}" or info.get("account_id") != account:
        raise ExportError("Returned Meta ad account does not match the requested ID.")
    if info.get("currency") != currency:
        raise ExportError("Account currency differs from --currency. Check the account.")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(HEADER)
    seen: set[str] = set()
    cursors: set[str] = set()
    rows = skipped = 0
    params = {"fields": "id,account_id,name,daily_budget,lifetime_budget", "limit": "100"}
    for _ in range(MAX_PAGES):
        page = _read(client, account_url + "/campaigns", **params)
        if not isinstance(page.get("data"), list):
            raise ExportError("Campaign data was missing from Meta's response.")
        for item in page["data"]:
            if not isinstance(item, dict) or item.get("account_id") != account:
                raise ExportError("A campaign belongs to a different or unknown ad account.")
            campaign = item.get("id")
            if not isinstance(campaign, str) or not ID.fullmatch(campaign) or campaign in seen:
                raise ExportError("Invalid or duplicate campaign ID. Retry the entire export.")
            seen.add(campaign)
            daily = _amount(item, "daily_budget")
            lifetime = _amount(item, "lifetime_budget")
            if daily and lifetime:
                raise ExportError("A campaign has both daily and lifetime budgets.")
            if not daily and not lifetime:
                skipped += 1
                continue
            rows += 1
            if rows > MAX_ROWS:
                raise ExportError("Over 200 budget rows. The register requires a smaller export.")
            name = _name(item.get("name"))
            basis = "daily" if daily else "lifetime"
            whole, fraction = divmod(daily or lifetime, 100)
            writer.writerow([account, campaign, name, currency, basis, f"{whole}.{fraction:02}"])
        after = _cursor(page, cursors, token)
        if after is None:
            break
        params["after"] = after
    else:
        raise ExportError("Too many result pages. No partial export was written.")
    if not rows:
        raise ExportError("No positive campaign budgets found. Check for ad-set budgets.")
    data = stream.getvalue().encode("utf-8")
    if token.encode("ascii") in data:
        raise ExportError("The export contained a credential. Rotate the token before retrying.")
    return data, rows, skipped


def _save(path: Path, data: bytes) -> None:
    # Temporary files are private. Linking publishes all bytes at once and
    # fails if an existing file or symlink already occupies the destination.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
        temp.write(data)
        temp.close()
        os.link(temp.name, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=r"""Example
  uv run --python 3.14 --frozen --no-env-file python -m scripts.pull_meta_budgets \
    --account 123456 --currency USD --output current.csv --token-ref op://Agency/Meta/access_token

Use an ads_read token authorized for this account. Agency apps accessing other
clients' accounts may need Advanced Access. Supply META_ACCESS_TOKEN through a
secure environment if you omit --token-ref. Never pass a token as an argument.

Only GET requests go to graph.facebook.com. This captures up to 200 positive
campaign-level daily or lifetime budgets in the account currency. Campaigns
without these amounts are counted separately. It does not total ad-set budgets,
measure spend or change ads. Keep the CSV private and import it without opening
it in a spreadsheet, which may round long campaign IDs.
""",
    )
    parser.add_argument(
        "--account", required=True, help="Expected numeric ad account ID (or act_ID)"
    )
    parser.add_argument("--currency", required=True, choices=CURRENCIES, help="Expected currency")
    parser.add_argument("--output", required=True, type=Path, help="New private UTF-8 .csv file")
    parser.add_argument("--token-ref", help="1Password op://vault/item/field reference")
    args = parser.parse_args(argv)
    account = args.account.removeprefix("act_")
    try:
        if not ID.fullmatch(account):
            raise ExportError("Expected a numeric Meta ad account ID, optionally prefixed by act_.")
        if args.output.suffix.lower() != ".csv" or os.path.lexists(args.output):
            raise ExportError("Choose an unused .csv output filename.")
        token = _token(args.token_ref)
        with httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            follow_redirects=False,
            trust_env=False,
            timeout=15,
        ) as client:
            data, rows, skipped = export(client, account, args.currency, token)
        _save(args.output, data)
    except ExportError as exc:
        print(f"Export stopped. {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("Could not save a new CSV. Check the folder and filename.", file=sys.stderr)
        return 1
    print(f"Exported {rows} campaign budgets in {args.currency}.")
    if skipped:
        print(
            f"Skipped {skipped} campaigns with no positive campaign-level budget.", file=sys.stderr
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
