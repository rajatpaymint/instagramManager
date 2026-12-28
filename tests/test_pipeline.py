import json, shutil, tempfile, threading, time, unittest
from pathlib import Path
from app.agents import AgentFailed
from app.pipeline import Pipeline, with_multiples
from app.store import Refused, Store

ROOT = Path(__file__).parent.parent
SCORES = dict(shareability=20, first_hand=20, hook=15, timeliness=10, filming=8)


def topic(name, vetoes=(), **scores):
    return {"topic": name, "hook": name, "scores": {**SCORES, **scores}, "reasons": {}, "vetoes": list(vetoes),
            "evidence": [{"url": "https://example.com", "date": "", "claim": ""},
                         {"url": "javascript:alert(1)", "date": "", "claim": ""},
                         {"url": "https://invented.example/story", "date": "", "claim": ""}]}


def script(say="Hello founders", caption="Hi"):
    row = {"time": "0-4s", "say": say, "screen": "A \u2014 B", "motion": "", "sound": ""}
    return {"hooks": [], "rows": [row], "caption": caption, "injection_attempts": []}


def checked(*flags):
    return {"claims": [], "injection_attempts": [],
            "flags": [{"kind": k, "quote": "q", "reason": "r", "smallest_fix": "", "from_creator": mine}
                      for k, mine in flags]}


class FakeSources:
    def __init__(self):
        self.rivals = [{"source": "YouTube", "who": "a", "title": "t", "url": "https://y.t/1", "views": 9, "multiple": 3}]

    def signals(self):
        return {"items": [{"source": s, "url": "https://s/" + s, "title": s} for s in ("News", "Reddit")],
                "report": [{"source": "News", "status": "ok", "count": 1, "problems": []},
                           {"source": "X", "status": "failed", "count": 0, "problems": ["error 402"]}]}

    def competitors(self):
        return {"items": self.rivals, "report": []}


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("config", "knowledge"):
            shutil.copytree(ROOT / d, self.root / d)
        self.save("knowledge/competitor_reels.json", [{"id": "1", "account": "a", "url": "https://x.y", "views": 5, "about": "Hook"}])
        self.calls = []
        self.replies = {
            "research": {"topics": [{"evidence": [{"url": "https://example.com"}]}], "unreachable": [], "injection_attempts": []},
            "competitor": {"themes": [], "limits": "", "injection_attempts": []},
            "validator": {"topics": [topic("low", shareability=1), topic("best", shareability=30),
                                     topic("mid"), topic("banned", ["x"], shareability=30, hook=20)],
                          "injection_attempts": []},
            "scriptwriter": script(), "factcheck": checked()}
        self.store = Store(self.root)
        self.sources = FakeSources()
        self.p = Pipeline(self.store, self.root, self.fake, self.sources)

    def save(self, name, data):
        (self.root / name).write_text(json.dumps(data), encoding="utf-8")

    def fake(self, name, inputs, prompts, on_start):
        self.calls.append((name, inputs))
        reply = self.replies[name]
        if isinstance(reply, Exception):
            raise reply
        return json.loads(json.dumps(reply)), 0.5

    def names(self):
        return [n for n, _ in self.calls]

    def wait(self, reel):
        end = time.time() + 5
        while reel in self.p.running():
            self.assertLess(time.time(), end, "pipeline did not finish")
            time.sleep(0.01)
        return self.store.read(reel)

    def suggested(self):
        reel = self.store.create("x")
        self.p.start(reel)
        return reel, self.wait(reel)

    def own(self, raw="Hello founders", mode="idea"):
        reel = self.store.create("x", "own", mode, raw)
        self.p.start(reel)
        return reel, self.wait(reel)

    def test_suggested_stops_for_topic(self):
        reel, s = self.suggested()
        self.assertEqual(s["stage"], "awaiting_topic_approval")
        t = self.store.read(reel, "topics.json")
        by = {x["id"]: x["topic"] for x in t["topics"]}
        self.assertEqual([by[t["winner"]]] + [by[b] for b in t["backups"]], ["best", "mid", "low"])
        self.assertEqual(self.store.read(reel, "topic.json")["total"], 83)
        self.assertEqual(len(self.store.read(reel, "topic.json")["evidence"]), 1)

    def test_vetoed_topic_cannot_be_chosen(self):
        reel, _ = self.suggested()
        banned = next(t["id"] for t in self.store.read(reel, "topics.json")["topics"] if t["vetoes"])
        with self.assertRaises(Refused):
            self.p.choose(reel, banned)

    def test_weak_week_offers_the_plan(self):
        self.save("knowledge/plan30.json", [{"hook": str(n), "score": n, "must_post": n > 1} for n in range(6)])
        self.replies["validator"]["topics"] = [topic("weak", shareability=1)]
        reel, _ = self.suggested()
        t = self.store.read(reel, "topics.json")
        self.assertTrue(t["below_minimum"])
        self.assertEqual([p["score"] for p in t["evergreen"]], [5, 4, 3])

    def test_own_idea_skips_scoring(self):
        _, s = self.own()
        self.assertEqual(s["stage"], "awaiting_script_approval")
        self.assertEqual(self.names(), ["scriptwriter", "factcheck"])

    def test_one_research_failure_continues(self):
        self.replies["research"] = AgentFailed("down")
        _, s = self.suggested()
        self.assertEqual(s["stage"], "awaiting_topic_approval")
        self.assertIn("News research failed: down", s["errors"])
        self.assertIn("Social research failed: down", s["errors"])

    def test_both_failing_blocks_and_retry_works(self):
        good = self.replies["research"]
        self.replies["research"] = self.replies["competitor"] = AgentFailed("down")
        reel, s = self.suggested()
        self.assertEqual(s["stage"], "researching")
        self.assertIn("down", s["blocked"])
        self.replies["research"] = good
        self.p.retry(reel)
        self.assertEqual(self.wait(reel)["stage"], "awaiting_topic_approval")

    def test_no_competitor_data_is_said(self):
        self.save("knowledge/competitor_reels.json", [])
        self.sources.rivals = []
        _, s = self.suggested()
        self.assertNotIn("competitor", self.names())
        self.assertIn("No competitor data was available.", s["errors"])

    def test_approved_script_can_be_sent_back(self):
        reel, _ = self.own()
        self.store.move(reel, "awaiting_footage")
        self.store.update(reel, lambda s: s["approvals"].update(script={"sha256": "x"}))
        self.p.send_back(reel, "Use a new hook")
        s = self.wait(reel)
        self.assertEqual((s["stage"], s["approvals"]), ("awaiting_script_approval", {}))

    def test_scriptwriter_reads_the_playbook(self):
        self.own()
        sent = next(i for n, i in self.calls if n == "scriptwriter")
        self.assertIn("Something changes every", sent["playbook"])

    def test_each_scout_gets_its_own_signals(self):
        _, s = self.suggested()
        got = {i["beat"]: [x["source"] for x in i["signals"]] for n, i in self.calls if n == "research"}
        self.assertEqual(got, {"news": ["News"], "social": ["Reddit"]})
        rival = next(i for n, i in self.calls if n == "competitor")
        self.assertEqual([p["source"] for p in rival["posts"]], ["Pasted by the creator", "YouTube"])
        self.assertIn("X: error 402", s["errors"])

    def test_at_most_two_rewrites(self):
        self.replies["factcheck"] = checked(("compliance", True))
        _, s = self.own()
        self.assertEqual(self.names().count("scriptwriter"), 3)
        self.assertEqual(s["stage"], "awaiting_script_approval")

    def test_agent_claims_are_rewritten_but_the_creators_are_not(self):
        self.replies["factcheck"] = checked(("false", True), ("unsupported", True))
        self.own()
        self.assertEqual(self.names().count("scriptwriter"), 1)
        self.calls.clear()
        self.replies["factcheck"] = checked(("unsupported", False))
        self.own()
        self.assertEqual(self.names().count("scriptwriter"), 3)

    def test_rewrites_never_hear_about_the_creators_claims(self):
        self.replies["factcheck"] = checked(("false", True), ("compliance", True))
        self.own()
        rewrite = [i for n, i in self.calls if n == "scriptwriter"][1]
        self.assertEqual([f["kind"] for f in rewrite["flags"]], ["compliance"])

    def test_keep_mode(self):
        self.replies["factcheck"] = checked(("compliance", True))
        self.replies["scriptwriter"] = script("My \u2014 words")
        reel, s = self.own("My \u2014 words", "keep")
        self.assertEqual(self.names(), ["scriptwriter", "factcheck"])
        row = self.store.read(reel, "script.json")["rows"][0]
        self.assertEqual((row["say"], row["screen"]), ("My \u2014 words", "A, B"))
        _, s = self.own("Other words", "keep")
        self.assertIn("changed your words", s["blocked"])

    def test_only_confirmed_facts_are_sent(self):
        self.save("knowledge/facts.json", [{"text": "yes", "limits": "", "confirmed": True},
                                           {"text": "no", "limits": "", "confirmed": False}])
        self.own()
        for _, inputs in self.calls:
            self.assertEqual([f["text"] for f in inputs["facts"]], ["yes"])

    def test_edit_rechecks_without_rewriting(self):
        reel, _ = self.own()
        self.store.move(reel, "awaiting_footage")
        self.calls.clear()
        self.replies["factcheck"] = checked(("compliance", False))
        self.p.edit_script(reel, [{"say": "My own line"}], "Hi")
        self.assertEqual(self.wait(reel)["stage"], "awaiting_script_approval")
        self.assertEqual(self.names(), ["factcheck"])
        self.assertIn("My own line", self.calls[0][1]["creator_words"])

    def test_send_back_passes_notes(self):
        reel, _ = self.own()
        self.calls.clear()
        self.p.send_back(reel, "Make it funnier")
        self.wait(reel)
        self.assertEqual(self.calls[0][1]["notes"], "Make it funnier")
        self.assertEqual(self.store.read(reel)["notes"], "")

    def test_spending_cap(self):
        self.save("config/budget.json", {"monthly_usd": 1})
        self.own()
        self.assertEqual(self.p.spent_this_month(), 1)
        self.calls.clear()
        _, s = self.own()
        self.assertIn("spending cap", s["blocked"])
        self.assertEqual(self.calls, [])

    def test_recover_does_not_spend(self):
        reel = self.store.create("x")
        self.p.recover()
        self.assertIn("Interrupted", self.store.read(reel)["blocked"])
        self.assertEqual(self.calls, [])

    def test_stop(self):
        gate, entered = threading.Event(), threading.Event()

        def slow(name, inputs, prompts, on_start):
            entered.set()
            gate.wait(5)
            return script(), 0
        self.p.runner = slow
        reel = self.store.create("x", "own", "idea", "hi")
        self.p.start(reel)
        entered.wait(5)
        self.p.stop(reel)
        gate.set()
        self.assertEqual(self.wait(reel)["blocked"], "Stopped by you.")

    def test_multiple_needs_ten_reels(self):
        few = [{"account": "a", "views": 100}] * 9
        self.assertIsNone(with_multiples(few)[0]["multiple"])
        self.assertEqual(with_multiples(few + [{"account": "a", "views": 300}])[0]["multiple"], 3.0)


if __name__ == "__main__":
    unittest.main()
