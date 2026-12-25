# Deploying FAQ Bot on Wispbyte

This project starts from `main.py` and reads its Discord bot token from the `DISCORD_TOKEN` environment variable.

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
   GUILD_ID=your_discord_server_id
   ```

   `GUILD_ID` is optional, but recommended for immediate slash-command updates. Enable Developer Mode in Discord to copy the server ID.

   Do not add quotes around the value unless the panel specifically requires them, and never put the real token in GitHub.
6. Save the settings and start the server. Check the full console output from the beginning of startup, not only the final automatic-restart notice.

## Discord setup

- Create a bot application in the Discord Developer Portal and copy its bot token into Wispbyte's `DISCORD_TOKEN` variable.
- Invite it to the server with the `bot` and `applications.commands` OAuth scopes.
- Create a `faq` channel and a `bot-updates` channel.
- Grant the bot View Channel, Send Messages, and Embed Links in those channels.
- `/faq1` shows the FAQ embed.
- `/announce-update` requires the Manage Server permission.
- Default gateway intents are sufficient.

## If startup still exits

1. Disable rapid automatic restarts temporarily if the panel allows it, so the first failure is readable.
2. Look above the exit-code line for `Traceback`, `ModuleNotFoundError`, `SyntaxError`, or the bot's own `Set the DISCORD_TOKEN...` message. Copy the full traceback and the startup command; redact tokens and other secrets.
3. For `ModuleNotFoundError`, ensure the dependency install completed in the same Python environment used by the startup command. This repository's dependencies are listed in `requirements.txt` (`discord.py` 2.x and `python-dotenv`).
4. For a missing-token message, set `DISCORD_TOKEN` in Wispbyte's environment variables and restart.
5. For a missing-file error, verify the working directory and that `main.py` was uploaded at the expected path.
6. For a Discord login error, check that the token is current and has no extra whitespace. Regenerate it in the Developer Portal if it was exposed; update Wispbyte's variable, not a committed file.
7. For permission errors after the bot starts, check the bot's server and channel permissions.
