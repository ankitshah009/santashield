# SantaShield on stage

**One job. Sign only the version the team approved.**

Before the slot, rehearse **Santa’s reroute** at [the Grok workshop](http://127.0.0.1:8127) with `./demo xai local`. Confirm **Grok API · Local key**. Press **R** for a fresh session and **F** for presentation mode. In another tab, keep the [offline workshop](http://127.0.0.1:8125) running with `./demo local local`. Have the captioned Grok recording ready.

## 60 seconds at the workshop

| Time | Action | Say |
| --- | --- | --- |
| 0–8s | Point to **Santa’s reroute** | “The sleigh leaves in ten minutes. Santa wants to redirect $500 for a hundred toys. Would you send it?” |
| 8–22s | **Verify order** | “Grok flags the pressure in the message. SantaShield checks the order against the ledger. A look-alike address. An account ending in six instead of five. Zero signing requests.” |
| 22–38s | **Rescue original order** | “Blocking the scam still leaves a hundred toys stranded. So the agent discards that email, retrieves the approved order and checks it again.” |
| 38–52s | **Change one digit** | “A temporary local key signed the release. I’ll change one digit on a copy. Watch the browser reject the signature.” |
| 52–60s | **Restore digit** | “The original still verifies. One scam stopped. A hundred toys back on the sleigh.” |

Wait for each result. **Space** advances through these four actions. All orders are fictional. No money or goods move.

## 25-second commercial close

Open **Campaign check** with **New claim** selected. Point at **SHIP** and the highlighted promise.

> “Same problem at a media agency. This sample Aubric review says Ship. Then someone added ‘Guaranteed delivery by Christmas.’ Would you spend $5,000 on that version?”

Click **Check against approval**. Pause on **Fresh review required**. Click **Restore & recheck → Confirm & sign**.

> “Only the original earns a signature. Before upload, the buyer can check the final files and settings offline. Nothing was published.”

Show **Download manifest**. The [offline verifier](../scripts/verify_launch.py) checks final files against an independently trusted signer key. Live Aubric lookup is optional and read-only. This rehearsal uses a sample record and a temporary signing key. For the [desktop campaign demo](../preview/PLAYBOOK.md), use `./preview/run` to require 1Password at activation and finance closeout.

## If the judges want a turn

Press **J** in the workshop. Choose **One digit off**. Let a judge pick any final digit except five. Keep the innocent message. Click **Test with Grok API**. Compare Grok’s response with **Workshop rules**. Even a safe message cannot authorize the changed account.

For a spending hold, close the challenge and choose **Rush order → Verify order**. Show $2,400 against the $1,000 limit.

## Fallback

If Grok stalls, switch tabs and say, “I’m switching to local rules. The recorded run uses Grok.” For a 30-second slot, use the offline workshop, show the block, rescue and one-digit test, then stop. The unpacked judge packet’s **START-HERE.html** works offline.
