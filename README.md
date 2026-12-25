# FAQ Bot

A small Discord bot with a clean FAQ command and bot-update announcements.

## Features

- `/faq1` — shows the FAQ embed.
- `/information` — compatibility alias for `/faq1`.
- `/announce-update` — lets server managers post a formatted bot update.

`/faq1` and `/information` only work in a channel named `faq` (or `faqs`) unless `FAQ_CHANNEL_ID` is set.
Updates are posted in `bot-updates` or `announcements` unless `BOT_UPDATES_CHANNEL_ID` is set.

## Requirements

- Python 3.10 or later
- A Discord application and bot token

## Setup

1. Create an application and bot in the Discord Developer Portal.
2. Invite the bot with the `bot` and `applications.commands` scopes.
3. Create a `faq` channel and a `bot-updates` channel.
4. Install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

5. Set `DISCORD_TOKEN` in your shell or deployment environment.
6. Start the bot:

   ```bash
   python main.py
   ```

## Environment

```text
DISCORD_TOKEN=
FAQ_CHANNEL_ID=
BOT_UPDATES_CHANNEL_ID=
```

Channel IDs are optional. If used, enable Discord Developer Mode, copy the channel ID, and set the matching environment variable.
