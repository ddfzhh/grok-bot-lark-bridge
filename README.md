# grok-bot-lark-bridge

Forwards Lark (Larksuite) messages to your agent's webhook.

When someone @mentions the bot in a group, or the owner sends it a direct message, the bridge:

1. adds a reaction
2. collects recent messages from that chat or thread
3. POSTs the event to your webhook

Your agent sends the reply through the Lark API. Every 30 seconds the bridge also checks recent chats for messages the live connection missed, and forwards each one only once.

## Setup (Windows)

1. Install Python 3, then in this folder run `python -m venv venv` and `venv\Scripts\pip install -r requirements.txt`.
2. Copy `config.example.json` to `config.json`. Set your Lark app id, bot id, owner id, owner DM chat id, and webhook URL.
3. Double-click `Save-Lark-App-Secret.cmd` and paste the Lark app secret.
4. Double-click `Save-Webhook-Secret.cmd` and paste the webhook secret.
5. In PowerShell, run `Register-BridgeTask.ps1` so it starts at logon. Run `Start-Bridge-Now.cmd` to start it now. `Stop-Bridge.ps1` stops it.

You can also set the environment variables below and run `python bridge.py`.

## Environment

The Windows scripts set these from encrypted files:

- `LARK_APP_SECRET`
- `WEBHOOK_SECRET`

Optional: `BRIDGE_LOG` is a log file path. The launcher sets it to `logs\bridge.log`.

`config.json` can include a `names` map (`{"ou_...": "Ada"}`) so chat history shows display names.

Look at `logs\bridge.log`. You should see "ws connected" and, for each forwarded message, a line starting with "fwd".
