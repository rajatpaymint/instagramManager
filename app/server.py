"""Local web server. Listens on this Mac only."""
import json, re, secrets, sys, threading, time, traceback, uuid, webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from app import files, gates
from app.auth import Auth
from app.giveaways import Giveaways
from app.instagram import Page
from app.pipeline import Pipeline, with_multiples
from app.sources import find_channel
from app.standouts import Standouts
from app.store import Refused, Store

ROOT = Path(__file__).resolve().parent.parent
PORT = 4310
MAX_BODY = 1_000_000
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
HANDLE = re.compile(r"[A-Za-z0-9._]{1,30}")


class App:
    def __init__(self, root, auth_path, pipeline=None):
        self.root = Path(root)
        self.store = Store(root)
        self.auth = Auth(auth_path)
        self.pipeline = pipeline or Pipeline(self.store, root)
        self.ideas = Standouts(self.pipeline)
        self.page = Page(self.pipeline.sources)
        self.gifts = Giveaways(self.pipeline.sources)
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.wrong, self.wait_until = 0, 0

    # ---- shared lists
    def load(self, name):
        return files.load(self.root, name)

    def save(self, name, data):
        files.save(self.root, name, data)

    # ---- reading
    def title(self, status):
        reel = status["id"]
        if self.store.path(reel, "topic.json").exists() and status["stage"] not in ("researching", "scoring"):
            t = self.store.read(reel, "topic.json")
            return t["hook"] or t["topic"]
        if self.store.path(reel, "script.json").exists():
            said = next((r["say"].strip() for r in self.store.read(reel, "script.json")["rows"] if r["say"].strip()), "")
            if said:
                return said
        first = next((l.strip() for l in self.pipeline.raw(reel).splitlines() if l.strip()), "")
        return first[:110] + ("..." if len(first) > 110 else "") if first else "New topic"

    def summary(self, status):
        return {**{k: status[k] for k in ("id", "stage", "source", "mode", "blocked", "created_at", "updated_at")},
                "title": self.title(status), "running": self.pipeline.running().get(status["id"])}

    def state(self):
        today = date.today().isoformat()
        plan = sorted((p for p in self.pipeline.plan() if (p["date"] or "") >= today),
                      key=lambda p: p["date"])[:7]
        reels = []
        for path in self.store.reels.glob("*/status.json"):
            reels.append(self.summary(json.loads(path.read_text(encoding="utf-8"))))
        reels.sort(key=lambda r: r["created_at"], reverse=True)
        return {"reels": reels, "sample": files.is_sample(self.root), "ideas_running": bool(self.ideas.step), "passphrase_set": self.auth.is_set(),
                "spent": self.pipeline.spent_this_month(), "cap": self.load("config/budget.json")["monthly_usd"],
                "facts_to_confirm": sum(not f["confirmed"] for f in self.load("knowledge/facts.json")),
                "posted": self.load("knowledge/posted.json"), "plan": plan}

    def reel(self, reel_id):
        status = self.store.read(reel_id)
        out = {**self.summary(status), "errors": status["errors"], "approvals": sorted(status["approvals"]),
               "target_seconds": status["target_seconds"], "raw": self.pipeline.raw(reel_id), "sha": {}}
        for name in ("topics", "topic", "script", "factcheck", "competitors"):
            if self.store.path(reel_id, name + ".json").exists():
                out[name] = self.store.read(reel_id, name + ".json")
                out["sha"][name] = self.store.sha(reel_id, name + ".json")
        if self.store.path(reel_id, "signals.json").exists():
            out["coverage"] = self.store.read(reel_id, "signals.json")["report"]
            out["unreachable"] = self.pipeline.optional(reel_id, "research.json", {}).get("unreachable", [])
        out["injection"] = [text for name in ("research", "competitors", "topics", "script", "factcheck")
                            for text in self.pipeline.optional(reel_id, name + ".json", {}).get(
                                "injection_attempts", [])]
        ready = "script" in out and "factcheck" in out
        out["problems"] = gates.problems(self.store, reel_id) if ready else []
        out["script_approved"] = "script" in out and gates.is_approved(self.store, reel_id, "script")
        return out

    # ---- changing
    def confirm(self, passphrase):
        with self.lock:
            if time.monotonic() < self.wait_until:
                raise Refused("Too many wrong tries. Wait 30 seconds.")
            try:
                self.auth.key(passphrase)
                self.wrong = 0
            except Refused:
                self.wrong += 1
                if self.wrong >= 5:
                    self.wrong, self.wait_until = 0, time.monotonic() + 30
                raise

    def approve(self, reel_id, b):
        self.confirm(b["passphrase"])
        gates.approve(self.store, self.auth, reel_id, b["gate"], b["passphrase"], b["seen_sha"])
        self.pipeline.start(reel_id)

    def create(self, b):
        raw = b.get("raw", "")
        words = " ".join(raw.split()[:6])
        reel_id = self.store.create(words or "new topic", b["source"], b.get("mode", "idea"), raw)
        self.pipeline.start(reel_id)
        return {"id": reel_id}

    def on_reel(self, reel_id, action, b):
        p = self.pipeline
        if action == "choose":
            return {"sha": p.choose(reel_id, b["topic_id"])}
        todo = {"approve": lambda: self.approve(reel_id, b),
                "script": lambda: p.edit_script(reel_id, b["rows"], b["caption"]),
                "send-back": lambda: p.send_back(reel_id, b["notes"]),
                "new-topics": lambda: p.new_topics(reel_id), "stop": lambda: p.stop(reel_id),
                "retry": lambda: p.retry(reel_id), "reject": lambda: p.reject(reel_id)}
        if action not in todo:
            raise LookupError
        todo[action]()
        return {}

    def facts(self, b):
        with self.lock:
            facts = self.load("knowledge/facts.json")
            if b["do"] == "add":
                if not b["text"].strip():
                    raise Refused("Write the fact first.")
                facts.append({"text": b["text"].strip(), "limits": b.get("limits", "").strip(), "confirmed": True})
            else:
                i = next((i for i, f in enumerate(facts) if f["text"] == b["old"]), None)
                if i is None:
                    raise Refused("That fact changed. Reload the page.")
                if b["do"] == "confirm":
                    if not b["text"].strip():
                        raise Refused("Write the fact first.")
                    if b["text"].strip() in {f["text"] for f in files.read(self.root / "knowledge/facts.json", "knowledge/facts.json")}:
                        raise Refused("That is a sample fact. Change it to something true about you, or remove it.")
                    facts[i] = {"text": b["text"].strip(), "limits": b.get("limits", "").strip(), "confirmed": True}
                elif b["do"] == "remove":
                    facts.pop(i)
                else:
                    raise LookupError
            self.save("knowledge/facts.json", facts)
        return facts

    def competitors(self, b):
        if b["do"] == "refresh":
            self.pipeline.sources.competitors(max_hours=0)
            return self.competitor_view()
        name = b["username"].strip().lstrip("@").lower()
        if not HANDLE.fullmatch(name):
            raise Refused("That is not an Instagram username.")
        channel = find_channel(b["youtube"]) if b.get("youtube", "").strip() else None
        with self.lock:
            data = self.load("config/competitors.json")
            rest = [a for a in data["accounts"] if a["username"] != name]
            if b["do"] == "add":
                if len(rest) != len(data["accounts"]):
                    raise Refused("That account is already in the list.")
                rest.append({"username": name, "group": "other", **({"youtube": channel} if channel else {})})
            data["accounts"] = rest
            self.save("config/competitors.json", data)
        return self.competitor_view()

    def competitor_reels(self, b):
        with self.lock:
            reels = self.load("knowledge/competitor_reels.json")
            if b["do"] == "remove":
                reels = [r for r in reels if r["id"] != b["id"]]
            else:
                url = b["url"].strip()
                parts = urlsplit(url)
                if parts.scheme != "https" or parts.hostname not in ("www.instagram.com", "instagram.com"):
                    raise Refused("Paste a link that starts with https://www.instagram.com/")
                views = str(b["views"]).replace(",", "").strip()
                if not views.isdecimal() or not int(views):
                    raise Refused("Type the views as a number, such as 250000.")
                if not b["about"].strip():
                    raise Refused("Add the hook or what the reel is about. The agent cannot watch it.")
                known = [a["username"] for a in self.load("config/competitors.json")["accounts"]]
                if b["account"] not in known:
                    raise Refused("Add that account to the list first.")
                clean_url = f"https://www.instagram.com{parts.path}"
                if any(r["url"] == clean_url for r in reels):
                    raise Refused("That reel is already here.")
                reels.append({"id": uuid.uuid4().hex, "account": b["account"], "url": clean_url,
                              "views": int(views), "about": b["about"].strip()})
            self.save("knowledge/competitor_reels.json", reels)
        return self.competitor_view()

    def competitor_view(self):
        return {"accounts": self.load("config/competitors.json")["accounts"],
                "reels": with_multiples(self.load("knowledge/competitor_reels.json")),
                "watch": self.watch()}

    def watch(self):
        found = self.pipeline.sources.cached_competitors()
        return {"at": found["at"], "report": found["report"], "items": [{k: v for k, v in i.items() if k != "caption"} for i in found["items"][:100]]}

    def source_view(self):
        s = self.pipeline.sources
        keys, c = s.keys(), s.config()
        return {"keys": {"META_ACCESS_TOKEN": "META_ACCESS_TOKEN" in keys, "X_BEARER_TOKEN": "X_BEARER_TOKEN" in keys},
                "x_spent": s.x_spent(), "x_cap": c["x"]["monthly_usd"], "news": [f["name"] for f in c["news"]],
                "reddit": c["reddit"], "youtube": sum("youtube" in a for a in self.load("config/competitors.json")["accounts"])}

    def source_change(self, b):
        s = self.pipeline.sources
        if b["do"] == "save":
            s.set_key(b["name"], b["value"])
            note = " Giveaways on Cloudflare still use the old key. Run cloud-setup.command again." if b["name"] == "META_ACCESS_TOKEN" and self.gifts.cloud.ready() else ""
            return {"message": (s.test(b["name"]) if b["value"].strip() else "Key removed.") + note}
        if b["do"] == "test":
            return {"message": s.test(b["name"])}
        raise LookupError

    def get(self, path):
        if path == "/api/state":
            return self.state()
        if path == "/api/facts":
            return self.load("knowledge/facts.json")
        if path == "/api/competitors":
            return self.competitor_view()
        if path == "/api/giveaways":
            posts = (self.page.view()["page"] or {}).get("posts", [])
            return {**self.gifts.view(), "posts": [{k: p[k] for k in ("id", "title", "date", "url")} for p in posts]}
        if path == "/api/instagram":
            return self.page.view()
        if path == "/api/ideas":
            return self.ideas.view()
        if path == "/api/sources":
            return self.source_view()
        if path == "/api/rules":
            return {"text": self.pipeline.load("knowledge/compliance.md")}
        if m := re.fullmatch(r"/api/reels/([^/]+)", path):
            return self.reel(m[1])
        raise LookupError

    def scan_ideas(self, b):
        marks = {"delete": {"deleted": True}, "restore": {"deleted": False},
                 "shortlist": {"shortlisted": True}, "unlist": {"shortlisted": False}}
        if b["do"] == "run":
            self.ideas.start()
        elif b["do"] in marks:
            self.ideas.sort(b["url"], **marks[b["do"]])
        else:
            raise LookupError
        return {}

    def gift(self, b):
        g = self.gifts
        if b["do"] == "live":
            self.confirm(b["passphrase"])
            g.go_live(b["id"], b["seen_sha"])
        elif b["do"] == "to_cloud":
            self.confirm(b["passphrase"])
            g.to_cloud(b["id"])
        elif b["do"] == "to_mac":
            g.to_mac(b["id"], b.get("force") is True)
        elif b["do"] == "save":
            return {"id": g.save(b)}
        elif b["do"] == "follow":
            return g.follow(b)
        elif b["do"] in ("pause", "remove"):
            getattr(g, b["do"])(b["id"])
        else:
            raise LookupError
        return {}

    def read_page(self, b):
        self.page.refresh()
        return self.page.view()

    def post(self, path, b):
        if path == "/api/setup":
            self.auth.setup(b["passphrase"])
            return {}
        simple = {"/api/reels": self.create, "/api/facts": self.facts, "/api/competitors": self.competitors,
                  "/api/competitor-reels": self.competitor_reels, "/api/sources": self.source_change,
                  "/api/ideas": self.scan_ideas, "/api/instagram": self.read_page, "/api/giveaways": self.gift}
        if path in simple:
            return simple[path](b)
        if m := re.fullmatch(r"/api/reels/([^/]+)/([a-z-]+)", path):
            return self.on_reel(m[1], m[2], b)
        raise LookupError


def make_server(app, port=PORT):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body, kind="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Content-Security-Policy": "default-src 'self'; frame-src https://www.instagram.com "
                                                    "https://www.youtube-nocookie.com; frame-ancestors 'none'; base-uri 'none'; "
                                                    "form-action 'none'"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def fail(self, code, message):
            self.close_connection = True
            self.reply(code, {"error": message})

        def allowed(self):
            hosts = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (
                origin is None or origin in {"http://" + h for h in hosts})

        def guarded(self, work):
            try:
                self.reply(200, work())
            except Refused as e:
                self.fail(409, str(e))
            except LookupError:
                self.fail(404, "Not found.")
            except (TypeError, AttributeError, ValueError):
                traceback.print_exc()
                self.fail(400, "That request was not understood.")
            except Exception:
                traceback.print_exc()
                self.fail(500, "Something broke in the app. See the window that started it.")

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.allowed():
                return self.fail(403, "Open the app from this Mac.")
            if path.startswith("/api/"):
                return self.guarded(lambda: app.get(path))
            web = (app.root / "web").resolve()
            file = (web / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
            if not file.is_relative_to(web) or not file.is_file() or file.suffix not in TYPES:
                return self.fail(404, "Not found.")
            body = file.read_bytes()
            if file.name == "index.html":
                body = body.replace(b"{{TOKEN}}", app.token.encode())
            self.reply(200, body, TYPES[file.suffix])

        def do_POST(self):
            token = self.headers.get("X-Token") or ""
            if not self.allowed() or not secrets.compare_digest(token.encode(), app.token.encode()):
                return self.fail(403, "Reload the page and try again.")
            size = self.headers.get("Content-Length", "")
            if not size.isdecimal():
                return self.fail(400, "That request was not understood.")
            if int(size) > MAX_BODY:
                return self.fail(413, "That is too long.")
            data = self.rfile.read(int(size))

            def work():
                body = json.loads(data)
                if not isinstance(body, dict):
                    raise ValueError("not an object")
                return app.post(urlsplit(self.path).path, body)
            self.guarded(work)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    app = App(ROOT, Path.home() / ".reel-engine" / "auth.json")
    try:
        server = make_server(app)
    except OSError:
        sys.exit(f"Port {PORT} is busy. Reel Engine may already be open at http://127.0.0.1:{PORT}")
    app.pipeline.recover()
    app.ideas.daily()
    app.gifts.watch()
    print(f"Reel Engine is running at http://127.0.0.1:{PORT}\nKeep this window open. Press Control+C to quit.")
    if "--open" in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        for reel in list(app.pipeline.running()):
            try:
                app.pipeline.stop(reel)
            except Refused:
                pass


if __name__ == "__main__":
    main()
