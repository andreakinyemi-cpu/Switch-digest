"""Generate AI-powered digests using Claude claude-opus-4-6."""
import json
import logging
from datetime import datetime
from typing import Optional

import anthropic

import config
import storage

logger = logging.getLogger(__name__)

_client: Optional[anthropic.Anthropic] = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


SYSTEM_PROMPT = """You are a team digest assistant that analyzes Discord server conversations and creates clear, actionable daily summaries. Your goal is to help team members stay informed and never miss critical information.

Guidelines:
- Be concise but comprehensive — every section should earn its place
- Lead with what's urgent or actionable
- Use Discord-compatible markdown (bold, bullet points, ## headers)
- Group related topics across channels when relevant
- Extract concrete decisions and action items with owners when mentioned
- Flag anything time-sensitive, blocking, or unresolved
- Skip sections that have no relevant content rather than writing filler"""


def _format_messages(messages: list) -> str:
    """Render messages into a readable transcript grouped by channel."""
    if not messages:
        return "No messages recorded."

    lines = []
    current_channel = None

    for msg in messages:
        ch = msg["channel_name"]
        if ch != current_channel:
            current_channel = ch
            lines.append(f"\n### #{ch}\n")

        ts = datetime.fromtimestamp(msg["timestamp"]).strftime("%I:%M %p")
        content = msg["content"].strip()
        if not content:
            continue

        lines.append(f"[{ts}] {msg['author_name']}: {content}")

        try:
            attachments = json.loads(msg["attachments"]) if isinstance(msg["attachments"], str) else (msg["attachments"] or [])
            if attachments:
                lines.append(f"  _(attached: {', '.join(attachments)})_")
        except (json.JSONDecodeError, TypeError):
            pass

    return "\n".join(lines)


def generate_digest(
    date_str: str,
    digest_type: str = "eod",
    channel_ids: Optional[list] = None,
) -> str:
    """Generate an end-of-day or midday digest for the given date."""
    messages = storage.get_messages_for_date(date_str, channel_ids)

    if len(messages) > config.MAX_MESSAGES_PER_DIGEST:
        logger.warning("Capping %d messages to %d for digest", len(messages), config.MAX_MESSAGES_PER_DIGEST)
        messages = messages[-config.MAX_MESSAGES_PER_DIGEST :]

    if not messages:
        return f"📭 No messages found for {date_str}. The server was quiet!"

    transcript = _format_messages(messages)
    channel_count = len({m["channel_name"] for m in messages})
    period = "this morning" if digest_type == "midday" else "today"
    label = "Midday Update" if digest_type == "midday" else "End of Day Digest"

    prompt = f"""Create a {label} for our Discord server. Analyze these {len(messages)} messages across {channel_count} channel(s) from {period}:

---
{transcript}
---

Generate the digest using these sections (omit any section with no relevant content):

## 📋 TL;DR
2–3 sentences covering the most important things that happened.

## 🔥 Priority Items
Critical items needing immediate attention, follow-up, or a decision. Note who is involved.

## ✅ Decisions & Action Items
- Decisions reached today
- Tasks assigned or volunteered (with owner if mentioned)

## 💬 Active Discussions
Topics still in progress that would benefit from more input.

## 📢 Announcements & Updates
Important information, FYIs, or updates the team should know.

## ❓ Open Questions
Questions raised but not yet answered — someone should follow up.

## 📊 Channel Activity
One-line summary per active channel.

---
Format for Discord. Be scannable and prioritize what matters."""

    client = _get_client()
    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=4096,
        thinking={"type": "adaptive"},
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        final = stream.get_final_message()

    return "\n".join(b.text for b in final.content if b.type == "text")


def generate_catchup(
    since_ts: float,
    channel_ids: Optional[list] = None,
) -> str:
    """Generate a personalized catch-up digest for messages since a given timestamp."""
    messages = storage.get_messages_since(since_ts, channel_ids)

    if not messages:
        return "✅ You're all caught up — nothing new since you were last here!"

    if len(messages) > config.MAX_MESSAGES_PER_DIGEST:
        messages = messages[-config.MAX_MESSAGES_PER_DIGEST :]

    transcript = _format_messages(messages)
    since_dt = datetime.fromtimestamp(since_ts)
    days = (datetime.now() - since_dt).days
    period = f"{days} day(s)" if days > 0 else "a few hours"

    prompt = f"""A team member was away for {period} and missed {len(messages)} messages. Create a catch-up digest to help them get back up to speed quickly.

Messages they missed:
---
{transcript}
---

## 👋 What You Missed (Last {period})
Brief overview of the period covered.

## 🔥 Must-Know Items
The top 3–5 things they absolutely need to be aware of.

## ✅ Team Action Items
Tasks or follow-ups relevant to the broader team that may need their awareness.

## 💬 Ongoing Conversations
Discussions still happening that they might want to join.

## 📋 Everything Else
Quick summary of other notable activity.

---
Format for Discord. Be concise and focus on what's actionable."""

    client = _get_client()
    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=3000,
        thinking={"type": "adaptive"},
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        final = stream.get_final_message()

    return "\n".join(b.text for b in final.content if b.type == "text")
