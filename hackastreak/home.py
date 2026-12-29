from . import config, db, reminders

DEFAULT_TIMES_TEXT = "12:00, 18:00 and 21:00"

HELP_TEXT = (
    "*How to use HackaStreak* :fire:\n"
    "• `/hackastreak <username>` – see anyone's current <https://hackatime.hackclub.com|Hackatime> streak\n"
    "• `/hackastreak set <username>` – link your Hackatime username to your Slack account\n"
    "• `/hackastreak` – once linked, shows your own streak\n"
    f"• `/hackastreak remind on` – channel managers can get reminders about their own streak in their channel, "
    f"at {DEFAULT_TIMES_TEXT}. `/hackastreak remind off` stops them\n"
    f"• `/hackastreak remind on 16:00 21:30` – picks your own times, up to {config.MAX_REMINDER_TIMES} a day\n"
    "• `/hackastreak help` – shows this\n\n"
    "If a username is the same as a command, put an @ in front, e.g. `/hackastreak @help`. "
    "Your Hackatime username is the one in your profile URL, e.g. `hackatime.hackclub.com/@freddie`. "
    "Private profiles can't be looked up."
)


ADMIN_HELP_TEXT = (
    "*Admins:* use the menu next to a reminder to send it now, change its times or turn it off. "
    "`/hackastreak remind now` sends everyone's in the channel you're in."
)

TIME_BLOCKS = [f"time{n}" for n in range(1, config.MAX_REMINDER_TIMES + 1)]


def plain(text):
    return {"type": "plain_text", "text": text}


def time_inputs(times):
    blocks = []
    for n, block_id in enumerate(TIME_BLOCKS):
        picker = {"type": "timepicker", "action_id": "value", "placeholder": plain("No reminder")}
        if n < len(times):
            picker["initial_time"] = times[n]
        blocks.append({
            "type": "input",
            "block_id": block_id,
            "optional": True,
            "label": plain(f"Reminder {n + 1}"),
            "element": picker,
        })
    return blocks


def times_modal(row):
    return {
        "type": "modal",
        "callback_id": "remind_times_save",
        "private_metadata": f"{row['channel_id']}:{row['slack_id']}",
        "title": plain("Reminder times"),
        "submit": plain("Save"),
        "blocks": [
            section(f"When should <@{row['slack_id']}> be reminded in <#{row['channel_id']}>? Times are in `{row['tz']}`."),
            *time_inputs(reminders.row_times(row)),
        ],
    }


def setup_modal():
    return {
        "type": "modal",
        "callback_id": "remind_admin_save",
        "title": plain("Set up reminders"),
        "submit": plain("Turn on"),
        "blocks": [
            {
                "type": "input",
                "block_id": "user",
                "label": plain("Whose streak?"),
                "element": {"type": "users_select", "action_id": "value"},
            },
            {
                "type": "input",
                "block_id": "channel",
                "label": plain("Which channel?"),
                "hint": plain("HackaStreak needs to be in it. It'll post a message there saying you set this up."),
                "element": {
                    "type": "conversations_select",
                    "action_id": "value",
                    "filter": {"include": ["public", "private"]},
                },
            },
            section("Times are in their timezone."),
            *time_inputs(config.REMINDER_TIMES),
        ],
    }


def when(ts):
    return f"<!date^{ts}^{{date_short_pretty}} {{time}}|{ts}>"


def section(text):
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:3000]}}


def lines(rows, fmt, empty="_nothing yet_"):
    return "\n".join(fmt(r) for r in rows) or empty


def option(text, value):
    return {"text": plain(text), "value": value}


def reminder_menu(row, rows, admin):
    target = f"{row['channel_id']}:{row['slack_id']}"
    options = [option("Change times", f"times:{target}"), option("Turn off", f"off:{target}")]
    if admin:
        options.append(option("Send now", f"now:{target}"))
        if sum(r["channel_id"] == row["channel_id"] for r in rows) > 1:
            options.append(option("Send all in this channel now", f"all:{target}"))
    return {"type": "overflow", "action_id": "remind_menu", "options": options}


def reminder_blocks(rows, notice=None, admin=False):
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": "Streak reminders"}}]
    if notice:
        blocks.append(section(notice))
    blocks.append({
        **section(f"Get reminders about your streak in a channel you manage, at {DEFAULT_TIMES_TEXT} your time. "
                  "You can change the times once it's on."),
        "accessory": {
            "type": "conversations_select",
            "action_id": "remind_add",
            "placeholder": {"type": "plain_text", "text": "Add a channel"},
            "filter": {"include": ["public"]},
        },
    })
    if admin:
        blocks.append(section(ADMIN_HELP_TEXT))
        blocks.append({
            "type": "actions",
            "elements": [{
                "type": "button",
                "action_id": "remind_admin_open",
                "text": {"type": "plain_text", "text": "Set up for someone"},
            }],
        })
    # Slack allows 100 blocks in a view
    for r in rows[:50]:
        blocks.append({
            **section(f"<#{r['channel_id']}> – <@{r['slack_id']}>, at {reminders.times_text(reminders.row_times(r))}"),
            "accessory": reminder_menu(r, rows, admin),
        })
    if len(rows) > 50:
        blocks.append(section(f"_and {len(rows) - 50} more_"))
    return blocks


def user_view(user_id, notice=None):
    blocks = reminder_blocks(db.get_reminders(user_id), notice)
    return {"type": "home", "blocks": [*blocks, {"type": "divider"}, section(HELP_TEXT)]}


def admin_view(notice=None):
    s = db.stats()
    peak = max((d["n"] for d in s["daily"]), default=1)

    blocks = [
        *reminder_blocks(db.get_reminders(), notice, admin=True),
        {"type": "divider"},
        {"type": "header", "text": {"type": "plain_text", "text": "HackaStreak usage"}},
        {
            "type": "actions",
            "elements": [{"type": "button", "action_id": "home_refresh", "text": {"type": "plain_text", "text": "Refresh"}}],
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Today (UTC)*\n{s['today']} uses, {s['unique_today']} people"},
                {"type": "mrkdwn", "text": f"*Last 7 days*\n{s['week']} uses"},
                {"type": "mrkdwn", "text": f"*All time*\n{s['total']} uses, {s['unique_users']} people"},
                {"type": "mrkdwn", "text": f"*Linked accounts*\n{s['linked_users']}"},
                {"type": "mrkdwn", "text": f"*Errors*\n{s['errors']}"},
                {"type": "mrkdwn", "text": "*By type*\n" + lines(s["by_kind"], lambda r: f"{r['kind']}: {r['n']}", "–")},
            ],
        },
        {"type": "divider"},
        section("*Daily usage*\n" + lines(
            s["daily"],
            lambda r: f"`{r['day']}` {'█' * max(1, round(r['n'] / peak * 20))} {r['n']} ({r['users']} people)",
        )),
        section("*Top users*\n" + lines(
            s["top_users"],
            lambda r: f"<@{r['slack_id']}> – {r['n']} uses, last {when(r['last'])}",
        )),
        section("*Most looked-up usernames*\n" + lines(s["top_lookups"], lambda r: f"`{r['detail']}` – {r['n']}")),
        {"type": "divider"},
        section("*Latest activity*\n" + lines(
            s["recent"],
            lambda r: f"{when(r['ts'])} <@{r['slack_id']}> *{r['kind']}*"
            + (f" `{r['detail']}`" if r["detail"] else "")
            + (f" → {r['outcome']}" if r["outcome"] else "")
            # DMs don't render as channel links
            + (f" in <#{r['channel_id']}>" if r["channel_id"] and r["channel_id"][0] in "CG" else ""),
        )),
        section("*Linked accounts*\n" + lines(
            s["users"],
            lambda r: f"<@{r['slack_id']}> → `{r['username']}` (set {when(r['updated_at'])})",
        )),
        {"type": "divider"},
        section(HELP_TEXT),
    ]
    return {"type": "home", "blocks": blocks}
