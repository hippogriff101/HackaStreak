"""Channel streak reminders: who can turn them on, and sending them at set times of the day."""
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from slack_sdk.errors import SlackApiError

from . import config, db, flaron, hackatime, startup

log = logging.getLogger(__name__)

LATE_SECONDS = 30 * 60  # skip a reminder that's later than this, e.g. after downtime
GOAL_SECONDS = 15 * 60  # what Hackatime needs for a day to count

# Slack errors that mean the bot can't post in that channel any more
GONE = {"not_in_channel", "channel_not_found", "is_archived"}


def parse_times(text):
    """Turns '16:00 9:30pm' into ['16:00', '21:30']. Raises ValueError with a message for the user."""
    times = set()
    for part in text.lower().replace(",", " ").split():
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", part)
        hour, minute = (int(m[1]), int(m[2] or 0)) if m else (99, 0)
        if m and m[3]:
            hour = hour % 12 + (12 if m[3] == "pm" else 0) if 1 <= hour <= 12 else 99
        if hour > 23 or minute > 59:
            raise ValueError(f"I don't understand the time `{part}`. Try something like `16:00` or `9:30pm`.")
        times.add(f"{hour:02}:{minute:02}")
    if not times:
        raise ValueError("Pick at least one time.")
    if len(times) > config.MAX_REMINDER_TIMES:
        raise ValueError(f"You can pick up to {config.MAX_REMINDER_TIMES} times.")
    return sorted(times)


def row_times(row):
    return row["times"].split(",") if row["times"] else list(config.REMINDER_TIMES)


def times_text(times):
    return " and ".join(filter(None, [", ".join(times[:-1]), times[-1]]))


def current_slot(tz, times):
    """Saved as already sent when times are picked, so one that's just passed doesn't go off straight away."""
    return due_slot(datetime.now(ZoneInfo(tz)), times)


def change_times(row, times):
    db.set_reminder_times(row["channel_id"], row["slack_id"], ",".join(times), current_slot(row["tz"], times))


def is_admin(user_id):
    return user_id in config.ADMIN_USER_IDS


def is_hidden(error):
    """Without groups:read, this is how Slack answers when asked about a private channel."""
    return error["error"] == "channel_not_found" or (
        error["error"] == "missing_scope" and error.get("needed") == "groups:read"
    )


def can_enable(client, user_id, channel_id, in_channel=False):
    """in_channel is True when they ran a command there, so they must be in it."""
    if is_admin(user_id):
        return True
    channel = None
    try:
        channel = client.conversations_info(channel=channel_id)["channel"]
    except SlackApiError as e:
        if is_hidden(e.response):
            return in_channel
        startup.alert(client, "channel_info", f"Couldn't look up <#{channel_id}>: `{e.response['error']}`")
    if channel and channel.get("is_private"):
        return in_channel

    try:
        managers = flaron.get_managers(channel_id)
    except (requests.RequestException, ValueError) as e:
        log.warning("Flaron lookup failed: %s", e)
        startup.alert(client, "flaron", f"Flaron lookup failed for <#{channel_id}>, using the channel creator: `{e}`")
        managers = []
    if managers:
        return user_id in managers
    return bool(channel) and channel.get("creator") == user_id


def find_username(user_id):
    """Their linked Hackatime username. If there isn't one, Hackatime can look people up by Slack ID."""
    username = db.get_username(user_id)
    if username:
        return username
    try:
        code, data = hackatime.get_stats(user_id)
    except requests.RequestException as e:
        log.warning("Couldn't look up %s on Hackatime: %s", user_id, e)
        return None
    username = data.get("username") if code == 200 else None
    if username:
        db.set_username(user_id, username)
    return username


def enable(client, user_id, channel_id, in_channel=False, actor=None, times=None):
    """Turns reminders on and returns (outcome, message for whoever did it).

    actor is the admin setting it up, if they're doing it for someone else. times is None for the default times.
    If reminders are already on, giving times changes them.
    """
    actor = actor or user_id
    own = actor == user_id
    whose = "your" if own else f"<@{user_id}>'s"
    at = f"at {times_text(times or list(config.REMINDER_TIMES))}"
    row = db.get_reminder(channel_id, user_id)
    if row and times and (own or is_admin(actor)):
        change_times(row, times)
        return "times_changed", f"Reminders in <#{channel_id}> are now {at} {whose} time."
    if not can_enable(client, actor, channel_id, in_channel):
        return "not_allowed", "Only this channel's managers can turn on reminders here."
    if row:
        return "already_on", f"{'Your' if own else f'<@{user_id}>'} reminders are already on in <#{channel_id}>."
    if not find_username(user_id):
        if own:
            return "not_linked", "Link your Hackatime account first with `/hackastreak set <hackatime_username>`."
        return "not_linked", (
            f"Couldn't find a public Hackatime account for <@{user_id}>. "
            "Ask them to run `/hackastreak set <hackatime_username>` first."
        )
    try:
        tz = client.users_info(user=user_id)["user"]["tz"]
        ZoneInfo(tz)
    except (SlackApiError, KeyError, ValueError, TypeError) as e:
        log.warning("Couldn't get timezone for %s: %s", user_id, e)
        startup.alert(client, "timezone", f"Couldn't get <@{user_id}>'s timezone: `{e}`")
        return "error", "Couldn't get the timezone from Slack, so reminders are still off. Try again later."
    try:
        # also proves the bot can post here
        client.chat_postMessage(
            channel=channel_id,
            text=f"<@{actor}> turned on streak reminders {'' if own else f'for <@{user_id}> '}here, "
            f"{at} their time :fire:",
        )
    except SlackApiError as e:
        if e.response["error"] in GONE:
            return "not_in_channel", "I can't post there yet! Run `/invite @HackaStreak` in the channel, then try again."
        startup.alert(client, "enable", f"Couldn't post in <#{channel_id}>: `{e.response['error']}`")
        return "error", "Couldn't post in that channel, so reminders are still off. Try again later."
    db.add_reminder(channel_id, user_id, tz, ",".join(times) if times else None,
                    current_slot(tz, times or config.REMINDER_TIMES))
    return "ok", f"Reminders are on in <#{channel_id}>, {at} {whose} time."


def due_slot(now, times):
    """The latest reminder due at this local time, like '2026-12-28 18:00', or None."""
    for t in sorted(times, reverse=True):
        start = now.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0)
        if 0 <= now.timestamp() - start.timestamp() < LATE_SECONDS:
            return f"{now:%Y-%m-%d} {t}"
    return None


def day_bounds(now):
    """Local midnight at the start and end of the day."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)
    return start, start + timedelta(days=1)


def get_streak(username):
    code, data = hackatime.get_stats(username)
    if code != 200:
        raise RuntimeError(f"Hackatime returned {code} for {username}")
    return int(data.get("streak", 0))


def save_base_streak(row, now):
    """Just after midnight today can't count yet, so save the streak to compare against later."""
    today = f"{now:%Y-%m-%d}"
    if now.hour != 0 or now.minute >= 14 or row["base_day"] == today:
        return
    try:
        db.set_base_streak(row["channel_id"], row["slack_id"], today, get_streak(db.get_username(row["slack_id"])))
    except (requests.RequestException, RuntimeError) as e:
        # tried again next minute, and check_today copes without it
        log.warning("Couldn't save the starting streak for %s: %s", row["slack_id"], e)


def check_today(row, username, now):
    """Returns (status, streak, seconds). status is 'done', 'needs_time' or 'not_counted'."""
    today = f"{now:%Y-%m-%d}"
    base = row["base_streak"] if row["base_day"] == today else None

    # Hackatime's streak goes up once today counts
    streak = get_streak(username)
    if base is not None and streak > base:
        return "done", streak, None

    seconds = hackatime.get_seconds(username, day_bounds(now)[0], now)
    if seconds < GOAL_SECONDS:
        if base is None:
            db.set_base_streak(row["channel_id"], row["slack_id"], today, streak)
        return "needs_time", streak, seconds

    # enough time, so see if Hackatime has counted it now
    streak = get_streak(username)
    # with no starting streak to compare to, any streak plus 15 minutes today is the best sign we have
    if streak > (base or 0):
        return "done", streak, seconds
    return "not_counted", streak, seconds


def reminder_text(slack_id, username, status, streak, seconds, left_seconds):
    if status == "done":
        return f"🔥 {username} kept their streak going: {streak} day{'' if streak == 1 else 's'}!"
    if status == "not_counted":
        return (
            f"⏳ <@{slack_id}>, you've coded for 15 mins today but Hackatime hasn't counted it towards your streak yet. "
            "Do a few more mins to be safe!"
        )
    mins = max(1, -(-int(GOAL_SECONDS - seconds) // 60))
    hours = max(1, round(left_seconds / 3600))
    goal = f"save your {streak} day streak" if streak else "start a new streak"
    return (
        f"⏳ <@{slack_id}>, {mins} more min{'' if mins == 1 else 's'} of coding to {goal}! "
        f"About {hours}h left today."
    )


def send(client, row, now):
    """Sends one reminder. Returns True if today's streak is done."""
    username = db.get_username(row["slack_id"])
    status, streak, seconds = check_today(row, username, now)
    left = day_bounds(now)[1].timestamp() - now.timestamp()
    client.chat_postMessage(
        channel=row["channel_id"], text=reminder_text(row["slack_id"], username, status, streak, seconds, left)
    )
    return status == "done"


def failure_reason(e, channel_id, slack_id):
    """Describes an error, and turns the reminder off if the bot can't post there any more."""
    if not isinstance(e, SlackApiError):
        return str(e)
    reason = e.response["error"]
    if reason in GONE:
        db.remove_reminder(channel_id, slack_id)
        reason += ", so I turned it off"
    return reason


def send_now(client, rows):
    """Sends reminders straight away, without affecting the scheduled ones. Returns a message for the admin."""
    sent, failures = 0, []
    for row in rows:
        channel, user = row["channel_id"], row["slack_id"]
        try:
            now = datetime.now(ZoneInfo(row["tz"]))
            if send(client, row, now):
                # they've been told they're done, so skip the rest of today's
                db.mark_reminder(channel, user, row["last_slot"], done_day=f"{now:%Y-%m-%d}")
            sent += 1
        except Exception as e:
            log.exception("Couldn't send a reminder for %s in %s", user, channel)
            failures.append(f"• <@{user}> in <#{channel}>: {failure_reason(e, channel, user)}")
    return "\n".join([f"Sent {sent} reminder{'' if sent == 1 else 's'}."] + failures)


def tick(client, utc_now=None):
    utc_now = utc_now or datetime.now(timezone.utc)
    failures = []
    for row in db.get_reminders():
        channel, user = row["channel_id"], row["slack_id"]
        try:
            now = utc_now.astimezone(ZoneInfo(row["tz"]))
            save_base_streak(row, now)
            slot = due_slot(now, row_times(row))
            if not slot or row["last_slot"] == slot or row["done_day"] == slot[:10]:
                continue
            # saved before sending, so a crash can't make it post twice
            db.mark_reminder(channel, user, slot)
            if send(client, row, now):
                db.mark_reminder(channel, user, slot, done_day=slot[:10])
        except Exception as e:
            log.exception("Reminder failed for %s in %s", user, channel)
            failures.append(f"• <@{user}> in <#{channel}>: {failure_reason(e, channel, user)}")
    if failures:
        startup.dm_admins(client, ":warning: *Reminders failed*\n" + "\n".join(failures)[:3000])


def run(client):
    while True:
        try:
            tick(client)
        except Exception as e:
            log.exception("Reminder check failed")
            startup.alert(client, "tick", f"Reminder check failed: `{e}`")
        time.sleep(60)


def start(client):
    threading.Thread(target=run, args=(client,), name="reminders", daemon=True).start()
