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
PHASES = tuple(f"Phase {number}" for number in range(1, 6))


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
                message_id INTEGER,
                UNIQUE(guild_id, event_id)
            )"""
        )
        # Migrate databases created by earlier versions of the bot.
        columns = {row[1] for row in con.execute("PRAGMA table_info(events)")}
        if "message_id" not in columns:
            con.execute("ALTER TABLE events ADD COLUMN message_id INTEGER")
        con.execute(
            """CREATE TABLE IF NOT EXISTS event_attendees (
                guild_id INTEGER NOT NULL,
                event_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                phase TEXT NOT NULL DEFAULT 'Phase 1',
                PRIMARY KEY (guild_id, event_id, user_id)
            )"""
        )


def get_attendees(guild_id: int, event_id: int) -> list[tuple[int, str, str]]:
    with sqlite3.connect(DB) as con:
        return con.execute(
            """SELECT user_id, username, phase FROM event_attendees
               WHERE guild_id = ? AND event_id = ? ORDER BY phase, username COLLATE NOCASE""",
            (guild_id, event_id),
        ).fetchall()


def build_event_embed(guild_id: int, event_id: int) -> discord.Embed | None:
    with sqlite3.connect(DB) as con:
        row = con.execute(
            """SELECT title, description, location, start_time FROM events
               WHERE guild_id = ? AND event_id = ?""",
            (guild_id, event_id),
        ).fetchone()
    if row is None:
        return None

    title, description, location, start = row
    attendees = get_attendees(guild_id, event_id)
    phase_counts = {phase: 0 for phase in PHASES}
    for _, _, phase in attendees:
        phase_counts[phase] = phase_counts.get(phase, 0) + 1
    phase_summary = " · ".join(f"{phase}: **{count}**" for phase, count in phase_counts.items())

    try:
        start_time = parse_datetime(start)
        starts_text = f"<t:{int(start_time.timestamp())}:F> · <t:{int(start_time.timestamp())}:R>"
    except (TypeError, ValueError):
        starts_text = "Time unavailable"

    embed = discord.Embed(
        title=f"📅 {title}",
        description=description or "Join with the button below, then choose the phase you are in.",
        color=discord.Color.blurple(),
    )
    embed.add_field(name="📍 Location", value=(location or "Not set")[:1024], inline=True)
    embed.add_field(name="🕒 Starts", value=starts_text, inline=True)
    embed.add_field(name=f"👥 Attending ({len(attendees)})", value=phase_summary[:1024], inline=False)
    embed.set_footer(text="Use the buttons below to RSVP, view attendees, or update your phase.")
    return embed


async def refresh_event_message(guild_id: int, event_id: int) -> None:
    with sqlite3.connect(DB) as con:
        row = con.execute(
            "SELECT channel_id, message_id FROM events WHERE guild_id = ? AND event_id = ?",
            (guild_id, event_id),
        ).fetchone()
    if row is None or row[0] is None or row[1] is None:
        return
    channel = bot.get_channel(row[0])
    if channel is None:
        try:
            channel = await bot.fetch_channel(row[0])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            log.warning("Could not retrieve event announcement channel %s", row[0])
            return
    try:
        message = await channel.fetch_message(row[1])
        embed = build_event_embed(guild_id, event_id)
        if embed is not None:
            await message.edit(embed=embed, view=EventControls(guild_id, event_id))
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, AttributeError):
        log.exception("Could not refresh event announcement for %s", event_id)


class EventsBot(commands.Bot):
    async def setup_hook(self) -> None:
        setup_database()
        with sqlite3.connect(DB) as con:
            events = con.execute(
                "SELECT guild_id, event_id, message_id FROM events WHERE message_id IS NOT NULL"
            ).fetchall()
        for guild_id, event_id, message_id in events:
            self.add_view(EventControls(guild_id, event_id), message_id=message_id)
        synced = await self.tree.sync()
        log.info("Synced %d application command(s); restored %d event view(s)", len(synced), len(events))


intents = discord.Intents.default()
bot = EventsBot(command_prefix="!", intents=intents)
event_group = app_commands.Group(name="event", description="Manage server events")


class PhaseSelect(discord.ui.Select):
    def __init__(self, guild_id: int, event_id: int):
        self.guild_id = guild_id
        self.event_id = event_id
        super().__init__(
            placeholder="Choose your event phase",
            min_values=1,
            max_values=1,
            options=[discord.SelectOption(label=phase, value=phase) for phase in PHASES],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        with sqlite3.connect(DB) as con:
            cursor = con.execute(
                """UPDATE event_attendees SET phase = ?
                   WHERE guild_id = ? AND event_id = ? AND user_id = ?""",
                (self.values[0], self.guild_id, self.event_id, interaction.user.id),
            )
        if cursor.rowcount == 0:
            await interaction.response.send_message("Join the event before choosing a phase.", ephemeral=True)
            return
        await interaction.response.edit_message(content=f"Your phase is now **{self.values[0]}**.", view=None)
        await refresh_event_message(self.guild_id, self.event_id)


class PhasePicker(discord.ui.View):
    def __init__(self, guild_id: int, event_id: int):
        super().__init__(timeout=120)
        self.add_item(PhaseSelect(guild_id, event_id))


class AttendeePager(discord.ui.View):
    PAGE_SIZE = 20

    def __init__(self, guild_id: int, event_id: int, attendees: list[tuple[int, str, str]], page: int = 0):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.event_id = event_id
        self.attendees = attendees
        self.page = page
        self.previous.disabled = page <= 0
        self.next.disabled = (page + 1) * self.PAGE_SIZE >= len(attendees)

    def make_embed(self) -> discord.Embed:
        pages = max(1, (len(self.attendees) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        embed = discord.Embed(
            title="👥 Event attendees",
            description=f"{len(self.attendees)} member(s) attending · Page {self.page + 1}/{pages}",
            color=discord.Color.green(),
        )
        start = self.page * self.PAGE_SIZE
        page_attendees = self.attendees[start : start + self.PAGE_SIZE]
        if not page_attendees:
            embed.add_field(name="No attendees yet", value="Be the first to RSVP using **Attend / Leave**.", inline=False)
        else:
            lines = [f"<@{user_id}> — **{phase}**" for user_id, _, phase in page_attendees]
            embed.add_field(name="Attending", value="\n".join(lines)[:1024], inline=False)
        return embed

    @discord.ui.button(label="Previous", style=discord.ButtonStyle.secondary, emoji="⬅️")
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page = max(0, self.page - 1)
        self.previous.disabled = self.page <= 0
        self.next.disabled = (self.page + 1) * self.PAGE_SIZE >= len(self.attendees)
        await interaction.response.edit_message(embed=self.make_embed(), view=self)

    @discord.ui.button(label="Next", style=discord.ButtonStyle.secondary, emoji="➡️")
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        pages = max(1, (len(self.attendees) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = min(pages - 1, self.page + 1)
        self.previous.disabled = self.page <= 0
        self.next.disabled = (self.page + 1) * self.PAGE_SIZE >= len(self.attendees)
        await interaction.response.edit_message(embed=self.make_embed(), view=self)


class EventControls(discord.ui.View):
    def __init__(self, guild_id: int, event_id: int):
        super().__init__(timeout=None)
        self.guild_id = guild_id
        self.event_id = event_id

        attend = discord.ui.Button(
            label="Attend / Leave",
            style=discord.ButtonStyle.success,
            emoji="✅",
            custom_id=f"event:{event_id}:rsvp",
        )
        attend.callback = self.rsvp
        self.add_item(attend)

        attendees = discord.ui.Button(
            label="See attendees",
            style=discord.ButtonStyle.primary,
            emoji="👥",
            custom_id=f"event:{event_id}:attendees",
        )
        attendees.callback = self.show_attendees
        self.add_item(attendees)

        phase = discord.ui.Button(
            label="Change my phase",
            style=discord.ButtonStyle.secondary,
            emoji="🔄",
            custom_id=f"event:{event_id}:phase",
        )
        phase.callback = self.change_phase
        self.add_item(phase)

    async def rsvp(self, interaction: discord.Interaction) -> None:
        with sqlite3.connect(DB) as con:
            existing = con.execute(
                "SELECT 1 FROM event_attendees WHERE guild_id = ? AND event_id = ? AND user_id = ?",
                (self.guild_id, self.event_id, interaction.user.id),
            ).fetchone()
            if existing:
                con.execute(
                    "DELETE FROM event_attendees WHERE guild_id = ? AND event_id = ? AND user_id = ?",
                    (self.guild_id, self.event_id, interaction.user.id),
                )
                response = "You are no longer marked as attending."
            else:
                con.execute(
                    """INSERT INTO event_attendees (guild_id, event_id, user_id, username, phase)
                       VALUES (?, ?, ?, ?, 'Phase 1')""",
                    (self.guild_id, self.event_id, interaction.user.id, str(interaction.user)),
                )
                response = "You're on the attendee list! Your starting phase is **Phase 1**."
        await interaction.response.send_message(response, ephemeral=True)
        await refresh_event_message(self.guild_id, self.event_id)

    async def show_attendees(self, interaction: discord.Interaction) -> None:
        attendees = get_attendees(self.guild_id, self.event_id)
        view = AttendeePager(self.guild_id, self.event_id, attendees)
        await interaction.response.send_message(embed=view.make_embed(), view=view, ephemeral=True)

    async def change_phase(self, interaction: discord.Interaction) -> None:
        with sqlite3.connect(DB) as con:
            attendee = con.execute(
                "SELECT phase FROM event_attendees WHERE guild_id = ? AND event_id = ? AND user_id = ?",
                (self.guild_id, self.event_id, interaction.user.id),
            ).fetchone()
        if attendee is None:
            await interaction.response.send_message("RSVP first, then you can choose your phase.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Your current phase is **{attendee[0]}**. Choose a new phase:",
            view=PhasePicker(self.guild_id, self.event_id),
            ephemeral=True,
        )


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

    announcement = None
    channel = interaction.channel
    try:
        embed = build_event_embed(guild.id, event.id)
        if channel is not None and embed is not None:
            announcement = await channel.send(embed=embed, view=EventControls(guild.id, event.id))
            with sqlite3.connect(DB) as con:
                con.execute(
                    "UPDATE events SET message_id = ? WHERE guild_id = ? AND event_id = ?",
                    (announcement.id, guild.id, event.id),
                )
    except (discord.Forbidden, discord.HTTPException, sqlite3.Error, AttributeError):
        log.exception("Scheduled event %s was created, but its interactive announcement could not be posted", event.id)

    if announcement:
        await interaction.followup.send(
            f"Created **{title}** and posted the RSVP card in <#{announcement.channel.id}>. "
            f"[View the Discord event]({event.url})",
            ephemeral=True,
        )
    else:
        await interaction.followup.send(
            f"Created **{title}**, but I couldn't post the RSVP card. Check my channel permissions. "
            f"[View the Discord event]({event.url})",
            ephemeral=True,
        )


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
        attendee_count = len(get_attendees(guild.id, event_id))
        embed.add_field(
            name=title[:256],
            value=(
                f"**When:** <t:{int(start_time.timestamp())}:F>\n"
                f"**Location:** {(location or 'Not set')[:500]}\n"
                f"**Attending:** {attendee_count} · **ID:** `{event_id}`"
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
            con.execute("DELETE FROM event_attendees WHERE event_id = ? AND guild_id = ?", (int(event_id), guild.id))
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
