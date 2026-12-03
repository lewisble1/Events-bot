import logging
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("events_bot")


def parse_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime, treating a missing timezone as UTC."""
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(
            "Use ISO-8601, for example `2026-12-25T18:30` or "
            "`2026-12-25T18:30-05:00`."
        ) from exc

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class EventsBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        synced = await self.tree.sync()
        log.info("Synced %d application command(s)", len(synced))


bot = EventsBot()
event_group = app_commands.Group(name="event", description="Create and manage scheduled events")


@event_group.command(name="create", description="Schedule an event in this server")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_events=True)
@app_commands.default_permissions(manage_events=True)
@app_commands.describe(
    title="A short name for the event (up to 100 characters)",
    starts_at="ISO-8601 date/time; timezone optional (defaults to UTC)",
    location="Where it takes place, such as a venue or 'Online'",
    description="Optional details for attendees",
    ends_at="Optional ISO-8601 end date/time",
)
async def create_event(
    interaction: discord.Interaction,
    title: str,
    starts_at: str,
    location: str,
    description: str | None = None,
    ends_at: str | None = None,
) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return

    title = title.strip()
    location = location.strip()
    description = description.strip() if description else None
    if not title or len(title) > 100:
        await interaction.response.send_message("The title must be between 1 and 100 characters.", ephemeral=True)
        return
    if not location or len(location) > 100:
        await interaction.response.send_message("The location must be between 1 and 100 characters.", ephemeral=True)
        return
    if description and len(description) > 1000:
        await interaction.response.send_message("The description cannot exceed 1,000 characters.", ephemeral=True)
        return

    try:
        start = parse_datetime(starts_at)
        end = parse_datetime(ends_at) if ends_at else None
    except ValueError as exc:
        await interaction.response.send_message(str(exc), ephemeral=True)
        return

    now = datetime.now(timezone.utc)
    if start <= now:
        await interaction.response.send_message("The start time must be in the future.", ephemeral=True)
        return
    if end is not None and end <= start:
        await interaction.response.send_message("The end time must be later than the start time.", ephemeral=True)
        return

    try:
        scheduled = await interaction.guild.create_scheduled_event(
            name=title,
            description=description,
            start_time=start,
            end_time=end,
            privacy_level=discord.PrivacyLevel.guild_only,
            entity_type=discord.EntityType.external,
            location=location,
            reason=f"Scheduled by {interaction.user} ({interaction.user.id})",
        )
    except discord.Forbidden:
        await interaction.response.send_message(
            "I need the **Manage Events** permission to schedule events.", ephemeral=True
        )
        return
    except discord.HTTPException:
        log.exception("Discord rejected event creation")
        await interaction.response.send_message("Discord could not create that event. Check the details and try again.", ephemeral=True)
        return

    embed = discord.Embed(title="Event scheduled", description=f"**{scheduled.name}**", color=discord.Color.blurple())
    embed.add_field(name="When", value=f"<t:{int(start.timestamp())}:F>\n<t:{int(start.timestamp())}:R>", inline=False)
    embed.add_field(name="Where", value=location, inline=True)
    if end:
        embed.add_field(name="Ends", value=f"<t:{int(end.timestamp())}:F>", inline=True)
    if description:
        embed.add_field(name="Details", value=description, inline=False)
    embed.add_field(name="Discord event", value=f"[Open event](https://discord.com/events/{interaction.guild.id}/{scheduled.id})", inline=False)
    await interaction.response.send_message(embed=embed)


@event_group.command(name="list", description="Show upcoming scheduled events in this server")
@app_commands.guild_only()
async def list_events(interaction: discord.Interaction) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return

    try:
        events = await interaction.guild.fetch_scheduled_events()
    except discord.Forbidden:
        await interaction.response.send_message("I don't have permission to view server events.", ephemeral=True)
        return
    except discord.HTTPException:
        log.exception("Could not retrieve scheduled events")
        await interaction.response.send_message("Discord could not load the events. Please try again.", ephemeral=True)
        return

    upcoming = sorted(
        (event for event in events if event.status == discord.EventStatus.scheduled),
        key=lambda event: event.start_time,
    )
    if not upcoming:
        await interaction.response.send_message("There are no upcoming scheduled events.", ephemeral=True)
        return

    embed = discord.Embed(title="Upcoming events", color=discord.Color.blurple())
    for event in upcoming[:25]:
        start = event.start_time
        value = f"<t:{int(start.timestamp())}:F> · {event.location or 'Location not set'}"
        if event.description:
            value += f"\n{event.description[:300]}"
        value += f"\n[Open event](https://discord.com/events/{interaction.guild.id}/{event.id}) · ID: `{event.id}`"
        embed.add_field(name=event.name[:256], value=value, inline=False)
    if len(upcoming) > 25:
        embed.set_footer(text=f"Showing 25 of {len(upcoming)} events")
    await interaction.response.send_message(embed=embed)


@event_group.command(name="cancel", description="Cancel a scheduled event using its ID")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_events=True)
@app_commands.default_permissions(manage_events=True)
@app_commands.describe(event_id="The event ID shown by /event list")
async def cancel_event(interaction: discord.Interaction, event_id: str) -> None:
    if interaction.guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return
    if not event_id.isdecimal():
        await interaction.response.send_message("Event ID must contain only digits. Use `/event list` to find it.", ephemeral=True)
        return

    try:
        events = await interaction.guild.fetch_scheduled_events()
        event = next((item for item in events if str(item.id) == event_id), None)
        if event is None:
            await interaction.response.send_message("I couldn't find that event in this server.", ephemeral=True)
            return
        if event.status != discord.EventStatus.scheduled:
            await interaction.response.send_message("Only upcoming scheduled events can be cancelled.", ephemeral=True)
            return
        await event.delete(reason=f"Cancelled by {interaction.user} ({interaction.user.id})")
    except discord.Forbidden:
        await interaction.response.send_message("I need the **Manage Events** permission to cancel events.", ephemeral=True)
        return
    except discord.HTTPException:
        log.exception("Could not cancel scheduled event")
        await interaction.response.send_message("Discord could not cancel that event. Please try again.", ephemeral=True)
        return

    await interaction.response.send_message(f"Cancelled **{event.name}**.")


bot.tree.add_command(event_group)


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need the **Manage Events** permission to do that."
    else:
        log.error("Application command failed", exc_info=error)
        message = "Something went wrong while running that command. Please try again."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set the DISCORD_TOKEN environment variable before starting the bot.")
    bot.run(token, log_handler=None)

