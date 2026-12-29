import logging
import os
import platform
import socket
import subprocess
import time
from importlib.metadata import version

from slack_sdk.errors import SlackApiError

from . import config, db, home

log = logging.getLogger(__name__)

REPO_URL = "https://github.com/hippogriff101/HackaStreak"

# a restart this soon after the last one, on the same commit, is probably a crash loop
QUIET_SECONDS = 600


def current_commit():
    """The Docker build saves it to a COMMIT file, or takes GIT_SHA. Outside Docker (e.g. on a Pi) ask git."""
    sha = os.getenv("GIT_SHA", "").strip()
    if sha and sha != "unknown":
        return sha
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, "COMMIT")) as f:
            sha = f.read().strip()
        if sha:
            return sha
    except OSError:
        pass
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def post(client, channel, text):
    try:
        client.chat_postMessage(channel=channel, text=text, unfurl_links=False)
    except SlackApiError as e:
        # e.g. missing_scope, not_in_channel, channel_not_found
        log.warning("Couldn't post startup message to %s: %s", channel, e.response["error"])


def dm_admins(client, text):
    for admin in sorted(config.ADMIN_USER_IDS):
        try:
            post(client, admin, text)
        except Exception:
            log.exception("Couldn't DM admin %s", admin)


_last_alert = {}


def alert(client, key, text):
    """DM the admins about a problem, at most once an hour for each kind."""
    now = time.monotonic()
    if key in _last_alert and now - _last_alert[key] < 3600:
        return
    _last_alert[key] = now
    dm_admins(client, f":warning: {text}")


def commit_text(commit, last_commit):
    if not commit:
        return "unknown"
    text = f"`{commit[:7]}` (<{REPO_URL}/commit/{commit}|view>)"
    if last_commit and last_commit != commit:
        text += f", was `{last_commit[:7]}`"
    return text


def admin_text(commit, last_commit, redeployed, now, last_start):
    s = db.stats()
    try:
        db_size = f"{os.path.getsize(config.DB_PATH) / 1024:.0f} KB"
    except OSError:
        db_size = "size unknown"
    title = ":rocket: *HackaStreak redeployed*" if redeployed else ":recycle: *HackaStreak restarted*"
    return "\n".join([
        title,
        f"• *Commit:* {commit_text(commit, last_commit)}",
        f"• *Started:* {home.when(now)}",
        f"• *Previous start:* {home.when(last_start) if last_start else 'none recorded'}",
        f"• *Host:* `{socket.gethostname()}`, pid {os.getpid()}",
        f"• *Runtime:* Python {platform.python_version()}, slack-bolt {version('slack-bolt')}, "
        f"{platform.system()} {platform.machine()}",
        f"• *Database:* `{config.DB_PATH}` ({db_size}), {s['linked_users']} linked accounts, "
        f"{s['total']} events, {s['errors']} errors",
        f"• *Pingword channel:* <#{config.PINGWORD_CHANNEL_ID}>",
        f"• *Log level:* {config.LOG_LEVEL}",
    ])


def announce(client):
    """DM the admins what just started, and say hello in the alive channel."""
    now = int(time.time())
    commit = current_commit()
    last_commit = db.get_meta("last_commit")
    last_start = int(db.get_meta("last_start") or 0)
    db.set_meta("last_commit", commit or "")
    db.set_meta("last_start", str(now))

    redeployed = bool(commit) and commit != last_commit
    log.info("Started on commit %s (%s)", commit or "unknown", "redeploy" if redeployed else "restart")

    text = admin_text(commit, last_commit, redeployed, now, last_start)
    for admin in sorted(config.ADMIN_USER_IDS):
        post(client, admin, text)

    if config.ALIVE_CHANNEL_ID and (redeployed or now - last_start > QUIET_SECONDS):
        post(client, config.ALIVE_CHANNEL_ID, "HackaStreak is alive again! :fire:")
