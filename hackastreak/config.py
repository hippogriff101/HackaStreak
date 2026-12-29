import os
from dotenv import load_dotenv

load_dotenv()

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]

# Comma separated Slack user IDs who see usage stats on the App Home
ADMIN_USER_IDS = {u.strip() for u in os.getenv("ADMIN_USER_IDS", "").split(",") if u.strip()}

# Channel where saying "hackastreak" gets a reaction + help message
PINGWORD_CHANNEL_ID = os.getenv("PINGWORD_CHANNEL_ID", "C0AJLGZ73NE")

# Channel that gets an "alive again" message when the bot starts. Set it empty to turn that off
ALIVE_CHANNEL_ID = os.getenv("ALIVE_CHANNEL_ID", PINGWORD_CHANNEL_ID)

# When streak reminders are sent, in each person's own timezone
REMINDER_HOURS = (12, 18, 21)
REMINDER_TIMES_TEXT = "12:00, 18:00 and 21:00"

DB_PATH = os.getenv("DB_PATH", "hackastreak.db")

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
