# HackaStreak

A partially vibe-coded Slack bot that tells you a user's current [Hackatime](https://hackatime.hackclub.com) streak!

[Hackatime](https://hackatime.hackclub.com) is a Hack Club site that logs your time coding! Check out my stats on my [Hackatime public page](https://hackatime.hackclub.com/@freddie).

This project is partially vibe-coded as I'm new to requests and stuff, but it's a fun project. Made using GPT-5, GitHub Copilot, Claude and my fingers on a keyboard.

> [!NOTE]
> This is currently hosted on a Pi Zero 2 W!

## Usage

| Command | What it does |
| --- | --- |
| `/hackastreak <username>` | Shows anyone's current streak |
| `/hackastreak set <username>` | Links your Hackatime username to your Slack account |
| `/hackastreak` | Shows your own streak (once linked) |
| `/hackastreak remind on` | Turns on reminders about your streak in a channel you manage |
| `/hackastreak remind on 16:00 21:30` | Picks your own times, up to 3 a day |
| `/hackastreak remind off` | Turns them off |
| `/hackastreak help` | Shows how to use the bot |

If a username is the same as a command, put an @ in front: `/hackastreak @help`.

Reminders post at 12:00, 18:00 and 21:00 in your Slack timezone unless you pick your own times. Once Hackatime has counted today towards your streak, the next one says you kept your streak and the rest of that day's are skipped. You can also manage them from the bot's App Home tab. Invite the bot to the channel first. Channel managers come from [Flaron](https://github.com/sadeshmukh/flaron), falling back to the channel's creator.

@mention the bot, or say "hackastreak" in the pingword channel, and it'll react with :eyes_shaking: and send you a message only you can see explaining how to use it.

Admins (set in `.env`) can turn on reminders for anyone in any channel, send them straight away or turn them off from the App Home tab, and get a DM when something fails. They also get usage stats on the bot's App Home tab: who's using it, how often, recent activity and linked accounts. Mentioning the bot does nothing for admins.

Whenever the bot starts it DMs each admin the commit it's running, when it started, and some details about the host and database, and posts "alive again" in the pingword channel (change or disable that with `ALIVE_CHANNEL_ID`).

All data comes from the [Hackatime API](https://hackatime.hackclub.com/api-docs/). Linked accounts and usage logs are kept in a local SQLite file.

## Running it yourself

1. Go to [api.slack.com/apps](https://api.slack.com/apps), **Create New App → From a manifest** and paste in [manifest.yml](manifest.yml).
2. Under **Basic Information**, create an app-level token with the `connections:write` scope. That's your `SLACK_APP_TOKEN`.
3. Install the app to your workspace and copy the **Bot User OAuth Token**. That's your `SLACK_BOT_TOKEN`.
4. Copy `.env.example` to `.env` and fill it in.
5. Invite the bot to the pingword channel (`/invite @HackaStreak`).

It uses Socket Mode, so nothing needs to be exposed to the internet. It just needs outbound access to Slack and Hackatime.

### Raspberry Pi

```sh
git clone <this repo> ~/hackastreak && cd ~/hackastreak
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # then fill it in
.venv/bin/python -m hackastreak
```

To keep it running in the background, use the systemd unit in [deploy/](deploy/hackastreak.service) (change `User` and the paths if needed):

```sh
sudo cp deploy/hackastreak.service /etc/systemd/system/
sudo systemctl enable --now hackastreak
journalctl -u hackastreak -f
```

### Docker / Orchard

```sh
docker build -t hackastreak .
docker run -d --restart unless-stopped --env-file .env -v hackastreak-data:/data hackastreak
```

The database lives in `/data`, so mount a volume there to keep it between restarts. No ports need to be opened.
