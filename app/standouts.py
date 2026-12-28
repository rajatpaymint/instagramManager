"""Once a day: scan competitors, remember every post, and let one agent keep those that suit the creator."""
import json, threading, time
from datetime import date, datetime, timedelta
from app import files
from app.agents import AgentFailed
from app.store import Refused, now

BATCH = 35
START_HOUR = 7
TRIES_A_DAY = 3
NUMBERS = ("source", "who", "title", "caption", "url", "date", "format", "views", "likes", "comments", "multiple",
           "compared_with")


class Standouts:
    def __init__(self, pipeline):
        self.p = pipeline
        self.path = pipeline.root / "logs/standouts.json"
        self.lock = threading.RLock()
        self.step = ""  # what is happening now, empty when idle

    def read(self):
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {"done_at": None, "tries": [], "error": "", "report": [], "items": {}}

    def write(self, change):
        with self.lock:
            data = self.read()
            change(data)
            self.path.parent.mkdir(exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def view(self):
        data = self.read()
        items = sorted(data["items"].values(), key=lambda i: (i["first_seen"], i["multiple"] or 0), reverse=True)
        return {**{k: data[k] for k in ("done_at", "error", "report")}, "step": self.step,
                "today": date.today().isoformat(), "items": items}

    def sort(self, url, **mark):
        """The creator's own marks: shortlisted, or deleted. Deleted is hidden, not erased, so later scans do not suggest it again."""
        def change(data):
            i = data["items"].get(url)
            if not i or not i["review"] or not i["review"]["keep"]:
                raise Refused("That idea is not on your list.")
            i.update(mark)
        self.write(change)

    # ---- when to run
    def due(self, at=None):
        at = at or datetime.now().astimezone()
        data, today = self.read(), at.date().isoformat()
        tries = [t for t in data["tries"] if t.startswith(today)]
        return (at.hour >= START_HOUR and (data["done_at"] or "")[:10] != today and len(tries) < TRIES_A_DAY
                and (not tries or at - datetime.fromisoformat(tries[-1]) >= timedelta(hours=1)))

    def daily(self):
        """Started by the real app only. Catches up when the Mac wakes or the app opens."""
        def loop():
            while True:
                try:
                    self.turn()
                except Exception as e:  # one bad day must not end the daily scan
                    print(f"Daily standouts: {type(e).__name__}: {e}")
                time.sleep(300)
        threading.Thread(target=loop, daemon=True).start()

    def turn(self):
        """The daily scan costs money, so it waits until the page is the user's own."""
        if self.due() and not files.is_sample(self.p.root):
            self.start()

    def start(self):
        with self.lock:
            if self.step:
                return
            self.step = "Scanning competitors"
        threading.Thread(target=self.run, daemon=True).start()

    # ---- the work
    def run(self):
        error = ""
        try:
            self.step = "Scanning competitors"
            self.write(lambda d: d.update(tries=(d["tries"] + [now()])[-10:]))
            found = self.p.sources.competitors(max_hours=0)
            self.write(lambda d: self.remember(d, found))
            if not found["items"]:
                raise Refused("No competitor could be read. Check your internet and the Sources tab.")
            todo = [i for i in self.read()["items"].values() if not i["review"]]
            todo.sort(key=lambda i: i["multiple"] or 0, reverse=True)  # strongest first, in case the cap is reached
            batches = [todo[n:n + BATCH] for n in range(0, len(todo), BATCH)]
            if batches:
                self.step = f"Reviewing {len(todo)} new posts"
                for batch in batches:  # one after another, so each sees what was already kept
                    try:
                        self.review(batch)
                    except (AgentFailed, Refused) as e:
                        error = str(e)
        except (AgentFailed, Refused) as e:
            error = str(e)
        except Exception as e:
            error = f"Something broke in the app ({type(e).__name__}: {e})."
        finally:
            try:
                self.write(lambda d: d.update({"error": error}, **({} if error else {"done_at": now()})))
            finally:
                self.step = ""

    def remember(self, data, found):
        """Old posts stay. Their numbers follow the latest scan for as long as it still sees them."""
        data["report"] = found["report"]
        for i in found["items"]:
            old = data["items"].get(i["url"])
            if not i["url"]:
                continue
            new = {k: i.get(k) for k in NUMBERS}
            if old and new["multiple"] is None:
                new.update(multiple=old["multiple"], compared_with=old["compared_with"])
            data["items"][i["url"]] = {**(old or {"first_seen": date.today().isoformat(), "review": None}), **new}

    def review(self, posts):
        from app.pipeline import clean
        load = self.p.load
        inputs = {"today": date.today().isoformat(), "page": self.p.page(),
                  "my_reels": load("config/my_reels.json"), "facts": self.p.facts(),
                  "compliance": load("knowledge/compliance.md"), "hook_patterns": load("knowledge/hooks.md"),
                  "posted": load("knowledge/posted.json"),
                  "already_kept": [{"hook": i["review"]["hook"], "angle": i["review"]["angle"]}
                                   for i in self.view()["items"] if i["review"] and i["review"]["keep"]][:60],
                  "posts": [{k: i.get(k) for k in NUMBERS if i.get(k) is not None} for i in posts]}
        got = clean(self.call("standouts", inputs))
        asked = {i["url"] for i in posts}

        def save(data):
            for r in got["reviews"]:
                if r["url"] in asked and (not r["keep"] or r["format"] and r["steps"]):
                    data["items"][r["url"]]["review"] = {k: v for k, v in r.items() if k != "url"}
        self.write(save)
        missing = sum(not self.read()["items"][u]["review"] for u in asked)
        if missing:
            raise AgentFailed(f"{missing} posts were not reviewed. They will be tried again.")

    def call(self, agent, inputs):
        cap = self.p.load("config/budget.json")["monthly_usd"]
        if self.p.spent_this_month() >= cap:
            raise Refused(f"This month's ${cap} spending cap is reached.")
        at, t0, cost, result = now(), time.monotonic(), 0, "ok"
        try:
            data, cost = self.p.runner(agent, inputs, self.p.root / "prompts", lambda process: None)
            return data
        except AgentFailed as e:
            cost, result = e.cost, str(e)
            raise
        except Exception as e:
            result = type(e).__name__
            raise
        finally:
            with self.lock, (self.p.root / "logs/standout_runs.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"agent": agent, "at": at, "seconds": round(time.monotonic() - t0, 1),
                                    "cost_usd": cost, "result": result}) + "\n")
