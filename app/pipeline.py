"""Order of steps. Works in the background until the creator is needed."""
import json, statistics, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from app import agents, files, gates
from app.agents import AgentFailed
from app.sources import Sources
from app.store import Refused, now

WORK = {"researching", "scoring", "scripting", "fact_checking"}
MAX_REWRITES = 2
FACT_NOTES = {"false", "unsupported"}


def clean(value):
    """Agent text never carries em dashes."""
    if isinstance(value, str):
        return value.replace(" \u2014 ", ", ").replace("\u2014", ", ")
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return value


def needs_fix(flag):
    """The creator's own claims stay, even when nobody can verify them."""
    return flag["kind"] not in FACT_NOTES or not flag["from_creator"]


def is_link(url):
    return url.startswith(("https://", "http://"))


def with_multiples(reels):
    """Views against the account's own median, only with 10 or more reels."""
    views = {}
    for r in reels:
        views.setdefault(r["account"], []).append(r["views"])
    out = []
    for r in reels:
        mine = views[r["account"]]
        middle = statistics.median(mine) if len(mine) >= 10 else 0
        out.append({**r, "multiple": round(r["views"] / middle, 1) if middle else None})
    return sorted(out, key=lambda r: -(r["multiple"] or 0))


PLATFORMS = {"youtube.com": "YouTube", "youtu.be": "YouTube", "instagram.com": "Instagram", "x.com": "X",
             "twitter.com": "X", "reddit.com": "Reddit", "linkedin.com": "LinkedIn",
             "news.ycombinator.com": "Hacker News"}


def platform(url):
    host = (urlsplit(url).hostname or "").removeprefix("www.").removeprefix("m.")
    return PLATFORMS.get(host, host)


def links_in(value):
    """Every link in what the agents were given or found."""
    if isinstance(value, dict):
        return set().union(*map(links_in, value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*map(links_in, value)) if value else set()
    return {value} if isinstance(value, str) and is_link(value) else set()


class Pipeline:
    def __init__(self, store, root, runner=agents.run, sources=None):
        self.sources = sources or Sources(root)
        self.store, self.root, self.runner = store, Path(root), runner
        self.lock = threading.RLock()
        self.active, self.procs, self.stopped = {}, {}, set()

    # ---- files outside the reel folder
    def load(self, name):
        return files.load(self.root, name)

    def page(self):
        """What agents may know about the page. They have no use for the account ID."""
        return {k: v for k, v in self.load("config/page.json").items() if k != "instagram_user_id"}

    def plan(self):
        """The invented ideas are only for looking around. They never mix with a real page's ideas."""
        return [p for p in self.load("knowledge/plan30.json") if files.is_sample(self.root) or not p["hook"].startswith("SAMPLE:")]

    def facts(self):
        return [{"text": f["text"], "limits": f["limits"]}
                for f in self.load("knowledge/facts.json") if f["confirmed"]]

    def optional(self, reel, name, default):
        return self.store.read(reel, name) if self.store.path(reel, name).exists() else default

    def raw(self, reel):
        p = self.store.path(reel, "input.md")
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def creator_words(self, reel):
        return [w for w in [self.raw(reel)] + self.optional(reel, "creator_words.json", []) if w]

    def add_words(self, reel, words):
        self.store.write(reel, "creator_words.json", self.optional(reel, "creator_words.json", []) + words)

    # ---- spending and logs
    def spent_this_month(self):
        month, total = now()[:7], 0
        extra = self.root / "logs/standout_runs.jsonl"
        for path in [*self.store.reels.glob("*/runs.jsonl"), *([extra] if extra.exists() else [])]:
            for line in path.read_text(encoding="utf-8").splitlines():
                run = json.loads(line)
                if run["at"].startswith(month):
                    total += run["cost_usd"]
        return round(total, 4)

    def call(self, reel, agent, inputs, label=None):
        label = label or agent
        cap = self.load("config/budget.json")["monthly_usd"]
        if self.spent_this_month() >= cap:
            raise Refused(f"This month's ${cap} spending cap is reached.")
        with self.lock:
            self.active[reel].add(label)
        at, t0, cost, result = now(), time.monotonic(), 0, "ok"

        def started(process):
            with self.lock:
                self.procs.setdefault(reel, set()).add(process)
                if reel in self.stopped:
                    process.kill()
        try:
            data, cost = self.runner(agent, inputs, self.root / "prompts", started)
            return data
        except AgentFailed as e:
            cost, result = e.cost, str(e)
            raise
        except Exception as e:
            result = type(e).__name__
            raise
        finally:
            record = {"agent": label, "at": at, "seconds": round(time.monotonic() - t0, 1),
                      "cost_usd": cost, "result": result}
            with self.lock:
                self.active.get(reel, set()).discard(label)
                with self.store.path(reel, "runs.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record) + "\n")

    # ---- background work
    def running(self):
        with self.lock:
            return {reel: sorted(names) for reel, names in self.active.items()}

    def start(self, reel):
        with self.lock:
            if reel in self.active:
                return
            status = self.store.read(reel)
            if status["stage"] not in WORK or status["blocked"]:
                return
            self.active[reel] = set()
            self.stopped.discard(reel)
            threading.Thread(target=self._work, args=(reel,), daemon=True).start()

    def _work(self, reel):
        while True:
            with self.lock:
                status = self.store.read(reel)
                if status["stage"] not in WORK or status["blocked"]:
                    self.active.pop(reel, None)
                    self.procs.pop(reel, None)
                    return
            try:
                getattr(self, "_" + status["stage"])(reel, status)
                if reel in self.stopped:
                    raise Refused("stopped")
            except Exception as e:
                known = isinstance(e, (Refused, AgentFailed))
                reason = str(e) if known else f"Something broke in the app ({type(e).__name__}: {e})."
                if reel in self.stopped:
                    reason = "Stopped by you."
                with self.lock:
                    if self.store.read(reel)["stage"] in WORK:
                        self.store.block(reel, reason)

    def stop(self, reel):
        with self.lock:
            if reel not in self.active:
                raise Refused("Nothing is running for this reel.")
            self.stopped.add(reel)
            for p in self.procs.get(reel, ()):
                if p.poll() is None:
                    p.kill()

    def idle(self, reel):
        if reel in self.active:
            raise Refused("Agents are still working on this reel. Stop them first.")

    def retry(self, reel):
        with self.lock:
            self.idle(reel)
            self.store.block(reel, None)
            self.start(reel)

    def recover(self):
        for path in self.store.reels.glob("*/status.json"):
            status = json.loads(path.read_text(encoding="utf-8"))
            if status["stage"] in WORK and not status["blocked"]:
                self.store.block(status["id"], "Interrupted when the app closed.")

    # ---- steps
    def _researching(self, reel, status):
        """Collect from every source first, then let the agents read it all."""
        with self.lock:
            self.active[reel].add("collect")
        try:
            with ThreadPoolExecutor(2) as pool:
                one, two = pool.submit(self.sources.signals), pool.submit(self.sources.competitors)
                signals, rivals = one.result(), two.result()
        finally:
            with self.lock:
                self.active[reel].discard("collect")
        self.store.write(reel, "signals.json", {"at": now(), "items": signals["items"],
                                                "report": signals["report"] + rivals["report"]})
        if reel in self.stopped:
            raise Refused("Stopped by you.")
        page, found_in = self.page(), lambda *names: [i for i in signals["items"] if i["source"] in names]
        offered = [t["topic"] for t in self.optional(reel, "topics.json", {}).get("topics", [])]
        common = {"today": date.today().isoformat(), "page": page, "posted": self.load("knowledge/posted.json"),
                  "lessons": self.load("knowledge/lessons.md"), "already_offered": offered}
        pasted = [{"source": "Pasted by the creator", "who": r["account"], "title": r["about"], "url": r["url"],
                   "views": r["views"], "multiple": r["multiple"]}
                  for r in with_multiples(self.load("knowledge/competitor_reels.json"))]
        rival_items = pasted[:30] + [{k: v for k, v in i.items() if k != "caption"} for i in rivals["items"][:80]]
        jobs = {"news": ("research", {**common, "beat": "news", "signals": found_in("News", "Google Trends")}),
                "social": ("research", {**common, "beat": "social", "signals": found_in("Reddit", "X", "Hacker News")})}
        errors = [f"{r['source']}: {'; '.join(r['problems'])}" for r in signals["report"] + rivals["report"]
                  if r["status"] == "failed"]
        if rival_items:
            jobs["competitor"] = ("competitor", {"today": common["today"], "page": page, "posts": rival_items})
        else:
            errors.append("No competitor data was available.")
        found = {}
        with ThreadPoolExecutor(3) as pool:
            futures = {k: pool.submit(self.call, reel, agent, data, k) for k, (agent, data) in jobs.items()}
            for name, future in futures.items():
                try:
                    found[name] = clean(future.result())
                except (AgentFailed, Refused) as e:
                    errors.append(f"{name.capitalize()} research failed: {e}")
        if not found:
            raise AgentFailed(" ".join(errors))
        scouts = [found[k] for k in ("news", "social") if k in found]
        self.store.write(reel, "research.json", {k: [x for s in scouts for x in s[k]]
                                                 for k in ("topics", "unreachable", "injection_attempts")})
        self.store.write(reel, "competitors.json", found.get("competitor", {"themes": []}))
        self.store.update(reel, lambda s: s.update(errors=errors))
        self.store.move(reel, "scoring")

    def _scoring(self, reel, status):
        rules = self.load("config/scoring.json")
        data = clean(self.call(reel, "validator", {
            "today": date.today().isoformat(), "scoring": rules, "page": self.page(),
            "research": self.store.read(reel, "research.json"),
            "competitors": self.store.read(reel, "competitors.json"), "facts": self.facts(),
            "lessons": self.load("knowledge/lessons.md"), "posted": self.load("knowledge/posted.json")}))
        known = links_in([self.store.read(reel, n) for n in ("research.json", "competitors.json")])
        topics = []
        for i, t in enumerate(data["topics"]):
            total = 0
            for f in rules["factors"]:
                t["scores"][f["key"]] = max(0, min(f["weight"], t["scores"][f["key"]]))
                total += t["scores"][f["key"]]
            # A link the research never produced is dropped, so an invented one cannot reach the creator.
            t["evidence"] = [{**e, "source": platform(e["url"])} for e in t["evidence"] if e["url"] in known]
            topics.append({**t, "id": f"t{i + 1}", "total": total})
        topics.sort(key=lambda t: -t["total"])
        usable = [t["id"] for t in topics if not t["vetoes"]]
        if not usable:
            raise AgentFailed("Every topic was ruled out. Retry, or use your own idea.")
        below = max(t["total"] for t in topics if not t["vetoes"]) < rules["minimum"]
        used = {p["title"] for p in self.load("knowledge/posted.json")}
        plan = [p for p in self.plan() if p["must_post"] and p["hook"] not in used]
        self.store.write(reel, "topics.json", {
            "topics": topics, "winner": usable[0], "backups": usable[1:3], "below_minimum": below,
            "evergreen": sorted(plan, key=lambda p: -p["score"])[:3] if below else [],
            "injection_attempts": data["injection_attempts"]})
        self.choose_file(reel, usable[0])
        self.store.move(reel, "awaiting_topic_approval")

    def _scripting(self, reel, status):
        page, mode, own = self.page(), status["mode"], status["source"] == "own"
        current = self.optional(reel, "script.json", None)
        keep = (gates.spoken(current) if current else self.raw(reel)) if mode == "keep" else ""
        check = self.optional(reel, "factcheck.json", {"flags": []})
        data = self.call(reel, "scriptwriter", {
            "mode": mode, "target_seconds": status["target_seconds"], "page": page,
            "topic": None if own else self.store.read(reel, "topic.json"),
            "creator_words": self.creator_words(reel), "words_to_keep": keep, "facts": self.facts(),
            "hook_patterns": self.load("knowledge/hooks.md"), "playbook": self.load("knowledge/playbook.md"), "lessons": self.load("knowledge/lessons.md"),
            "compliance": self.load("knowledge/compliance.md"), "current_script": current,
            "flags": [f for f in check["flags"] if needs_fix(f)] if current else [], "notes": status.get("notes", "")})
        said = [row["say"] for row in data["rows"]]
        data = clean(data)
        if mode == "keep":
            for row, words in zip(data["rows"], said):
                row["say"] = words
            gates.check_verbatim(keep, data)
        self.save_script(reel, data)
        self.store.update(reel, lambda s: s.update(notes=""))
        self.store.move(reel, "fact_checking")

    def _fact_checking(self, reel, status):
        sha = self.store.sha(reel, "script.json")
        script = self.store.read(reel, "script.json")
        data = clean(self.call(reel, "factcheck", {
            "today": date.today().isoformat(), "rows": script["rows"], "caption": script["caption"],
            "facts": self.facts(), "creator_words": self.creator_words(reel),
            "compliance": self.load("knowledge/compliance.md")}))
        data["script_sha256"] = sha
        data["claims"] = [{**c, "url": c["url"] if is_link(c["url"]) else ""} for c in data["claims"]]
        self.store.write(reel, "factcheck.json", data)
        fix = any(needs_fix(f) for f in data["flags"])
        if (fix and status["mode"] != "keep" and not status.get("edited")
                and status["revisions"]["script"] < MAX_REWRITES):
            self.store.update(reel, lambda s: s["revisions"].update(script=s["revisions"]["script"] + 1))
            self.store.move(reel, "scripting")
        else:
            self.store.move(reel, "awaiting_script_approval")

    # ---- what the creator does
    def choose_file(self, reel, topic_id):
        for t in self.store.read(reel, "topics.json")["topics"]:
            if t["id"] == topic_id and not t["vetoes"]:
                self.store.write(reel, "topic.json", t)
                return self.store.sha(reel, "topic.json")
        raise Refused("That topic is not available.")

    def choose(self, reel, topic_id):
        if self.store.read(reel)["stage"] != "awaiting_topic_approval":
            raise Refused("This reel already has a topic.")
        return self.choose_file(reel, topic_id)

    def new_topics(self, reel):
        with self.lock:
            self.idle(reel)
            self.store.move(reel, "researching")
            self.start(reel)

    def send_back(self, reel, notes):
        if not notes.strip():
            raise Refused("Say what should change.")
        with self.lock:
            self.idle(reel)
            self.store.move(reel, "scripting")
            self.add_words(reel, [notes])
            self.store.update(reel, lambda s: (s.update(notes=notes, edited=False, revisions={"script": 0}),
                                               s["approvals"].pop("script", None)))
            self.start(reel)

    def edit_script(self, reel, rows, caption):
        with self.lock:
            self.idle(reel)
            old = self.store.read(reel, "script.json")
            if len(rows) != len(old["rows"]):
                raise Refused("The number of rows changed. Reload the page.")
            stage = self.store.read(reel)["stage"]
            if stage == "awaiting_footage":
                self.store.move(reel, "awaiting_script_approval")
            elif stage != "awaiting_script_approval":
                raise Refused("This script cannot be edited right now.")
            new, words = [], []
            for before, after in zip(old["rows"], rows):
                row = {k: str(after.get(k, before[k])) for k in before}
                words += [row[k] for k in ("say", "screen") if row[k] != before[k]]
                new.append(row)
            if caption != old["caption"]:
                words.append(caption)
            self.add_words(reel, words)
            self.save_script(reel, {**old, "rows": new, "caption": caption})
            self.store.update(reel, lambda s: (s.update(edited=True), s["approvals"].pop("script", None)))
            self.store.move(reel, "fact_checking")
            self.start(reel)

    def reject(self, reel):
        with self.lock:
            self.idle(reel)
            self.store.move(reel, "rejected")

    def save_script(self, reel, script):
        self.store.write(reel, "script.json", script)
        cell = lambda t: t.replace("|", "/").replace("\n", " ")
        lines = ["| Time | Say | Screen | Motion | Sound |", "|---|---|---|---|---|"]
        lines += ["| " + " | ".join(cell(r[k]) for k in ("time", "say", "screen", "motion", "sound")) + " |"
                  for r in script["rows"]]
        self.store.write(reel, "script.md", "\n".join(lines) + "\n\n## Caption\n\n" + script["caption"] + "\n")
