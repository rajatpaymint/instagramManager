"""The creator's own Instagram page: totals, daily viewers, every reel, and a daily record Meta does not keep."""
import json, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from app import files
from app.sources import SourceError, fetch
from app.store import Refused, now

DAY = 86400
TOTALS = ("views", "viewers", "reach", "accounts_engaged", "total_interactions", "likes", "comments", "saves",
          "shares", "reposts", "profile_views", "website_clicks")
POST = ("views", "viewers", "reach", "total_interactions", "likes", "comments", "saved", "shares", "reposts")
REEL = POST + ("reels_skip_rate", "ig_reels_avg_watch_time", "ig_reels_video_view_total_time")
AUDIENCE = ("country", "city", "age", "gender")
SHOWS_AUDIENCE = 100  # Meta's own minimum number of followers
NEWEST = 50


def totals(answer):
    """Metric names to numbers, for both ways Meta writes them."""
    out = {}
    for m in answer.get("data", []):
        if "total_value" in m:
            out[m["name"]] = m["total_value"].get("value")
        elif m.get("values"):
            out[m["name"]] = m["values"][0].get("value")
    return out


def split(answer):
    """One metric divided by its breakdown, largest first."""
    for m in answer.get("data", []):
        for b in m.get("total_value", {}).get("breakdowns", []):
            rows = [[" ".join(r["dimension_values"]), r["value"]] for r in b.get("results", [])]
            return sorted(rows, key=lambda r: -r[1])
    return []


class Page:
    def __init__(self, sources):
        self.s = sources
        self.cache = sources.root / "logs/instagram.json"
        self.history = sources.root / "logs/instagram_history.json"
        self.lock = threading.Lock()
        self.problem = ""

    def load(self, path, default):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def save(self, path, data):
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def view(self):
        data, days = self.load(self.cache, None), self.load(self.history, {})
        out = {"problem": self.problem, "page": data, "followers": [[d, days[d]["followers"]] for d in sorted(days)]}
        if data:
            earlier = [d for d in sorted(days) if d < data["at"][:10]]
            old = days[earlier[-1]] if earlier else None
            out["since"] = earlier[-1] if earlier else None
            for p in data["posts"]:
                p["gained"] = p["views"] - old["views"][p["id"]] if old and p["views"] is not None and old["views"].get(p["id"]) is not None else None
        return out

    # ---- reading Meta
    def ask(self, path, **q):
        c, token = self.s.config(), self.s.keys().get("META_ACCESS_TOKEN")
        if not token:
            raise Refused("Add your Instagram key in Sources first.")
        files.ready(self.s.root)
        path = path.replace("me", c["instagram_user_id"], 1) if path.split("/")[0] == "me" else path
        return json.loads(fetch(f"https://graph.facebook.com/{c['graph_version']}/{path}?{urllib.parse.urlencode(q)}", token))

    def post(self, m):
        reel = m.get("media_product_type") == "REELS"
        out = {"id": m["id"], "title": " ".join((m.get("caption") or "").split())[:200], "url": m.get("permalink", ""),
               "date": m.get("timestamp", ""), "reel": reel, "problem": ""}
        got = {}
        try:
            got = totals(self.ask(m["id"] + "/insights", metric=",".join(REEL if reel else POST)))
        except SourceError as e:
            out["problem"] = str(e)
        out.update({k: got.get(k) for k in REEL})
        out["likes"] = got.get("likes", m.get("like_count"))
        out["comments"] = got.get("comments", m.get("comments_count"))
        return out

    def refresh(self):
        """About 10 requests, plus one for each post. Free."""
        if not self.lock.acquire(blocking=False):
            raise Refused("Already reading your page. Try again in a few seconds.")
        try:
            end, day = int(time.time()), {"period": "day", "metric_type": "total_value"}
            total = lambda a, b: totals(self.ask("me/insights", metric=",".join(TOTALS), since=end - a * DAY, until=end - b * DAY, **day))
            with ThreadPoolExecutor(6) as pool:
                profile = pool.submit(self.ask, "me", fields="username,name,followers_count,follows_count,media_count")
                media = pool.submit(self.ask, "me/media", limit=NEWEST, fields="id,caption,permalink,timestamp,media_product_type,like_count,comments_count")
                spans = {n: (pool.submit(total, n, 0), pool.submit(total, 2 * n, n)) for n in (7, 28)}
                who = pool.submit(self.ask, "me/insights", metric="views", breakdown="follow_type", since=end - 28 * DAY, until=end, **day)
                daily = pool.submit(self.ask, "me/insights", metric="viewers", period="day", metric_type="time_series", since=end - 28 * DAY, until=end)
                profile = profile.result()
                audience = {}
                if profile["followers_count"] >= SHOWS_AUDIENCE:
                    audience = {b: pool.submit(self.ask, "me/insights", metric="follower_demographics", period="lifetime",
                                               metric_type="total_value", timeframe="this_month", breakdown=b) for b in AUDIENCE}
                posts = list(pool.map(self.post, media.result().get("data", [])))
                series = next((m["values"] for m in daily.result().get("data", [])), [])
                data = {"at": now(), "username": profile["username"], "followers": profile["followers_count"],
                        "following": profile["follows_count"], "media": profile["media_count"],
                        "spans": {str(n): {"now": a.result(), "before": b.result()} for n, (a, b) in spans.items()},
                        "who": split(who.result()), "days": [[v["end_time"], v["value"]] for v in series],
                        "audience": {b: split(f.result())[:8] for b, f in audience.items()}, "posts": posts}
            self.save(self.cache, data)
            days = self.load(self.history, {})
            days[date.today().isoformat()] = {"followers": data["followers"], "views": {p["id"]: p["views"] for p in posts}}
            self.save(self.history, days)
            self.problem = ""
        except (SourceError, Refused) as e:
            self.problem = str(e)
            raise Refused(f"Your page could not be read: {e}")
        except (KeyError, ValueError, TypeError) as e:
            self.problem = f"Meta's answer was not what its docs describe ({type(e).__name__})."
            raise Refused(self.problem)
        finally:
            self.lock.release()
