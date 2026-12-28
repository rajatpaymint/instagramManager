"""Talks to the creator's own giveaway sender on Cloudflare (cloud/worker.js)."""
import json, urllib.error, urllib.request
from app.store import Refused


class NoAnswer(Exception):
    """It may or may not have happened."""


def post(url, key, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "ReelEngine"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise Refused("Cloudflare did not accept this Mac. Run the Cloudflare setup again.")
        try:
            text = json.loads(e.read())["error"]
        except (ValueError, KeyError, TypeError):
            text = f"error {e.code}"
        raise NoAnswer(text)
    except (OSError, ValueError) as e:
        raise NoAnswer("no internet, or Cloudflare did not answer" if isinstance(e, OSError) else "unreadable answer")


class Cloud:
    def __init__(self, keys, send=post):
        self.keys, self.send = keys, send

    def ready(self):
        k = self.keys()
        return bool(k.get("CLOUD_URL") and k.get("CLOUD_KEY"))

    def call(self, action, **body):
        if not self.ready():
            raise Refused("Cloudflare is not set up yet.")
        k = self.keys()
        return self.send(k["CLOUD_URL"].rstrip("/") + "/" + action, k["CLOUD_KEY"], body)
