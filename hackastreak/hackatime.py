from urllib.parse import quote

import requests

API_URL = "https://hackatime.hackclub.com/api/v1/users/{}/stats"


def get_stats(username):
    """Returns (status_code, data). Raises requests.RequestException on network errors."""
    r = requests.get(
        API_URL.format(quote(username, safe="")),
        headers={"accept": "application/json"},
        timeout=10,
    )
    if r.status_code != 200:
        return r.status_code, None
    return 200, r.json().get("data", {})


def get_seconds(username, start, end):
    """Seconds coded between two datetimes. Raises requests.RequestException if it fails."""
    r = requests.get(
        API_URL.format(quote(username, safe="")),
        params={
            "total_seconds": "true",
            "boundary_aware": "true",  # leaves out browsing, which doesn't count towards streaks
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        },
        headers={"accept": "application/json"},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["total_seconds"]
