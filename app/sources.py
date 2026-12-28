"""Collects public signals without AI. Every source reports what it found or why it could not."""
import json, os, re, statistics, threading, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from app import files
from app.store import Refused, now

AGENT = "ReelEngine/1.0 (personal local app)"
MAX_BYTES = 6_000_000
KEYS = ("META_ACCESS_TOKEN", "X_BEARER_TOKEN", "CLOUD_URL", "CLOUD_KEY")
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/",
      "y": "http://www.youtube.com/xml/schemas/2015"}


class SourceError(Exception):
    """Short reason, never containing a key or a full address."""


class Keep(urllib.request.HTTPRedirectHandler):
    """Never carry a key to another address."""
    def redirect_request(self, req, *args):
        if req.has_header("Authorization"):
            raise SourceError("unexpected redirect")
        return super().redirect_request(req, *args)


def wait_for(headers):
    """How long the source asks us to wait, at most 15 seconds."""
    for name in ("Retry-After", "x-ratelimit-reset"):
        try:
            return max(1, min(15, float(headers.get(name)) + 1))
        except (TypeError, ValueError):
            pass
    return 5


def fetch(url, token=None):
    if not url.startswith("https://"):
        raise SourceError("address must be https")
    headers = {"User-Agent": AGENT}
    if token:
        headers["Authorization"] = "Bearer " + token
    for attempt in range(3):
        try:
            with urllib.request.build_opener(Keep).open(urllib.request.Request(url, headers=headers), timeout=20) as r:
                data = r.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise SourceError("answer was too large")
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2 and not token:
                time.sleep(wait_for(e.headers))
                continue
            if e.code >= 500 and attempt < 2:
                time.sleep(1)
                continue
            detail = ""
            if token:
                try:
                    body = json.loads(e.read(20_000))
                    err = body.get("error")
                    detail = (err.get("message", "") if isinstance(err, dict) else "") or body.get("detail", "")
                except (ValueError, AttributeError):
                    pass
            raise SourceError(f"error {e.code}. {str(detail).replace(token or ' ', '')[:200]}".strip())
        except (OSError, urllib.error.URLError):
            if attempt == 2:
                raise SourceError("no answer")
            time.sleep(1)


def xml(data):
    if b"<!ENTITY" in data:
        raise SourceError("unsafe feed")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise SourceError("feed could not be read")


def day(text):
    """Any feed date as an aware datetime, or None."""
    try:
        d = datetime.fromisoformat(text)
    except ValueError:
        try:
            d = parsedate_to_datetime(text)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def item(source, who, title, url, date, **extra):
    return {"source": source, "who": who, "title": " ".join((title or "").split())[:240], "url": url or "",
            "date": date.isoformat() if date else "", **extra}


def recent(items, days):
    edge = datetime.now(timezone.utc) - timedelta(days=days)
    return [i for i in items if not i["date"] or datetime.fromisoformat(i["date"]) >= edge]


# YouTube's feed holds only the latest 15 posts, split between Shorts and long videos.
ENOUGH = {"YouTube": 5}


def add_multiples(items, minimum=10, hours=48):
    """Views against that account's own median for the same format, ignoring posts under 48 hours old."""
    edge = datetime.now(timezone.utc) - timedelta(hours=hours)
    old = lambda i: not i["date"] or datetime.fromisoformat(i["date"]) <= edge
    groups = {}
    for i in items:
        if old(i) and i.get("views"):
            groups.setdefault((i["source"], i["who"], i.get("format")), []).append(i["views"])
    for i in items:
        seen = groups.get((i["source"], i["who"], i.get("format")), [])
        i["compared_with"] = len(seen)
        i["multiple"] = (round(i["views"] / statistics.median(seen), 1)
                         if i.get("views") and old(i) and len(seen) >= ENOUGH.get(i["source"], minimum) else None)
    return sorted(items, key=lambda i: -(i["multiple"] or 0))


# ---- one function per source
def rss(source, name, url, days, limit=25):
    out = []
    for e in xml(fetch(url)).iter("item"):
        out.append(item(source, name, e.findtext("title"), e.findtext("link"), day(e.findtext("pubDate") or "")))
    return recent(out, days)[:limit]


def reddit(subs):
    """One request for all of them, because Reddit limits how often anyone may ask."""
    out = []
    for e in xml(fetch(f"https://www.reddit.com/r/{'+'.join(subs)}/top/.rss?t=week&limit=50")).findall("a:entry", NS):
        group = e.find("a:category", NS)
        link = e.find("a:link", NS)
        out.append(item("Reddit", group.get("label", "Reddit") if group is not None else "Reddit", e.findtext("a:title", "", NS), link.get("href") if link is not None else "",
                        day(e.findtext("a:published", "", NS) or e.findtext("a:updated", "", NS))))
    return out[:50]


def hacker_news(query):
    since = int(time.time()) - 7 * 86400
    q = urllib.parse.urlencode({"tags": "story", "query": query, "hitsPerPage": 20,
                                "numericFilters": f"created_at_i>{since},points>20"})
    hits = json.loads(fetch("https://hn.algolia.com/api/v1/search?" + q))["hits"]
    return [item("Hacker News", "Hacker News", h["title"], f"https://news.ycombinator.com/item?id={h['objectID']}",
                 day(h["created_at"]), points=h["points"], comments=h["num_comments"]) for h in hits]


def youtube(account):
    root = xml(fetch("https://www.youtube.com/feeds/videos.xml?channel_id=" + account["youtube"]))
    out = []
    for e in root.findall("a:entry", NS):
        stats = e.find("m:group/m:community/m:statistics", NS)
        rating = e.find("m:group/m:community/m:starRating", NS)
        link = e.find("a:link", NS)
        out.append(item("YouTube", account["username"], e.findtext("a:title", "", NS), link.get("href"),
                        day(e.findtext("a:published", "", NS)), views=int(stats.get("views")) if stats is not None else 0,
                        likes=int(rating.get("count")) if rating is not None else None,
                        caption=(e.findtext("m:group/m:description", "", NS) or "")[:600],
                        format="Short" if "/shorts/" in link.get("href") else "Long video"))
    return out


def instagram(account, token, user_id, version):
    fields = ("business_discovery.username(%s){followers_count,media.limit(40){caption,permalink,timestamp,"
              "media_product_type,like_count,comments_count,view_count}}" % account["username"])
    q = urllib.parse.urlencode({"fields": fields})
    data = json.loads(fetch(f"https://graph.facebook.com/{version}/{user_id}?{q}", token))["business_discovery"]
    out = []
    for m in data.get("media", {}).get("data", []):
        if m.get("media_product_type") == "REELS" and len(out) < 30:
            out.append(item("Instagram", account["username"], m.get("caption"), m.get("permalink"),
                            day(m.get("timestamp", "")), views=m.get("view_count") or 0,
                            likes=m.get("like_count"), comments=m.get("comments_count"),
                            caption=(m.get("caption") or "")[:1200]))
    return out


def x_posts(query, token, count):
    q = urllib.parse.urlencode({"query": query, "max_results": max(10, min(100, count)), "sort_order": "relevancy",
                                "post.fields": "created_at,public_metrics"})
    data = json.loads(fetch("https://api.x.com/2/tweets/search/recent?" + q, token)).get("data", [])
    out = []
    for p in data:
        m = p.get("public_metrics", {})
        out.append(item("X", "X", p["text"], f"https://x.com/i/status/{p['id']}", day(p.get("created_at", "")),
                        likes=m.get("like_count"), reposts=m.get("repost_count", m.get("retweet_count")),
                        views=m.get("impression_count")))
    return out


def find_channel(link):
    """A YouTube channel ID from a channel link."""
    parts = urllib.parse.urlsplit(link.strip())
    if parts.scheme != "https" or parts.hostname not in ("www.youtube.com", "youtube.com"):
        raise Refused("Paste a channel link that starts with https://www.youtube.com/")
    if m := re.match(r"/channel/(UC[\w-]{22})", parts.path):
        return m[1]
    if not re.fullmatch(r"/@[^/]+/?", parts.path):
        raise Refused("Open the channel's main page and copy that link.")
    try:
        page = fetch("https://www.youtube.com" + urllib.parse.quote(parts.path, safe="/@%"))
    except SourceError as e:
        raise Refused(f"YouTube did not open that channel: {e}")
    m = re.search(rb"feeds/videos\.xml\?channel_id=(UC[\w-]{22})", page)
    if not m:
        raise Refused("That channel was not found.")
    return m[1].decode()


class Sources:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()

    def config(self):
        return {**files.load(self.root, "config/sources.json"),
                "instagram_user_id": files.load(self.root, "config/page.json").get("instagram_user_id", "")}

    # ---- keys: written from the page, never sent back to it
    def keys(self):
        found = {}
        env = self.root / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                name, _, value = line.partition("=")
                if name.strip() in KEYS and value.strip():
                    found[name.strip()] = value.strip()
        return found

    def set_key(self, name, value):
        value = value.strip()
        if name not in KEYS:
            raise Refused("Unknown key.")
        if value and not re.fullmatch(r"[\x21-\x7e]{20,2000}", value):
            raise Refused("That does not look like a full key. Copy it again.")
        with self.lock:
            env = self.root / ".env"
            lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
            lines = [l for l in lines if l.partition("=")[0].strip() != name] + ([f"{name}={value}"] if value else [])
            tmp = self.root / ".env.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            os.replace(tmp, env)

    # ---- X costs money per post, so it has its own cap
    def x_spent(self):
        path = self.root / "logs/x_usage.jsonl"
        if not path.exists():
            return 0
        runs = [json.loads(l) for l in path.read_text().splitlines()]
        return round(sum(r["usd"] for r in runs if r["at"].startswith(now()[:7])), 3)

    def x_search(self, query, token, count):
        c = self.config()["x"]
        with self.lock:
            if self.x_spent() + count * c["usd_per_post"] > c["monthly_usd"]:
                raise SourceError(f"this month's ${c['monthly_usd']} X cap is reached")
            posts = x_posts(query, token, count)
            path = self.root / "logs/x_usage.jsonl"
            path.parent.mkdir(exist_ok=True)
            with path.open("a") as f:
                f.write(json.dumps({"at": now(), "posts": len(posts), "usd": len(posts) * c["usd_per_post"]}) + "\n")
        return posts

    # ---- collecting
    def _collect(self, jobs, off):
        """jobs: (source, label, function). One failure never stops the rest."""
        items, report = [], {}
        with ThreadPoolExecutor(8) as pool:
            futures = [(source, label, pool.submit(f)) for source, label, f in jobs]
            for source, label, future in futures:
                r = report.setdefault(source, {"source": source, "status": "ok", "count": 0, "problems": []})
                try:
                    got = future.result()
                    items += got
                    r["count"] += len(got)
                except SourceError as e:
                    r["problems"].append(f"{label}: {e}")
                except Exception as e:
                    r["problems"].append(f"{label}: unexpected answer ({type(e).__name__})")
        for r in report.values():
            if r["problems"]:
                r["status"] = "partly" if r["count"] else "failed"
        for source, why in off.items():
            report[source] = {"source": source, "status": "off", "count": 0, "problems": [why]}
        return {"at": now(), "items": items, "report": list(report.values())}

    def signals(self):
        c, keys = self.config(), self.keys()
        jobs = [("News", f["name"], lambda f=f: rss("News", f["name"], f["url"], 7)) for f in c["news"]]
        jobs += [("Google Trends", f["name"], lambda f=f: rss("Google Trends", f["name"], f["url"], 3, 40)) for f in c["trends"]]
        jobs += [("Hacker News", "search", lambda: hacker_news(c["hacker_news"]))]
        off = {}
        if c["reddit"]:
            jobs += [("Reddit", "top posts", lambda: reddit(c["reddit"]))]
        else:
            off["Reddit"] = "Reddit refuses direct reading. Agents only see it through web search."
        if token := keys.get("X_BEARER_TOKEN"):
            jobs += [("X", f"search {n + 1}", lambda q=q: self.x_search(q, token, c["x"]["posts_per_query"]))
                     for n, q in enumerate(c["x"]["queries"])]
        else:
            off["X"] = "Add an X key to read posts directly. Until then agents only see X through web search."
        return self._collect(jobs, off)

    def competitors(self, max_hours=12):
        """Free, so it is cached only to be polite to the sources."""
        cache = self.root / "logs/competitors.json"
        accounts = files.load(self.root, "config/competitors.json")["accounts"]
        c, token = self.config(), self.keys().get("META_ACCESS_TOKEN")
        setup = [accounts, bool(token)]
        if cache.exists():
            old = json.loads(cache.read_text(encoding="utf-8"))
            if old["setup"] == setup and datetime.now().astimezone() - datetime.fromisoformat(old["at"]) < timedelta(hours=max_hours):
                return old
        jobs = [("YouTube", a["username"], lambda a=a: youtube(a)) for a in accounts if a.get("youtube")]
        off = {}
        if token:
            jobs += [("Instagram", a["username"], lambda a=a: instagram(a, token, c["instagram_user_id"], c["graph_version"]))
                     for a in accounts]
        else:
            off["Instagram"] = "Add a Meta token to read competitors' reels."
        out = {**self._collect(jobs, off), "setup": setup}
        out["items"] = add_multiples(out["items"])
        cache.parent.mkdir(exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache)
        return out

    def cached_competitors(self):
        cache = self.root / "logs/competitors.json"
        return json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {"at": None, "items": [], "report": []}

    def connect(self):
        """Finds the account ID behind the key, so nobody has to look it up."""
        if files.is_sample(self.root):
            raise Refused("The key was saved. Now put your own details in my/config/page.json, then test it again.")
        page, token = files.load(self.root, "config/page.json"), self.keys().get("META_ACCESS_TOKEN", "")
        mine = page["handle"].strip().lstrip("@").lower()
        q = urllib.parse.urlencode({"fields": "instagram_business_account{id,username}", "limit": 100})
        got = json.loads(fetch(f"https://graph.facebook.com/{self.config()['graph_version']}/me/accounts?{q}", token))
        for p in got.get("data", []):
            a = p.get("instagram_business_account") or {}
            if a.get("username", "").lower() == mine:
                return files.save(self.root, "config/page.json", {**page, "instagram_user_id": a["id"]})
        raise Refused(f"The key was saved, but it cannot see @{mine}. Check the handle, and that the account is linked to your Facebook Page.")

    def test(self, name):
        """One small real request, so the creator sees at once whether a key works."""
        c, keys = self.config(), self.keys()
        try:
            if name == "META_ACCESS_TOKEN":
                self.connect()
                c = self.config()
                accounts = files.load(self.root, "config/competitors.json")["accounts"]
                who = accounts[0]["username"] if accounts else files.load(self.root, "config/page.json")["handle"].lstrip("@")
                got = instagram({"username": who}, keys.get(name, ""), c["instagram_user_id"], c["graph_version"])
                views = sum(1 for g in got if g["views"])
                return f"Instagram works. Read {len(got)} reels from @{who}, {views} with view counts."
            if name == "X_BEARER_TOKEN":
                got = self.x_search(c["x"]["queries"][0], keys.get(name, ""), 10)
                return f"X works. Read {len(got)} posts for about ${len(got) * c['x']['usd_per_post']:.2f}."
        except SourceError as e:
            raise Refused(f"The key was saved, but the test failed: {e}")
        except (KeyError, ValueError):
            raise Refused("The key was saved, but the answer was not what the docs describe.")
        raise Refused("Unknown key.")
