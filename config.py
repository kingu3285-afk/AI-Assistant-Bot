import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")

# Admin user ID — set via env var or fall back to the hardcoded default
ADMIN_ID: int = int(os.getenv("ADMIN_ID", "7233186756"))

# Image generation via Pollinations (free, no API key needed)
POLLINATIONS_BASE_URL: str = "https://image.pollinations.ai/prompt"
POLLINATIONS_TEXT_URL: str = "https://text.pollinations.ai/openai"

if not BOT_TOKEN:
    raise ValueError(
        "❌ BOT_TOKEN not found! "
        "Set it in the Replit Secrets panel or in a .env file."
    )
