# SantaShield

**Stop the scam. Save the shipment.**

SantaShield has one job. It checks that the action about to be signed matches the version a team approved.

## The live demo

A blizzard grounds Santa’s sleigh. A message asks the workshop to redirect $500 for 100 toys. Can you spot the two changed characters?

Grok flags suspicious wording and quotes the message. SantaShield catches a look-alike sender and a one-digit account change. The request stops before signing. Blocking it still leaves the toys stranded, so the agent retrieves the original order from the workshop ledger, checks it again and signs the release. Change a digit on a copy and the browser rejects the signature.

Try **Judge challenge → One digit off**. Keep the message ordinary. Even if Grok calls the text safe, the changed account still fails. The agent can also process the inbox, hold a $2,400 order for review and prevent duplicate releases within the session.

## Why it matters after Christmas

A media buyer has a $5,000 holiday ad with a sample Aubric **Ship** recommendation. Someone adds “Guaranteed delivery by Christmas” after review. **Campaign check** holds the changed copy. Restore the approved draft, recheck and confirm to sign a manifest. An offline verifier checks the final image, copy and launch settings against that record using a trusted public key.

## What runs

The workshop recording uses the live Grok API and a temporary local Ed25519 key. The optional 1Password CLI integration retrieves a signing secret after approval. Live vault verification is deferred. The campaign uses a fictional approval record. An optional read-only Aubric API lookup can recheck an existing verdict at review and signing. The media owner supplies the hashes and launch settings.

The examples are fictional. No payment, shipment, ad publication or media spend occurs.
