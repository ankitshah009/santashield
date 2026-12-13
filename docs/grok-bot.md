# Check a gift order with Grok Bot

Evergreen Toys quoted **$500 for 100 toys**. The total at checkout is still $500. Did the payee change?

[Open the SantaShield demo](https://santashield.vercel.app/grok) to copy the connector URL and prompt or test a tool directly. The page calls the MCP server. To see Grok Bot make the call, connect it below.

[![SantaShield flags a one-digit payee change beside the settings and prompt for Grok Bot.](grok-bot.jpg)](https://santashield.vercel.app/grok)

## Connect once

In the [Grok Bot desktop app](https://docs.grok.com/grok-bot/computer-and-apps), open **Connect apps → Add a custom connector**. Enter **SantaShield**, select **Remote HTTPS**, paste the server URL and choose **Add plugin**.

```text
https://santashield.vercel.app/mcp
```

Leave headers and OAuth fields empty. This public, stateless server accepts only named fictional examples. It needs no API key, workspace code or vault access. Keep real order details out of the chat.

## Run two checks

Send these prompts separately in the connected Bot’s chat. A [Grok Bot prompt link](https://docs.grok.com/grok-bot/deep-links) can prefill an empty message box. You still need to add the connector and press Send.

> Call SantaShield’s `check_gift_order` with `{"scenario":"payee"}`. For NP-042, show the decision, the approved account and the checkout account. Then call the same tool with `{"scenario":"original"}`. If either call fails, say so. Do not place an order.

The first check should return **BLOCKED**. The account changed from `NP-1225` to `NP-1226`. The second should return **MATCH**.

> Call SantaShield’s `check_campaign_budget` with `{"scenario":"overrun"}`. Compare the approved lifetime budget with the publisher’s saved budget. Report the difference. Then call the same tool with `{"scenario":"original"}`. Do not launch an ad.

Expect **BLOCKED** for $50,000 against $5,000 approved, a $45,000 difference. The original should return **MATCH**. A match reports agreement on the fields checked. Neither tool can spend money.

| Tool | Available scenarios |
| --- | --- |
| `check_gift_order` | `payee`, `monthly`, `extra_zero`, `original` |
| `check_campaign_budget` | `overrun`, `original` |

## Verify the call

Enable **Developer mode** in Grok Bot desktop settings and open **View logs**. Check for a successful `tools/call` with the requested tool and scenario. A chat answer alone cannot establish that the tool ran. If the team blocks custom connectors, ask the administrator about the MCP policy. [Grok Bot documents the supported transports and logs](https://docs.grok.com/grok-bot/mcp).

## Reproduce the Grok API check

On December 12, 2026, a live Grok 4.7 request made one [remote MCP call](https://docs.grok.com/developers/tools/remote-mcp) to the public deployment. The tool reported a changed payee on NP-042. The approved account was `NP-1225`, checkout proposed `NP-1226` and the decision was `BLOCKED`. The tool also reported `synthetic: true` and `executed: false`.

To repeat this optional test, set `XAI_API_KEY` in your shell or in the ignored root `.env`. Run this command from the repository root. It uses xAI credits.

```bash
uv run --python 3.14 --frozen --no-env-file python -m scripts.check_grok --live
```

The [checker](../scripts/check_grok.py) requires a completed response with a single matching tool call, the expected arguments and a direct result containing the exact account change. Model prose alone fails. This verifies the Grok API path. Check the native Grok Bot logs separately when you send the prompt in the app.

## Try the signed handoff

The Bot’s command connectors run on its cloud computer. To sign on your Mac, follow the [desktop playbook](../preview/PLAYBOOK.md), run `./preview/run` and open [the review page](http://127.0.0.1:8130). Restore the $5,000 ad, select **Authorize with 1Password**, then download **Receipt**. The local service uses the 1Password CLI to read the configured signing field. The public MCP server has no path to it.

Two other integrations serve different purposes. The optional [1Password connector for Grok Bot](https://support.1password.com/1password-grok-bot/) fills approved website logins from supported personal vaults. The desktop **Draft with Grok** action sends a fictional request to the xAI API and uses xAI credits. Neither is required for the public checks.
