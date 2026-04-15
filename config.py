"""Load and expose all configuration from environment variables."""
import os
from dotenv import load_dotenv

load_dotenv()

# Required
DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")
ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
DIGEST_CHANNEL_ID: int = int(os.getenv("DIGEST_CHANNEL_ID", "0") or "0")

# Scheduling
DIGEST_TIME: str = os.getenv("DIGEST_TIME", "17:00")
DIGEST_TIMEZONE: str = os.getenv("DIGEST_TIMEZONE", "America/New_York")
MIDDAY_UPDATE_ENABLED: bool = os.getenv("MIDDAY_UPDATE_ENABLED", "false").lower() == "true"
MIDDAY_TIME: str = os.getenv("MIDDAY_TIME", "12:00")

# Filtering
WATCHED_CHANNELS: str = os.getenv("WATCHED_CHANNELS", "").strip()

# Limits
MAX_MESSAGES_PER_DIGEST: int = int(os.getenv("MAX_MESSAGES_PER_DIGEST", "500") or "500")
