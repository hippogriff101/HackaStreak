import logging
import re

import requests
from slack_bolt import App
from slack_sdk.errors import SlackApiError

from . import config, db, hackatime, home, reminders, startup

log = logging.getLogger(__name__)

app = App(token=config.SLACK_BOT_TOKEN)

SETUP_TEXT = (
    "You haven't linked your Hackatime account yet! Run `/hackastreak set <hackatime_username>` "
    "and then `/hackastreak` on its own will show your streak.\n"
    "Or look anyone up with `/hackastreak <hackatime_username>`."
)


def fetch_streak(username):
    """Returns (status, streak). status is 'ok', 'not_found', 'private' or 'error'."""
    try:
        code, data = hackatime.get_stats(username)
    except requests.exceptions.RequestException:
        log.exception("Network error while connecting to Hackatime API")
        return "error", None
    if code == 200:
        return "ok", int(data.get("streak", 0))
    if code == 404:
        return "not_found", None
    if code == 403:
        return "private", None
    log.warning("Hackatime API error: %s", code)
    return "error", None


def streak_message(username, own=False):
    status, streak = fetch_streak(username)
    if status == "ok":
        who = "Your" if own else f"{username}'s"
        return status, f"🔥 {who} current Hackatime streak is {streak} day/s."
    if status == "not_found":
        return status, f"User '{username}' does not exist."
    if status == "private":
        return status, f"User '{username}' has a private profile."
    return status, "Couldn't reach the Hackatime API. Try again later."


def remind_command(client, respond, command, args):
    user_id = command["user_id"]
    channel_id = command["channel_id"]
    channel_name = command.get("channel_name", "")
    action = args[0].lower() if args else ""
    row = db.get_reminder(channel_id, user_id)

    if channel_id.startswith("D") or channel_name.startswith("mpdm-"):
        outcome, msg = "bad_channel", "Reminders only work in channels."
    elif action == "on":
        try:
            times = reminders.parse_times(" ".join(args[1:])) if len(args) > 1 else None
        except ValueError as e:
            outcome, msg = "bad_times", str(e)
        else:
            outcome, msg = reminders.enable(client, user_id, channel_id, in_channel=True, times=times)
    elif action == "off":
        removed = db.remove_reminder(channel_id, user_id)
        outcome = "off" if removed else "not_on"
        msg = "Your reminders are off in this channel." if removed else "You don't have reminders on in this channel."
    elif action == "now" and reminders.is_admin(user_id):
        rows = db.get_channel_reminders(channel_id)
        outcome = "sent" if rows else "not_on"
        msg = reminders.send_now(client, rows) if rows else "Nobody has reminders on in this channel."
    else:
        state = f"on here, at {reminders.times_text(reminders.row_times(row))} your time" if row else "off here"
        outcome = "status"
        msg = (
            f"Your reminders are {state}. Use `/hackastreak remind on` or `/hackastreak remind off`, "
            "or pick your own times with `/hackastreak remind on 16:00 21:30`."
        )
    respond(msg)
    db.log_event(user_id, "remind", channel_id, action or None, outcome)


def clean_username(text):
    return text.strip().lstrip("@")


@app.command("/hackastreak")
def streak_command(ack, respond, command, client):
    ack()
    user_id = command["user_id"]
    channel_id = command.get("channel_id")
    args = command.get("text", "").split()

    # a leading @ always means a username, so "@help" looks up a user called help
    if args and args[0].lower() == "help":
        respond(home.HELP_TEXT)
        db.log_event(user_id, "help", channel_id)
        return

    if args and args[0].lower() == "remind":
        remind_command(client, respond, command, args[1:])
        return

    if args and args[0].lower() == "set":
        if len(args) != 2:
            respond("Try this: `/hackastreak set <hackatime_username>`")
            db.log_event(user_id, "set", channel_id, outcome="bad_usage")
            return
        username = clean_username(args[1])
        status, _ = fetch_streak(username)
        if status == "not_found":
            respond(f"Couldn't find a Hackatime user called '{username}', double check the spelling!")
        elif status == "error":
            respond("Couldn't reach the Hackatime API to check that username. Try again later.")
        else:
            db.set_username(user_id, username)
            msg = f"Linked you to `{username}`! Now just run `/hackastreak` to see your streak."
            if status == "private":
                msg += "\nHeads up: that profile is private, so your streak won't show until it's public."
            respond(msg)
        log.info("%s set username %s (%s)", user_id, username, status)
        db.log_event(user_id, "set", channel_id, username, status)
        return

    if args:
        username = clean_username(args[0])
        status, msg = streak_message(username)
        respond(msg)
        log.info("%s looked up %s (%s)", user_id, username, status)
        db.log_event(user_id, "lookup", channel_id, username, status)
        return

    username = db.get_username(user_id)
    if not username:
        respond(SETUP_TEXT)
        db.log_event(user_id, "self", channel_id, outcome="not_linked")
        return
    status, msg = streak_message(username, own=True)
    respond(msg)
    log.info("%s looked up own streak %s (%s)", user_id, username, status)
    db.log_event(user_id, "self", channel_id, username, status)


def send_help(client, event, kind):
    channel = event["channel"]
    user = event["user"]
    try:
        client.reactions_add(channel=channel, timestamp=event["ts"], name="eyes_shaking")
    except SlackApiError as e:
        if e.response["error"] != "already_reacted":
            log.warning("Couldn't react: %s", e.response["error"])
    client.chat_postEphemeral(
        channel=channel,
        user=user,
        thread_ts=event.get("thread_ts"),
        text=home.HELP_TEXT,
    )
    log.info("Sent help to %s in %s (%s)", user, channel, kind)
    db.log_event(user, kind, channel)


@app.event("app_mention")
def on_mention(event, client):
    # other bots can mention us too, and there's nobody to send help to
    if not event.get("user") or event.get("bot_id") or event["user"] in config.ADMIN_USER_IDS:
        return
    send_help(client, event, "mention")


@app.event("message")
def on_message(event, client, context):
    if event.get("channel") != config.PINGWORD_CHANNEL_ID:
        return
    if event.get("bot_id") or event.get("subtype") not in (None, "thread_broadcast", "file_share"):
        return
    text = event.get("text", "")
    # mentions are already handled by on_mention
    if f"<@{context.bot_user_id}>" in text:
        return
    # ignore formatting, spacing and case so *Hacka Streak* etc. still count
    if "hackastreak" in re.sub(r"[^a-z]", "", text.lower()):
        send_help(client, event, "pingword")


def publish_home(client, user_id, notice=None):
    view = home.admin_view(notice) if user_id in config.ADMIN_USER_IDS else home.user_view(user_id, notice)
    client.views_publish(user_id=user_id, view=view)


@app.event("app_home_opened")
def on_home_opened(event, client):
    if event.get("tab") == "home":
        publish_home(client, event["user"])


@app.action("home_refresh")
def on_home_refresh(ack, body, client):
    ack()
    publish_home(client, body["user"]["id"])


@app.action("remind_add")
def on_remind_add(ack, body, action, client):
    ack()
    user_id = body["user"]["id"]
    channel_id = action.get("selected_conversation")
    if not channel_id:
        return
    outcome, msg = reminders.enable(client, user_id, channel_id)
    db.log_event(user_id, "remind", channel_id, "on", outcome)
    publish_home(client, user_id, msg)


def modal_times(ack, view):
    """Acks a modal and returns the times picked in it, or shows an error and returns None."""
    values = view["state"]["values"]
    picked = [values[b]["value"].get("selected_time") for b in home.TIME_BLOCKS]
    try:
        times = reminders.parse_times(" ".join(t for t in picked if t))
    except ValueError as e:
        ack(response_action="errors", errors={home.TIME_BLOCKS[0]: str(e)})
        return None
    ack()
    return times


@app.view("remind_times_save")
def on_remind_times_save(ack, body, view, client):
    times = modal_times(ack, view)
    if not times:
        return
    user_id = body["user"]["id"]
    channel_id, owner = view["private_metadata"].split(":")
    row = db.get_reminder(channel_id, owner)
    if not row or (owner != user_id and not reminders.is_admin(user_id)):
        return
    reminders.change_times(row, times)
    db.log_event(user_id, "remind", channel_id, "times", "ok")
    publish_home(client, user_id, f"Reminders in <#{channel_id}> are now at {reminders.times_text(times)}.")


@app.action("remind_admin_open")
def on_remind_admin_open(ack, body, client):
    ack()
    if reminders.is_admin(body["user"]["id"]):
        client.views_open(trigger_id=body["trigger_id"], view=home.setup_modal())


@app.view("remind_admin_save")
def on_remind_admin_save(ack, body, view, client):
    times = modal_times(ack, view)
    if not times:
        return
    admin = body["user"]["id"]
    if not reminders.is_admin(admin):
        return
    values = view["state"]["values"]
    user_id = values["user"]["value"]["selected_user"]
    channel_id = values["channel"]["value"]["selected_conversation"]
    outcome, msg = reminders.enable(client, user_id, channel_id, actor=admin, times=times)
    db.log_event(admin, "remind", channel_id, f"on for {user_id}", outcome)
    publish_home(client, admin, msg)


@app.action("remind_menu")
def on_remind_menu(ack, body, action, client):
    """The menu next to each reminder. People can manage their own, admins can manage everyone's."""
    ack()
    user_id = body["user"]["id"]
    admin = reminders.is_admin(user_id)
    choice, channel_id, owner = action["selected_option"]["value"].split(":")
    if not admin and (owner != user_id or choice not in ("times", "off")):
        return
    if choice == "times":
        row = db.get_reminder(channel_id, owner)
        if row:
            client.views_open(trigger_id=body["trigger_id"], view=home.times_modal(row))
        else:
            publish_home(client, user_id, "Those reminders are already off.")
        return
    if choice == "off":
        db.remove_reminder(channel_id, owner)
        msg = f"Turned off <@{owner}>'s reminders in <#{channel_id}>."
    else:
        rows = db.get_channel_reminders(channel_id)
        if choice == "now":
            rows = [r for r in rows if r["slack_id"] == owner]
        msg = reminders.send_now(client, rows)
    db.log_event(user_id, "remind", channel_id, choice, "ok")
    publish_home(client, user_id, msg)


@app.error
def on_error(error, client):
    log.error("Something failed while handling a Slack event", exc_info=error)
    startup.alert(client, "handler", f"Something failed while handling a Slack event: `{error}`")
