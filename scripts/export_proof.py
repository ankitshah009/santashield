"""Turn an unmodified SantaShield JSON receipt into a portable integrity demonstration."""

import argparse
import base64
import json
from pathlib import Path

from santashield.verify import _unique, verify_receipt

STATIC = Path(__file__).resolve().parents[1] / "santashield" / "static"

PAGE = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>SantaShield · Signed dispatch</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f9f6ee;color:#123f3a;font:17px/1.5 system-ui,sans-serif}
header{background:#0b3534 url(data:image/svg+xml;base64,ARTWORK) center/cover;color:#fff5dc;
padding:44px 8%;font:bold clamp(28px,4.5vw,60px) Georgia,serif;letter-spacing:-.04em}
main{margin:36px auto;padding:0 16px;max-width:680px}
article{background:#fffef9;border-radius:20px;padding:26px clamp(16px,4vw,38px);
box-shadow:0 5px 16px #19251812;border:1px solid #d7dacc;overflow:hidden;position:relative}
article:before{content:"";position:absolute;inset:0 0 auto;height:7px;
background:repeating-linear-gradient(-48deg,#c94a3b 0 11px,transparent 11px 20px,#22675a 20px 31px,transparent 31px 40px)}
h1{font:700 clamp(28px,5vw,40px) Georgia,serif;margin:8px 0 18px;letter-spacing:-.04em}
small{font-size:13px;letter-spacing:.08em;font-weight:700}
.row{display:flex;justify-content:space-between;align-items:center;gap:15px;
padding:11px 0;border-top:1px dashed #d6dbcc}
input{width:55%;max-width:200px;text-align:right;font:bold 18px monospace;padding:7px;
border:1px solid #b7beb4;border-radius:8px;color:inherit;background:#fff}
strong{overflow-wrap:anywhere;text-align:right}
#status{background:#dcf4e3;border-radius:12px;font-weight:700;padding:14px 16px;margin-top:14px}
#status.bad{color:#90271e;background:#ffdfd5}
#status.unknown{color:#704006;background:#ffedc6}
button{cursor:pointer;padding:13px 16px;color:white;background:#13453e;font:inherit;font-weight:650;border:0;border-radius:12px;margin-top:12px}
button:first-of-type{background:#b23529;margin-right:6px}
p,details{font-size:14px;color:#526460}summary{cursor:pointer;font-weight:700}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}
@media(max-width:600px){header{padding:26px 5%;background-position:29% 50%}main{margin:18px auto}}
</style>
<header>SantaShield</header><main>
<article><small id="tag">SIGNED DISPATCH · SANDBOX</small>
<h1>Can you break the seal?</h1>
<p>This is a copy of a signed toy order. Change the last account digit and watch your own browser check the signature. No server or sign-in needed.</p>
<div class="row">Supplier<strong id="supplier"></strong></div>
<div class="row">Toys<strong id="qty"></strong></div>
<div class="row">Amount<strong id="amount"></strong></div>
<div class="row"><label for="account">Account</label><input id="account" maxlength="100" autocomplete="off" spellcheck="false"></div>
<div id="status" class="unknown" role="status">Waiting for browser verification…</div>
<button id="change">Change one digit</button><button id="restore">Restore original</button>
<p>Ed25519 checks the signed fields against the included public key. A trusted, independent copy of the key is required to establish the signer’s identity.</p>
<details><summary>Inspect the original signed receipt</summary><pre id="json"></pre></details>
</article></main>
<script>
const receipt=RECEIPT_DATA;
const byId=id=>document.getElementById(id);
const account=byId('account'), statusBox=byId('status'), order=receipt.payload;
byId('tag').textContent=order.shipment+' · SIGNED DISPATCH · SANDBOX';
byId('supplier').textContent=order.supplier;
byId('qty').textContent=order.quantity;
byId('amount').textContent='$'+(order.amount_cents/100).toFixed(2);
byId('json').textContent=JSON.stringify(receipt,null,2);
const bytes=hex=>Uint8Array.from(hex.match(/../g),p=>parseInt(p,16));
let version=0;
async function verify(){
 const count=++version;
 try{
  const copy={...order,account:account.value};
  const text=JSON.stringify(copy,Object.keys(copy).sort()).replace(/[^ -~]/g,c=>
    String.fromCharCode(92)+'u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
  const key=await crypto.subtle.importKey('raw',bytes(receipt.public_key),'Ed25519',false,['verify']);
  const ok=await crypto.subtle.verify('Ed25519',key,bytes(receipt.signature),new TextEncoder().encode(text));
  if(count!==version)return;
  statusBox.className=ok?'good':'bad';
  statusBox.textContent=ok?'✓ Valid signature. All signed fields match.':'✕ Invalid signature. The copy has changed.';
 }catch{
  statusBox.className='unknown';
  statusBox.textContent='Verification unavailable. Open this file in a current version of Chrome.';
 }
}
byId('restore').onclick=()=>{account.value=order.account;verify()};
byId('change').onclick=()=>{account.value=order.account.slice(0,-1)+(order.account.endsWith('6')?'7':'6');verify()};
account.oninput=verify;
byId('restore').click();
</script></html>"""


def export(receipt: dict) -> str:
    if not verify_receipt(receipt):
        raise ValueError("Input is not a valid signed receipt")
    data = json.dumps(receipt, ensure_ascii=True).replace("<", r"\u003c")
    art = base64.b64encode((STATIC / "north.svg").read_bytes()).decode("ascii")
    return PAGE.replace("ARTWORK", art).replace("RECEIPT_DATA", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    if args.receipt.suffix != ".json" or args.receipt.stat().st_size > 65_536:
        raise SystemExit("Choose a small .json receipt.")
    destination = args.receipt.with_suffix(".html")
    parsed = json.loads(args.receipt.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    destination.write_text(export(parsed), encoding="utf-8")
    print(destination)
