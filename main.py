import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv


load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("events_bot")
DB = os.getenv("EVENTS_DB", "events.db")


def parse_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime; values without a timezone are UTC."""
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("Use ISO-8601, for example 2026-12-10T18:00 or 2026-12-10T18:00-05:00.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def setup_database() -> None:
    with sqlite3.connect(DB) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                event_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                location TEXT NOT NULL,
                start_time TEXT NOT NULL,
                channel_id INTEGER,
                reminder_sent INTEGER NOT NULL DEFAULT 0,
                UNIQUE(guild_id, event_id)
            )"""
        )


class EventsBot(commands.Bot):
    async def setup_hook(self) -> None:
        setup_database()
        synced = await self.tree.sync()
        log.info("Synced %d application command(s)", len(synced))


intents = discord.Intents.default()
bot = EventsBot(command_prefix="!", intents=intents)
event_group = app_commands.Group(name="event", description="Manage server events")


@event_group.command(name="create", description="Create a scheduled Discord event")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_events=True)
@app_commands.default_permissions(manage_events=True)
@app_commands.describe(
    title="Event title (up to 100 characters)",
    start="ISO-8601 date/time; timezone optional (defaults to UTC)",
    duration="Duration in minutes",
    location="Event location",
    description="Optional event description",
)
async def create_event(
    interaction: discord.Interaction,
    title: str,
    start: str,
    duration: app_commands.Range[int, 5, 1440],
    location: str,
    description: str | None = None,
) -> None:
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    if guild is None:
        await interaction.followup.send("Use this command in a server.", ephemeral=True)
        return

    title = title.strip()
    location = location.strip()
    description = description.strip() if description else None
    if not title or len(title) > 100:
        await interaction.followup.send("The title must be between 1 and 100 characters.", ephemeral=True)
        return
    if not location or len(location) > 100:
        await interaction.followup.send("The location must be between 1 and 100 characters.", ephemeral=True)
        return
    if description and len(description) > 1000:
        await interaction.followup.send("The description cannot exceed 1,000 characters.", ephemeral=True)
        return

    try:
        start_time = parse_datetime(start)
    except ValueError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return
    if start_time <= datetime.now(timezone.utc):
        await interaction.followup.send("The event must start in the future.", ephemeral=True)
        return

    end_time = start_time + timedelta(minutes=duration)
    try:
        event = await guild.create_scheduled_event(
            name=title,
            description=description,
            start_time=start_time,
            end_time=end_time,
            entity_type=discord.EntityType.external,
            location=location,
            privacy_level=discord.PrivacyLevel.guild_only,
            reason=f"Scheduled by {interaction.user} ({interaction.user.id})",
        )
    except discord.Forbidden:
        await interaction.followup.send("I need the **Manage Events** permission to create events.", ephemeral=True)
        return
    except discord.HTTPException:
        log.exception("Discord rejected event creation")
        await interaction.followup.send("Discord could not create that event. Check the details and try again.", ephemeral=True)
        return

    try:
        with sqlite3.connect(DB) as con:
            con.execute(
                """INSERT OR REPLACE INTO events
                   (guild_id, event_id, title, description, location, start_time, channel_id, reminder_sent)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0)""",
                (guild.id, event.id, title, description, location, start_time.isoformat(), interaction.channel_id),
            )
    except sqlite3.Error:
        log.exception("Event %s was created but could not be saved to the local database", event.id)
        await interaction.followup.send(
            f"Created **{title}**, but couldn't save it for listing/reminders. Event ID: `{event.id}`.",
            ephemeral=True,
        )
        return

    embed = discord.Embed(title=f"📅 {title}", description=description, color=discord.Color.blurple())
    embed.add_field(name="Location", value=location, inline=True)
    embed.add_field(name="Starts", value=f"<t:{int(start_time.timestamp())}:F>", inline=True)
    embed.add_field(name="Duration", value=f"{duration} minutes", inline=True)
    embed.add_field(name="Discord event", value=f"[View event]({event.url})", inline=False)
    await interaction.followup.send(embed=embed, ephemeral=True)


@event_group.command(name="list", description="Show upcoming events")
@app_commands.guild_only()
async def list_events(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return

    try:
        with sqlite3.connect(DB) as con:
            rows = con.execute(
                """SELECT event_id, title, start_time, location
                   FROM events WHERE guild_id = ?""",
                (guild.id,),
            ).fetchall()
    except sqlite3.Error:
        log.exception("Could not read events from the database")
        await interaction.response.send_message("I couldn't load events right now. Please try again.", ephemeral=True)
        return

    now = datetime.now(timezone.utc)
    upcoming = []
    for event_id, title, start, location in rows:
        try:
            start_time = parse_datetime(start)
        except (TypeError, ValueError):
            log.warning("Skipping event %s with invalid stored start time %r", event_id, start)
            continue
        if start_time > now:
            upcoming.append((start_time, event_id, title, location))
    upcoming.sort(key=lambda item: item[0])

    if not upcoming:
        await interaction.response.send_message("There are no upcoming events.", ephemeral=True)
        return

    embed = discord.Embed(title="📅 Upcoming Events", color=discord.Color.blurple())
    for start_time, event_id, title, location in upcoming[:25]:
        embed.add_field(
            name=title[:256],
            value=(
                f"**When:** <t:{int(start_time.timestamp())}:F>\n"
                f"**Location:** {(location or 'Not set')[:500]}\n"
                f"**ID:** `{event_id}`"
            ),
            inline=False,
        )
    if len(upcoming) > 25:
        embed.set_footer(text=f"Showing 25 of {len(upcoming)} upcoming events")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@event_group.command(name="cancel", description="Cancel an upcoming event by its ID")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_events=True)
@app_commands.default_permissions(manage_events=True)
@app_commands.describe(event_id="The event ID shown by /event list")
async def cancel_event(interaction: discord.Interaction, event_id: str) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return
    if not event_id.isdecimal():
        await interaction.response.send_message("Event ID must contain only digits.", ephemeral=True)
        return

    try:
        with sqlite3.connect(DB) as con:
            row = con.execute(
                "SELECT title FROM events WHERE event_id = ? AND guild_id = ?",
                (int(event_id), guild.id),
            ).fetchone()
        if row is None:
            await interaction.response.send_message("Event not found in this server.", ephemeral=True)
            return

        events = await guild.fetch_scheduled_events()
        event = next((item for item in events if item.id == int(event_id)), None)
        if event is None:
            await interaction.response.send_message("That event no longer exists on Discord.", ephemeral=True)
            with sqlite3.connect(DB) as con:
                con.execute("DELETE FROM events WHERE event_id = ? AND guild_id = ?", (int(event_id), guild.id))
            return
        if event.status != discord.EventStatus.scheduled:
            await interaction.response.send_message("Only upcoming scheduled events can be cancelled.", ephemeral=True)
            return
        await event.delete(reason=f"Cancelled by {interaction.user} ({interaction.user.id})")
        with sqlite3.connect(DB) as con:
            con.execute("DELETE FROM events WHERE event_id = ? AND guild_id = ?", (int(event_id), guild.id))
    except discord.Forbidden:
        await interaction.response.send_message("I need the **Manage Events** permission to cancel events.", ephemeral=True)
        return
    except discord.HTTPException:
        log.exception("Could not cancel scheduled event")
        await interaction.response.send_message("Discord could not cancel that event. Please try again.", ephemeral=True)
        return
    except sqlite3.Error:
        log.exception("Could not update event database while cancelling event %s", event_id)
        await interaction.response.send_message("The event action failed because the local database is unavailable.", ephemeral=True)
        return

    await interaction.response.send_message(f"Cancelled **{row[0]}**.", ephemeral=True)


@tasks.loop(seconds=30)
async def event_reminders() -> None:
    now = datetime.now(timezone.utc)
    try:
        with sqlite3.connect(DB) as con:
            rows = con.execute(
                """SELECT event_id, title, start_time, channel_id, guild_id
                   FROM events WHERE reminder_sent = 0 AND channel_id IS NOT NULL"""
            ).fetchall()
    except sqlite3.Error:
        log.exception("Could not load events for reminders")
        return

    for event_id, title, start, channel_id, guild_id in rows:
        try:
            start_time = parse_datetime(start)
        except (TypeError, ValueError):
            log.warning("Skipping reminder for event %s with invalid start time %r", event_id, start)
            continue
        remaining = (start_time - now).total_seconds()
        if not 0 < remaining <= 1800:
            continue

        channel = bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await bot.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                log.warning("Unable to access reminder channel %s for event %s", channel_id, event_id)
                continue
        try:
            minutes = max(1, int((remaining + 59) // 60))
            await channel.send(
                f"⏰ **Reminder:** **{title}** starts in about {minutes} minute(s)!\n"
                f"Starts: <t:{int(start_time.timestamp())}:F>"
            )
            with sqlite3.connect(DB) as con:
                con.execute(
                    "UPDATE events SET reminder_sent = 1 WHERE event_id = ? AND guild_id = ?",
                    (event_id, guild_id),
                )
        except discord.HTTPException:
            log.exception("Could not send reminder for event %s", event_id)
        except sqlite3.Error:
            log.exception("Could not mark reminder sent for event %s", event_id)


@event_reminders.before_loop
async def before_reminders() -> None:
    await bot.wait_until_ready()


@bot.event
async def on_ready() -> None:
    if not event_reminders.is_running():
        event_reminders.start()
    log.info("Logged in as %s", bot.user)


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need the **Manage Events** permission to do that."
    else:
        log.error("Application command failed", exc_info=(type(error), error, error.__traceback__))
        message = "Something went wrong while running that command. Please try again."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


bot.tree.add_command(event_group)


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set the DISCORD_TOKEN environment variable before starting the bot.")
    bot.run(token)
