# Discord Events Bot

A Discord bot for creating, listing, and cancelling scheduled server events with slash commands.

## Features

- `/event create` — schedule an external event with a title, start time, location, and optional description/end time.
- `/event list` — show upcoming scheduled events.
- `/event cancel` — cancel an upcoming event by its ID.
- Datetimes accept ISO-8601 values. If no timezone is included, UTC is used. For example: `2026-12-25T18:30`, `2026-12-25T18:30Z`, or `2026-12-25T18:30-05:00`.

## Requirements

- Python 3.10 or later
- A Discord application and bot token
- The bot invited to your server with the **Manage Events** permission (and permission to use application commands)

## Setup

1. Create a Discord application and add a bot user in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Invite the bot to your server using the OAuth2 URL Generator. Select the `bot` and `applications.commands` scopes, and grant **Manage Events**.
3. Create and activate a virtual environment, then install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
   pip install -r requirements.txt
   ```

4. Set the bot token as an environment variable. Do not commit the real token:

   ```bash
   export DISCORD_TOKEN="your-bot-token"  # Windows PowerShell: $env:DISCORD_TOKEN="your-bot-token"
   ```

5. Start the bot:

   ```bash
   python main.py
   ```

The bot synchronizes its application commands on startup. Global command updates can take some time to become visible in Discord.

## Permissions and access

Creating and cancelling events require the user to have **Manage Events**. The bot itself also needs **Manage Events** in the server. Listing events is available to server members, subject to Discord's event visibility and the bot's permissions.

## Notes

- Start times must be in the future, and an optional end time must be later than the start time.
- Event titles and locations are limited to 100 characters; descriptions are limited to 1,000 characters.
- The `/event list` response shows up to 25 upcoming events.
- Keep `DISCORD_TOKEN` secret. If it is exposed, regenerate it in the Developer Portal immediately.
