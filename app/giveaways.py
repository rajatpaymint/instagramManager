"""Comment a keyword, get a DM with a button, tap it, get the link. Nothing is sent until the creator approves the exact words."""
import hashlib, json, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta
from app import files
from app.cloud import Cloud, NoAnswer
from app.sources import SourceError, fetch
from app.store import Refused, now

EVERY = 45            # seconds between checks
PER_CHECK = 8         # new DMs per check, which stays under Meta's 750 an hour
REPLY_DAYS = 7        # Meta allows one DM per comment, within 7 days
OPEN_HOURS = 24       # and more messages only within 24 hours of the person's reply
MAX_WORDS = 5         # longer comments are conversation, not a request
MAX_VERSIONS = 5      # of one keyword, such as "investor1, investor 1"
NEED = {"instagram_basic", "instagram_manage_comments", "instagram_manage_messages", "pages_messaging",
        "pages_manage_metadata", "pages_read_engagement", "pages_show_list"}
WORDS = ("keyword", "post", "replies", "dm1", "follow_button", "button", "dm2", "link", "link_title")
FOLLOW = {"dm1": "Hey! It's ready for you \U0001F381\nIf you'd like more like this, hit follow.",
          "follow_button": "Follow me", "button": "I'm following \u2705"}
LIMITS = {"dm1": 640, "follow_button": 20, "button": 20, "dm2": 640, "link_title": 20}


class Unsure(Exception):
    """No answer came back, so the message may or may not have gone out."""


def post(url, token, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            raise Unsure(f"error {e.code}")
        try:
            err = json.loads(e.read())["error"]
            text = f"{err.get('message')} (code {err.get('code')})"
        except (ValueError, KeyError, TypeError):
            text = "no details"
        raise SourceError(f"error {e.code}. {text}".replace(token, "[hidden]"))
    except (OSError, ValueError) as e:
        raise Unsure(type(e).__name__)


def versions(keyword):
    """A giveaway can listen for several versions, saved as "investor1, investor 1"."""
    return [v for v in (" ".join(k.split()) for k in keyword.split(",")) if v]


def wants(text, keyword):
    words = re.findall(r"\w+", text.casefold())
    return len(words) <= MAX_WORDS and any(f" {v.casefold()} " in f" {' '.join(words)} " for v in versions(keyword))


def plain(text):
    """Lets someone type the button's words instead of tapping it."""
    return " ".join(re.findall(r"\w+", re.sub("['\u2019]", "", text.casefold()))) or text.strip()


def when(text):
    return datetime.fromisoformat(text)


class Giveaways:
    def __init__(self, sources, get=fetch, send=post, cloud=None):
        self.s, self.get, self.send = sources, get, send
        self.cloud = cloud or Cloud(sources.keys)
        self.cloud_lock = threading.RLock()  # one conversation with Cloudflare at a time
        self.pulled, self.cloud_problem, self.cloud_checked, self.cloud_retry = 0, "", None, 0
        self.path = sources.root / "logs/giveaways.json"
        self.lock, self.working = threading.RLock(), threading.Lock()
        self.problem, self.checked = "", None

    # ---- saved on this Mac only
    def read(self):
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        for g in data.values():  # saved before there was a follow button
            g.setdefault("follow_button", FOLLOW["follow_button"])
            g.setdefault("skip", False)  # known followers get the giveaway in the first message
            g.setdefault("place", "mac")  # who sends it: this Mac, or Cloudflare
        return data

    def profile(self):
        """Where the follow button goes."""
        page = files.load(self.s.root, "config/page.json")
        return f"https://www.instagram.com/{page['handle'].lstrip('@')}/"

    def write(self, change):
        with self.lock:
            data = self.read()
            out = change(data)
            self.path.parent.mkdir(exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
            return out

    def sha(self, g):
        return hashlib.sha256(json.dumps([g[k] for k in WORDS] + ["skip"] * g["skip"], ensure_ascii=False).encode()).hexdigest()

    def find(self, data, id):
        if id not in data:
            raise Refused("That giveaway no longer exists.")
        return data[id]

    def view(self):
        self.pull()
        out = []
        for id, g in self.read().items():
            people = sorted(g["people"].values(), key=lambda p: p["at"], reverse=True)
            count = lambda *states: sum(p["state"] in states for p in people)
            out.append({**{k: g[k] for k in WORDS}, "skip": g["skip"], "id": id, "status": g["status"], "why": g["why"], "since": g["since"], "sha": self.sha(g),
                        "place": g["place"], "moving": bool(g.get("move")),
                        "asked": len(people), "sent": count("sent", "delivered", "skipped", "late", "dm2_failed", "dm2_unsure"),
                        "tapped": count("delivered", "late", "dm2_failed", "dm2_unsure"), "delivered": count("delivered", "skipped"),
                        "people": [{k: p.get(k) for k in ("name", "at", "state", "why")} for p in people[:50]]})
        return {"giveaways": out[::-1], "follow": self.follow(), "problem": self.problem, "checked": self.checked,
                "cloud": {"ready": self.cloud.ready(), "problem": self.cloud_problem, "checked": self.cloud_checked}}

    # ---- the creator's changes
    def follow(self, new=None):
        """The follow message new giveaways start with. Changing it never touches saved giveaways."""
        path = self.path.with_name("giveaway_follow.json")
        if new:
            new = {k: new[k].strip() for k in FOLLOW}
            if not all(new.values()) or any(self.long(k, v) for k, v in new.items()):
                raise Refused(f"Write a message of up to {LIMITS['dm1']} characters and two buttons of up to {LIMITS['button']}.")
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
        return {**FOLLOW, **json.loads(path.read_text(encoding="utf-8"))} if path.exists() else FOLLOW

    def long(self, k, text):
        return len(text.encode("utf-16-le")) // 2 > LIMITS[k]

    def save(self, b):
        g = {k: b[k].strip() if isinstance(b[k], str) else [r.strip() for r in b[k] if r.strip()] for k in WORDS}
        g["skip"] = b.get("skip") is True
        listen = {}
        for v in versions(g["keyword"]):
            listen.setdefault(v.casefold(), v)
        listen = list(listen.values())
        if not 1 <= len(listen) <= MAX_VERSIONS or not all(re.fullmatch(r"\w+( \w+)*", v) and 2 <= len(v) <= 20 and len(v.split()) <= MAX_WORDS for v in listen):
            raise Refused(f"Use letters and numbers for the keyword, 2 to 20 characters. For more versions, put a comma between them, up to {MAX_VERSIONS}.")
        g["keyword"] = ", ".join(listen)
        for k, most in LIMITS.items():
            if self.long(k, g[k]):
                raise Refused(f"The {dict(dm1='first message', follow_button='follow button', button='button', dm2='second message', link_title='link button')[k]} is too long. The most is {most} characters.")
        if plain(g["button"]) == plain(g["follow_button"]):
            raise Refused("The two buttons need different words.")
        if g["link"] and not re.fullmatch(r"https://[^\s/]+\.[^\s]+", g["link"]):
            raise Refused("The link must start with https://")

        def change(data):
            id = b.get("id") or secrets.token_hex(4)
            old = self.find(data, id) if b.get("id") else {"people": {}, "since": None, "place": "cloud" if self.cloud.ready() else "mac"}
            if old.get("status") == "live":
                raise Refused("Pause it before you change it.")
            if old.get("move"):
                raise Refused("Finish moving it first.")
            # Adding a version keeps the start date, so people who already commented it are reached too.
            had, has = ({v.casefold() for v in versions(x.get("keyword", ""))} for x in (old, g))
            moved = not had <= has or old.get("post") != g["post"]
            data[id] = {**old, **g, "status": "draft", "why": "", "since": None if moved else old["since"]}
            return id
        return self.write(change)

    def ready(self, g, data, id):
        names = {"post": "Choose the reel.", "replies": "Write at least one public reply.", "dm1": "Write the first message.", "follow_button": "Write the follow button.",
                 "button": "Write the button.", "dm2": "Write the second message."}
        for k, say in names.items():
            if not g[k]:
                raise Refused(say)
        if bool(g["link"]) != bool(g["link_title"]):
            raise Refused("Add both the link and its button text, or leave both empty.")
        for other, o in data.items():
            if other != id and o["status"] == "live" and o["post"] == g["post"] and any(
                    wants(v, b["keyword"]) for a, b in ((g, o), (o, g)) for v in versions(a["keyword"])):
                raise Refused("Another live giveaway on this reel would answer the same comments.")

    def go_live(self, id, seen):
        """The passphrase is checked by the server first."""
        files.ready(self.s.root)
        data = self.read()
        self.ready(self.find(data, id), data, id)
        try:
            missing = NEED - {p["permission"] for p in self.ask("me/permissions")["data"] if p["status"] == "granted"}
            if missing:
                raise Refused("Your Instagram key is missing: " + ", ".join(sorted(missing)) + ".")
            self.page()
        except SourceError as e:
            raise Refused(f"Instagram could not be reached: {e}")

        def change(data):
            g = self.find(data, id)
            if self.sha(g) != seen:
                raise Refused("The words changed since you opened this. Read them again first.")
            self.ready(g, data, id)
            g.update(status="live", why="", approved=seen, since=g["since"] or now())
            return dict(g)
        with self.cloud_lock:
            old = self.find(self.read(), id)
            if old.get("move"):
                raise Refused("Finish moving it first.")
            if old["place"] == "cloud":
                self.understood(old)
            g = self.write(change)
            if g["place"] == "cloud":
                try:
                    self.cloud.call("live", g=self.parcel(id, g))
                except NoAnswer as e:  # treated as live until Cloudflare says otherwise
                    raise Refused(f"Cloudflare gave no clear answer ({e}). Check this page again in a minute.")
                except Refused as e:
                    self.write(lambda data: self.find(data, id).update(status="paused", why=str(e)))
                    raise

    def pause(self, id, why=""):
        with self.cloud_lock:
            if self.find(self.read(), id)["place"] == "cloud":
                self.tell("pause", "It may still be sending", id=id)
            self.write(lambda data: self.find(data, id).update(status="paused", why=why))

    def remove(self, id):
        def change(data):
            if self.find(data, id)["status"] == "live":
                raise Refused("Pause it before you delete it.")
            return data.pop(id)
        with self.cloud_lock:
            g = self.find(self.read(), id)
            if g["place"] == "cloud" and g["status"] != "live":
                self.tell("remove", "Nothing was deleted", id=id)
            self.write(change)

    # ---- Cloudflare. A giveaway is sent from one place only, and changes place only here.
    def parcel(self, id, g):
        return {"id": id, "sha": self.sha(g), "words": {k: g[k] for k in (*WORDS, "skip")}, "status": g["status"], "since": g["since"]}

    def tell(self, action, otherwise, **body):
        try:
            return self.cloud.call(action, **body)
        except NoAnswer as e:
            raise Refused(f"Cloudflare gave no clear answer ({e}). {otherwise}. Try again.")

    def understood(self, g):
        """An older sender would silently match nothing, or never check who follows."""
        if re.fullmatch(r"\w+", g["keyword"]) and not g["skip"]:
            return
        try:
            can = self.tell("versions", "Nothing changed")
        except Refused as e:
            if isinstance(e.__context__, NoAnswer):
                raise
            can = None
        if can is None or g["skip"] and not can.get("skip"):
            raise Refused("Cloudflare needs an update before it can run this giveaway. Open cloud-setup.command, then try again.")

    def to_cloud(self, id):
        """The passphrase is checked by the server first. This Mac stops before Cloudflare is told anything."""
        files.ready(self.s.root)
        if not self.cloud.ready():
            raise Refused("Set up Cloudflare first.")

        def claim(data):
            g = self.find(data, id)
            if g["place"] == "cloud" and not g.get("move"):
                raise Refused("It is already on Cloudflare.")
            g.update(place="cloud", move=g.get("move") or secrets.token_hex(8))
        with self.cloud_lock:
            self.understood(self.find(self.read(), id))
            self.write(claim)
            with self.working:  # a message this Mac had already begun is finished and recorded first
                g = self.read()[id]
            people = [{"comment": cid, **p} for cid, p in g["people"].items()]
            self.tell("move", "Nobody is being messaged until the move is finished", move=g["move"], g=self.parcel(id, g), people=people)
            self.write(lambda data: data[id].pop("move"))

    def to_mac(self, id, force=False):
        with self.cloud_lock:
            if self.find(self.read(), id)["place"] == "mac":
                raise Refused("It is already on this Mac.")
            people = []
            if not force:
                self.pull()
                for wait in (1, 2, 3, 4, 5, 0):
                    got = self.tell("stop", "It has not moved", id=id)
                    if not got["busy"]:
                        break
                    time.sleep(wait)
                else:
                    raise Refused("Cloudflare is finishing a message. Try again in a minute.")
                people = got["people"]

            def change(data):
                self.merge(data, people)
                data[id]["place"] = "mac"
                data[id].pop("move", None)
            self.write(change)
            if not force:
                try:
                    self.cloud.call("remove", id=id)
                except (NoAnswer, Refused):
                    pass  # it is stopped there, and the next move replaces it

    def merge(self, data, people):
        for p in people:
            g = data.get(p["giveaway"])
            if g and g["place"] == "cloud":
                g["people"][p["comment"]] = {k: v for k, v in p.items() if k not in ("giveaway", "comment")}

    def pull(self):
        """Cloudflare's progress, saved here too so nothing is lost if it can no longer be reached."""
        with self.cloud_lock:
            mine = [id for id, g in self.read().items() if g["place"] == "cloud" and not g.get("move")]
            if not mine or time.monotonic() < self.cloud_retry:
                return
            try:
                got = self.cloud.call("state", since=self.pulled)
            except (NoAnswer, Refused) as e:
                self.cloud_problem, self.cloud_retry = f"Cloudflare could not be read: {e}", time.monotonic() + 20
                return

            def change(data):
                self.merge(data, got["people"])
                for id in mine:
                    g, theirs = data[id], got["giveaways"].get(id)
                    if g["status"] != "live":
                        continue
                    if not theirs or theirs["sha"] != self.sha(g):
                        g.update(status="paused", why="It did not reach Cloudflare. Approve it again.")
                    elif theirs["status"] != "stopped":
                        g.update(status=theirs["status"], why=theirs["why"])
                return any(data[id]["status"] == "live" for id in mine)
            live = self.write(change)
            self.pulled, self.cloud_problem, self.cloud_checked = got["now"], got["problem"], got["checked"]
            last = got["checked"] and datetime.now().astimezone() - when(got["checked"])
            if live and not self.cloud_problem and last and last > timedelta(minutes=10):
                self.cloud_problem = "Cloudflare has stopped checking for comments."

    # ---- Meta
    def url(self, path, **q):
        return f"https://graph.facebook.com/{self.s.config()['graph_version']}/{path}" + ("?" + urllib.parse.urlencode(q) if q else "")

    def ask(self, path, token=None, **q):
        token = token or self.s.keys().get("META_ACCESS_TOKEN")
        if not token:
            raise SourceError("add your Instagram key in Sources")
        return json.loads(self.get(self.url(path, **q), token))

    def page(self):
        """The Page's own token stays in memory only."""
        for p in self.ask("me/accounts", fields="id,access_token,instagram_business_account", limit=100).get("data", []):
            if p.get("instagram_business_account", {}).get("id") == self.s.config()["instagram_user_id"]:
                return p["id"], p["access_token"]
        raise SourceError("the key cannot see the Page linked to your Instagram")

    def comments(self, g, token):
        """Newest first, back to when it went live."""
        out, after = [], {}
        for _ in range(20):
            got = self.ask(g["post"] + "/comments", token, fields="id,text,timestamp,username,from", limit=50, **after)
            rows = got.get("data", [])
            out += [c for c in rows if when(c["timestamp"]) >= when(g["since"])]
            cursor = got.get("paging", {}).get("cursors", {}).get("after")
            if not rows or not cursor or when(rows[-1]["timestamp"]) < when(g["since"]):
                break
            after = {"after": cursor}
        return out[::-1]

    # ---- the work
    def live(self, id):
        """Read again before every message, so Pause takes effect at once."""
        g = self.read().get(id)
        return g if g and g["place"] == "mac" and g["status"] == "live" and g.get("approved") == self.sha(g) else None

    def mark(self, id, comment, **change):
        self.write(lambda data: data[id]["people"].setdefault(comment, {}).update(change) if id in data else None)

    def check(self):
        if not self.working.acquire(blocking=False):
            return
        try:
            ids = [id for id in self.read() if self.live(id)]
            if not ids:
                return
            page, token = self.page()
            me = self.s.config()["instagram_user_id"]
            for id in ids:
                self.first(id, page, token, me)
            self.second(ids, page, token)
            self.problem, self.checked = "", now()
        except (SourceError, KeyError, ValueError, TypeError) as e:
            self.problem = str(e) if isinstance(e, SourceError) else f"Meta's answer was not what its docs describe ({type(e).__name__})."
        finally:
            self.working.release()

    def follows(self, person, token):
        """Meta only answers for people who have messaged the creator before. Anything but a clear yes counts as no."""
        try:
            return self.ask(person, token, fields="is_user_follow_business")["is_user_follow_business"] is True
        except Exception:
            return False

    def first(self, id, page, token, me):
        g = self.live(id)
        if not g:
            return
        known, sent = {p["who"] for p in g["people"].values()}, 0
        oldest = datetime.now().astimezone() - timedelta(days=REPLY_DAYS)
        for c in self.comments(g, token):
            who = c.get("from", {}).get("id") or c.get("username")
            if not who or who == me or c["id"] in g["people"] or who in known or not wants(c.get("text", ""), g["keyword"]) or when(c["timestamp"]) <= oldest:
                continue
            if sent >= PER_CHECK:
                return
            skip = g["skip"] and "id" in c.get("from", {}) and self.follows(who, token)
            if not self.live(id):
                return
            known.add(who)
            sent += 1
            # Saved before sending, so a crash can never lead to a second message.
            self.mark(id, c["id"], who=who, name=c.get("username", ""), at=c["timestamp"], state="sending", why="")
            try:
                got = self.send(self.url(page + "/messages"), token, {"recipient": {"comment_id": c["id"]}, "message": self.gift(g) if skip else {
                    "attachment": {"type": "template", "payload": {"template_type": "button", "text": g["dm1"], "buttons": [
                        {"type": "web_url", "title": g["follow_button"], "url": self.profile()},
                        {"type": "postback", "title": g["button"], "payload": "SEND"}]}}}})
            except Unsure as e:
                self.mark(id, c["id"], state="unsure", why=f"No clear answer from Meta ({e}). It was not sent again.")
                continue
            except SourceError as e:
                self.mark(id, c["id"], state="failed", why=str(e))
                self.stop_if_broken(id)
                continue
            self.mark(id, c["id"], state="skipped" if skip else "sent", person=got.get("recipient_id") or who, dm_at=now())
            try:
                self.send(self.url(c["id"] + "/replies"), token, {"message": g["replies"][(len(g["people"]) + sent) % len(g["replies"])]})
            except (SourceError, Unsure) as e:
                self.mark(id, c["id"], why=f"The DM went out, but the public reply did not: {e}")

    def stop_if_broken(self, id):
        last = sorted(self.read()[id]["people"].values(), key=lambda p: p["at"])[-3:]
        if len(last) == 3 and all(p["state"] == "failed" for p in last):
            # Not pause(): that waits for cloud_lock, whose holder may be waiting for this check to end.
            self.write(lambda data: data[id].update(status="paused", why="Paused because Meta refused 3 messages in a row: " + last[-1]["why"]))

    def second(self, ids, page, token):
        """Send the link to people who tapped the button. Other messages are left for the creator."""
        data = self.read()
        waiting = [(p["person"], p["dm_at"], id, cid) for id in ids if id in data for cid, p in data[id]["people"].items() if p["state"] == "sent"]
        if not waiting:
            return
        since, said, after = min(when(w[1]) for w in waiting), {}, {}
        for _ in range(20):
            got = self.ask(page + "/conversations", token, platform="instagram", limit=25, fields="updated_time,messages.limit(10){created_time,from,message}", **after)
            chats = got.get("data", [])
            for chat in chats:
                for m in chat.get("messages", {}).get("data", []):
                    said.setdefault(m["from"]["id"], []).append((when(m["created_time"]), m.get("message", "").strip()))
            cursor = got.get("paging", {}).get("cursors", {}).get("after")
            if not chats or not cursor or when(chats[-1]["updated_time"]) < since:
                break
            after = {"after": cursor}
        for person, dm_at, id, cid in waiting:
            g = self.live(id)
            if not g:
                continue
            taps = [at for at, text in said.get(person, []) if plain(text) == plain(g["button"]) and at >= when(dm_at) - timedelta(seconds=30)]
            if not taps:
                continue
            if datetime.now().astimezone() - max(taps) > timedelta(hours=OPEN_HOURS):
                self.mark(id, cid, state="late", why="They tapped while the app was closed, and Meta's 24 hours have passed.")
                continue
            self.mark(id, cid, state="dm2_unsure", why="The second message was being sent when the app stopped.")
            try:
                self.send(self.url(page + "/messages"), token, {"recipient": {"id": person}, "message": self.gift(g)})
                self.mark(id, cid, state="delivered", why="")
            except Unsure as e:
                self.mark(id, cid, why=f"No clear answer from Meta ({e}). It was not sent again.")
            except SourceError as e:
                self.mark(id, cid, state="dm2_failed", why=str(e))

    def gift(self, g):
        """The link and its button are optional. Without them the second message is plain text."""
        if not g["link"]:
            return {"text": g["dm2"]}
        return {"attachment": {"type": "template", "payload": {"template_type": "button", "text": g["dm2"],
                                                               "buttons": [{"type": "web_url", "title": g["link_title"], "url": g["link"]}]}}}

    def watch(self):
        """Started by the real app only."""
        def loop():
            while True:
                try:
                    self.check()
                except Exception as e:
                    self.problem = f"Something broke in the app ({type(e).__name__}: {e})."
                time.sleep(EVERY)
        threading.Thread(target=loop, daemon=True).start()
