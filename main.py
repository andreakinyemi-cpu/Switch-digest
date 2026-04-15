#!/usr/bin/env python3
"""Discord Daily Digest Bot — entry point."""
import logging
import sys

import config
from bot import create_bot
from storage import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("digest.log"),
    ],
)

if __name__ == "__main__":
    missing = [
        name for name, val in [
            ("DISCORD_TOKEN", config.DISCORD_TOKEN),
            ("ANTHROPIC_API_KEY", config.ANTHROPIC_API_KEY),
            ("DIGEST_CHANNEL_ID", config.DIGEST_CHANNEL_ID),
        ]
        if not val
    ]
    if missing:
        sys.exit(f"ERROR: Missing required config: {', '.join(missing)}\nCopy .env.example to .env and fill in the values.")

    init_db()
    bot = create_bot()
    bot.run(config.DISCORD_TOKEN)
