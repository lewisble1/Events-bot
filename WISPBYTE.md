# Deploying Events-bot on Wispbyte

This project starts from `main.py` and reads its Discord bot token from the `DISCORD_TOKEN` environment variable. The Wispbyte message `Exit code: 2` / `Out of memory: false` is a generic process-exit notice; by itself it does not identify the Python error. Check the earlier startup output for the actual traceback or launcher error.

## Configure the server

1. Upload or deploy the repository so the server's working directory contains `main.py` and `requirements.txt` at its top level.
2. Select a Python runtime that is **Python 3.10 or later**.
3. Install dependencies from the project root using Wispbyte's dependency/package installer, or run this in its console if supported:

   ```sh
   python -m pip install -r requirements.txt
   ```

4. Set the startup command to:

   ```sh
   python main.py
   ```

   If Wispbyte's console says it cannot find `main.py`, correct the server's working directory or include the path to the script in the command.

5. In Wispbyte's environment/startup variables, set:

   ```text
   DISCORD_TOKEN=your_actual_discord_bot_token
   ```

   Do not add quotes around the value unless the panel specifically requires them, and never put the real token in GitHub. `EVENTS_DB` is optional; the bot defaults to `events.db` in its working directory. If you set a custom database path, ensure its parent directory exists and the bot can write there.
6. Save the settings and start the server. Check the full console output from the beginning of startup, not only the final automatic-restart notice.

## Discord setup

- Create a bot application in the Discord Developer Portal and copy its bot token into Wispbyte's `DISCORD_TOKEN` variable.
- Invite it to the server with the `bot` and `applications.commands` OAuth scopes.
- Grant **Manage Events** and the channel permissions needed to post and edit the RSVP announcement (View Channel, Send Messages, and Embed Links). Users running `/event create` or `/event cancel` also need Manage Events.
- This bot uses default gateway intents; it does not require enabling privileged message-content or member intents for the features in this code.

## If startup still exits

1. Disable rapid automatic restarts temporarily if the panel allows it, so the first failure is readable.
2. Look above the exit-code line for `Traceback`, `ModuleNotFoundError`, `SyntaxError`, or the bot's own `Set the DISCORD_TOKEN...` message. Copy the full traceback and the startup command; redact tokens and other secrets.
3. For `ModuleNotFoundError`, ensure the dependency install completed in the same Python environment used by the startup command. This repository's dependencies are listed in `requirements.txt` (`discord.py` 2.x and `python-dotenv`).
4. For a missing-token message, set `DISCORD_TOKEN` in Wispbyte's environment variables and restart.
5. For a missing-file error, verify the working directory and that `main.py` was uploaded at the expected path.
6. For a Discord login error, check that the token is current and has no extra whitespace. Regenerate it in the Developer Portal if it was exposed; update Wispbyte's variable, not a committed file.
7. For permission errors after the bot starts, check the bot's server and channel permissions.

The SQLite database stores events and attendees. Keep `events.db` on storage that persists across restarts/redeploys if you want to retain them. Do not share the database or logs if they contain private server/user information.
