from urllib.parse import quote

import requests

API_URL = "https://flaron.halceon.dev/channel/{}"


def get_managers(channel_id):
    """Slack IDs of a public channel's managers. Raises RequestException or ValueError if Flaron fails."""
    r = requests.get(API_URL.format(quote(channel_id, safe="")), timeout=5)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        raise ValueError("Unexpected response from Flaron")
    return data.get("managers") or []
