import logging
import os

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_env = load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("faq_bot")

FAQ_CHANNEL_NAMES = ("faq", "faqs", "frequently-asked-questions")
UPDATE_CHANNEL_NAMES = ("bot-updates", "bot-announcements", "announcements")


def channel_id_from_env(name: str) -> int | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        raise SystemExit(f"{name} must contain a numeric Discord channel ID.")


def find_channel(guild: discord.Guild, configured_id: int | None, names: tuple[str, ...]) -> discord.TextChannel | None:
    if configured_id is not None:
        channel = guild.get_channel(configured_id)
        if isinstance(channel, discord.TextChannel):
            return channel
    for channel in guild.text_channels:
        if channel.name.lower().strip().replace(" ", "-") in names:
            return channel
    return None


class FAQBot(commands.Bot):
    async def setup_hook(self) -> None:
        synced = await self.tree.sync()
        log.info("Synced %d application command(s)", len(synced))


intents = discord.Intents.default()
bot = FAQBot(command_prefix="!", intents=intents)


def faq_embed() -> discord.Embed:
    embed = discord.Embed(
        title="Frequently Asked Questions",
        description="Useful server information and bot updates.",
        color=discord.Color.blurple(),
    )
    embed.add_field(
        name="What can I do?",
        value="Use `/faq1` in this FAQ channel to view this guide.",
        inline=False,
    )
    embed.add_field(
        name="How do bot updates work?",
        value="Server staff post new features and fixes in the bot updates channel.",
        inline=False,
    )
    embed.add_field(
        name="Need help?",
        value="Ask a server staff member if you have a question that is not answered here.",
        inline=False,
    )
    embed.set_footer(text="FAQ")
    return embed


async def send_faq(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return

    faq_channel_id = channel_id_from_env("FAQ_CHANNEL_ID")
    faq_channel = find_channel(guild, faq_channel_id, FAQ_CHANNEL_NAMES)
    if faq_channel is None:
        await interaction.response.send_message(
            "An FAQ channel named `faq` is not configured. Ask a server admin to set one.",
            ephemeral=True,
        )
        return
    if interaction.channel_id != faq_channel.id:
        await interaction.response.send_message(
            f"Please use `/faq1` in <#{faq_channel.id}>.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(embed=faq_embed())


@bot.tree.command(name="faq1", description="Show frequently asked questions")
@app_commands.guild_only()
async def faq1(interaction: discord.Interaction) -> None:
    await send_faq(interaction)


@bot.tree.command(name="information", description="Show frequently asked questions")
@app_commands.guild_only()
async def information(interaction: discord.Interaction) -> None:
    await send_faq(interaction)


@bot.tree.command(name="announce-update", description="Post a bot update announcement")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(
    title="Short update title",
    details="What changed or what members should know",
)
async def announce_update(
    interaction: discord.Interaction,
    title: str,
    details: str,
) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return

    title = title.strip()
    details = details.strip()
    if not title or len(title) > 256:
        await interaction.response.send_message("The title must be between 1 and 256 characters.", ephemeral=True)
        return
    if not details or len(details) > 4000:
        await interaction.response.send_message("The update details must be between 1 and 4,000 characters.", ephemeral=True)
        return

    update_channel_id = channel_id_from_env("BOT_UPDATES_CHANNEL_ID")
    update_channel = find_channel(guild, update_channel_id, UPDATE_CHANNEL_NAMES)
    if update_channel is None:
        await interaction.response.send_message(
            "Create a channel named `bot-updates` or `announcements`, or set `BOT_UPDATES_CHANNEL_ID`.",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title=f"Bot Update: {title}",
        description=discord.utils.escape_markdown(details),
        color=discord.Color.green(),
    )
    embed.set_footer(text=f"Posted by {interaction.user}")
    try:
        await update_channel.send(embed=embed)
    except discord.Forbidden:
        await interaction.response.send_message(
            f"I do not have permission to post in <#{update_channel.id}>.",
            ephemeral=True,
        )
        return
    except discord.HTTPException:
        log.exception("Could not post bot update")
        await interaction.response.send_message("Discord could not deliver the update. Please try again.", ephemeral=True)
        return

    await interaction.response.send_message(
        f"Posted the update in <#{update_channel.id}>.",
        ephemeral=True,
    )


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    if isinstance(error, app_commands.MissingPermissions):
        message = "You need the **Manage Server** permission to post bot updates."
    else:
        log.error("Application command failed", exc_info=(type(error), error, error.__traceback__))
        message = "Something went wrong. Please try again."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


@bot.event
async def on_ready() -> None:
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="for /faq1"),
        status=discord.Status.online,
    )
    log.info("Logged in as %s", bot.user)


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Set the DISCORD_TOKEN environment variable before starting the bot.")
    bot.run(token)
