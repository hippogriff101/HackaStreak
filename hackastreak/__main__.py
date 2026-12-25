import logging

from slack_bolt.adapter.socket_mode import SocketModeHandler

from . import config, db, startup
from .app import app

logging.basicConfig(
    level=config.LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

db.init()
try:
    startup.announce(app.client)
except Exception:
    logging.getLogger(__name__).exception("Startup announcement failed")
SocketModeHandler(app, config.SLACK_APP_TOKEN).start()
