"""Discord bot: event handlers, commands, and scheduled tasks."""
import asyncio
import logging
from datetime import date, datetime, timedelta

import discord
import pytz
from discord.ext import commands, tasks

import config
import storage
from digest import generate_catchup, generate_digest

logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_watched_ids() -> set:
    if not config.WATCHED_CHANNELS:
        return set()
    ids = set()
    for part in config.WATCHED_CHANNELS.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


async def _send_chunked(dest, text: str, max_len: int = 1900) -> None:
    """Split a long message at section boundaries and send each chunk."""
    if len(text) <= max_len:
        await dest.send(text)
        return

    chunks: list[str] = []
    current = ""

    for line in text.splitlines(keepends=True):
        # Break at section headers when the current chunk is already half-full
        if line.startswith("## ") and len(current) > max_len // 2:
            if current.strip():
                chunks.append(current)
            current = line
        elif len(current) + len(line) > max_len:
            if current.strip():
                chunks.append(current)
            current = line
        else:
            current += line

    if current.strip():
        chunks.append(current)

    for chunk in chunks:
        await dest.send(chunk)
        await asyncio.sleep(0.3)


async def _load_guild_history(guild: discord.Guild, watched_ids: set) -> None:
    """Back-fill today's messages from the Discord API into SQLite."""
    today_start = datetime.combine(date.today(), datetime.min.time())
    sem = asyncio.Semaphore(5)

    async def fetch_channel(ch: discord.TextChannel) -> None:
        if watched_ids and ch.id not in watched_ids:
            return
        async with sem:
            try:
                count = 0
                async for msg in ch.history(after=today_start, limit=500, oldest_first=True):
                    if msg.author.bot or not msg.content:
                        continue
                    storage.store_message(
                        msg_id=msg.id,
                        channel_id=ch.id,
                        channel_name=ch.name,
                        author_id=msg.author.id,
                        author_name=msg.author.display_name,
                        content=msg.content,
                        timestamp=msg.created_at.timestamp(),
                        attachments=[a.filename for a in msg.attachments],
                    )
                    count += 1
                if count:
                    logger.info("Back-filled %d messages from #%s", count, ch.name)
            except discord.Forbidden:
                logger.debug("No permission to read history in #%s", ch.name)
            except Exception as exc:
                logger.warning("Error fetching #%s: %s", ch.name, exc)

    await asyncio.gather(*(fetch_channel(ch) for ch in guild.text_channels))


async def _post_digest(bot: commands.Bot, digest_type: str, watched_ids: set) -> None:
    """Generate a digest and post it to the configured digest channel."""
    if not config.DIGEST_CHANNEL_ID:
        logger.error("DIGEST_CHANNEL_ID is not configured")
        return

    today = date.today().strftime("%Y-%m-%d")
    if storage.digest_sent_today(today, digest_type):
        logger.info("Digest (%s) already sent for %s — skipping", digest_type, today)
        return

    channel = bot.get_channel(config.DIGEST_CHANNEL_ID)
    if not channel:
        logger.error("Digest channel %s not found", config.DIGEST_CHANNEL_ID)
        return

    label = "Midday Update" if digest_type == "midday" else "End of Day Digest"
    emoji = "☀️" if digest_type == "midday" else "📅"
    await channel.send(f"⏳ Generating {label} for **{today}**…")

    try:
        ch_ids = list(watched_ids) if watched_ids else None
        text = generate_digest(today, digest_type, ch_ids)
        storage.store_digest(today, text, digest_type)
        await _send_chunked(channel, f"{emoji} **{label} — {today}**\n\n{text}")
        logger.info("Posted %s digest for %s", digest_type, today)
    except Exception as exc:
        logger.exception("Failed to generate digest")
        await channel.send(f"❌ Error generating digest: {exc}")


# ── Bot factory ───────────────────────────────────────────────────────────────

def create_bot() -> commands.Bot:
    intents = discord.Intents.default()
    intents.message_content = True   # Privileged — enable in Discord dev portal
    intents.guilds = True

    bot = commands.Bot(command_prefix="!", intents=intents)
    watched_ids = _parse_watched_ids()

    # ── Events ────────────────────────────────────────────────────────────────

    @bot.event
    async def on_ready() -> None:
        logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id)
        for guild in bot.guilds:
            logger.info("Loading history for guild: %s", guild.name)
            await _load_guild_history(guild, watched_ids)

        if not eod_task.is_running():
            eod_task.start()
        if config.MIDDAY_UPDATE_ENABLED and not midday_task.is_running():
            midday_task.start()

        logger.info("Ready — watching %s", "all channels" if not watched_ids else f"{len(watched_ids)} channels")

    @bot.event
    async def on_message(message: discord.Message) -> None:
        if message.author.bot:
            return
        if isinstance(message.channel, discord.DMChannel):
            await bot.process_commands(message)
            return
        if watched_ids and message.channel.id not in watched_ids:
            await bot.process_commands(message)
            return
        if not message.content:
            return

        storage.store_message(
            msg_id=message.id,
            channel_id=message.channel.id,
            channel_name=message.channel.name,
            author_id=message.author.id,
            author_name=message.author.display_name,
            content=message.content,
            timestamp=message.created_at.timestamp(),
            attachments=[a.filename for a in message.attachments],
        )
        storage.update_user_last_seen(message.author.id)
        await bot.process_commands(message)

    @bot.event
    async def on_message_edit(_before: discord.Message, after: discord.Message) -> None:
        if after.author.bot or not after.content:
            return
        if watched_ids and after.channel.id not in watched_ids:
            return
        edit_ts = after.edited_at.timestamp() if after.edited_at else after.created_at.timestamp()
        storage.store_message(
            msg_id=after.id,
            channel_id=after.channel.id,
            channel_name=after.channel.name,
            author_id=after.author.id,
            author_name=after.author.display_name,
            content=f"[edited] {after.content}",
            timestamp=edit_ts,
            attachments=[a.filename for a in after.attachments],
        )

    # ── Commands ──────────────────────────────────────────────────────────────

    @bot.command(name="digest")
    async def digest_cmd(ctx: commands.Context, when: str = "today") -> None:
        """Generate a digest. Usage: !digest [today|yesterday|YYYY-MM-DD]"""
        if when == "today":
            target = date.today().strftime("%Y-%m-%d")
        elif when == "yesterday":
            target = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
        else:
            try:
                datetime.strptime(when, "%Y-%m-%d")
                target = when
            except ValueError:
                await ctx.send(
                    "❌ Invalid date. Use: `!digest today`, `!digest yesterday`, "
                    "or `!digest 2025-01-15`"
                )
                return

        async with ctx.typing():
            await ctx.send(f"⏳ Generating digest for **{target}**…")
            try:
                ch_ids = list(watched_ids) if watched_ids else None
                text = generate_digest(target, "manual", ch_ids)
                await _send_chunked(ctx.channel, f"📋 **Digest — {target}**\n\n{text}")
            except Exception as exc:
                logger.exception("Error in !digest command")
                await ctx.send(f"❌ Error generating digest: {exc}")

    @bot.command(name="catchup")
    async def catchup_cmd(ctx: commands.Context) -> None:
        """Get a personalized catch-up digest of everything you missed."""
        last_seen = storage.get_user_last_seen(ctx.author.id)
        if not last_seen:
            await ctx.send(
                "👋 First time here! I'll start tracking from now — "
                "use `!catchup` next time you've been away."
            )
            storage.update_user_last_seen(ctx.author.id)
            return

        days = (datetime.now() - datetime.fromtimestamp(last_seen)).days
        period = f"{days} day(s)" if days > 0 else "a few hours"

        async with ctx.typing():
            await ctx.send(f"⏳ Generating catch-up for the last **{period}**…")
            try:
                ch_ids = list(watched_ids) if watched_ids else None
                text = generate_catchup(last_seen, ch_ids)
                await _send_chunked(
                    ctx.channel,
                    f"👋 **Catch-Up for {ctx.author.display_name}**\n\n{text}",
                )
            except Exception as exc:
                logger.exception("Error in !catchup command")
                await ctx.send(f"❌ Error generating catch-up: {exc}")

        storage.update_user_last_seen(ctx.author.id)

    @bot.command(name="digest_status")
    async def status_cmd(ctx: commands.Context) -> None:
        """Show bot status and today's message count."""
        today = date.today().strftime("%Y-%m-%d")
        ch_ids = list(watched_ids) if watched_ids else None
        msgs = storage.get_messages_for_date(today, ch_ids)
        sent = storage.digest_sent_today(today, "eod")

        tz = pytz.timezone(config.DIGEST_TIMEZONE)
        now_str = datetime.now(tz).strftime("%I:%M %p %Z")

        await ctx.send(
            f"**📊 Digest Bot Status**\n"
            f"• Messages collected today: **{len(msgs)}**\n"
            f"• EOD digest sent today: **{'✅ Yes' if sent else '❌ Not yet'}**\n"
            f"• Scheduled EOD time: **{config.DIGEST_TIME} {config.DIGEST_TIMEZONE}**\n"
            f"• Current time: **{now_str}**\n"
            f"• Watching: **{'all channels' if not watched_ids else f'{len(watched_ids)} channel(s)'}**\n"
            f"• Digest channel: <#{config.DIGEST_CHANNEL_ID}>"
        )

    # ── Scheduled tasks ───────────────────────────────────────────────────────

    @tasks.loop(minutes=1)
    async def eod_task() -> None:
        tz = pytz.timezone(config.DIGEST_TIMEZONE)
        now = datetime.now(tz)
        h, m = map(int, config.DIGEST_TIME.split(":"))
        if now.hour == h and now.minute == m:
            await _post_digest(bot, "eod", watched_ids)

    @tasks.loop(minutes=1)
    async def midday_task() -> None:
        tz = pytz.timezone(config.DIGEST_TIMEZONE)
        now = datetime.now(tz)
        h, m = map(int, config.MIDDAY_TIME.split(":"))
        if now.hour == h and now.minute == m:
            await _post_digest(bot, "midday", watched_ids)

    return bot
