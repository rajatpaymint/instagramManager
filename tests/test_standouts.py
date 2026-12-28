import json, shutil, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from app.agents import AgentFailed
from app.pipeline import Pipeline
from app.standouts import Standouts
from app.store import Refused, Store

ROOT = Path(__file__).parent.parent


def post(name, multiple, **more):
    return {"source": "Instagram", "who": "a", "title": name, "caption": name, "url": "https://i/" + name, "date": "",
            "views": 10, "likes": 2, "comments": 1, "multiple": multiple, "compared_with": 12, **more}


def verdict(url, keep):
    return {"url": url, "keep": keep, "reason": "r", "why_it_worked": "", "format": "Talking to camera" if keep else "",
            "topic": "", "angle": "a \u2014 b", "hook": "", "steps": ["one"] if keep else [], "needs": []}


class FakeSources:
    items = []

    def competitors(self, max_hours):
        return {"items": self.items, "report": [{"source": "Instagram", "status": "ok", "count": 1, "problems": []}]}


class Daily(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for d in ("config", "knowledge"):
            shutil.copytree(ROOT / d, root / d)
        self.asked, self.answer = [], lambda urls: [verdict(u, u.endswith("good")) for u in urls]
        self.sources = FakeSources()
        self.p = Pipeline(Store(root), root, self.fake, self.sources)
        self.s = Standouts(self.p)

    def fake(self, name, inputs, prompts, on_start):
        urls = [p["url"] for p in inputs["posts"]]
        self.asked.append(urls)
        self.kept_before = len(inputs["already_kept"])
        got = self.answer(urls)
        if isinstance(got, Exception):
            raise got
        return {"reviews": got, "injection_attempts": []}, 0.25

    def scan(self, *items):
        self.sources.items = list(items)
        self.s.run()
        return {i["title"]: i for i in self.s.view()["items"]}

    def test_every_post_is_reviewed_once_and_then_kept(self):
        got = self.scan(post("good", 5), post("bad", 3), post("small", 2.9), post("new", None))
        self.assertEqual(set(got), {"good", "bad", "small", "new"})
        self.assertEqual(self.asked, [["https://i/" + n for n in ("good", "bad", "small", "new")]])
        self.assertEqual((got["good"]["review"]["keep"], got["bad"]["review"]["keep"]), (True, False))
        self.assertNotIn("\u2014", got["good"]["review"]["angle"])
        got = self.scan(post("good", 2, views=99, likes=50))
        self.assertEqual((len(self.asked), set(got)), (1, {"good", "bad", "small", "new"}))
        self.assertEqual((got["good"]["views"], got["good"]["likes"], got["good"]["review"]["keep"]), (99, 50, True))
        self.assertEqual(self.p.spent_this_month(), 0.25)

    def test_his_marks_survive_later_scans(self):
        self.scan(post("good", 5), post("bad", 3))
        self.s.sort("https://i/good", deleted=True, shortlisted=True)
        got = self.scan(post("good", 6), post("new good", 4))
        self.assertTrue(got["good"]["deleted"] and got["good"]["shortlisted"])
        self.assertEqual((self.asked[1:], self.kept_before), ([["https://i/new good"]], 1))
        self.s.sort("https://i/good", deleted=False)
        self.assertFalse(self.scan()["good"]["deleted"])
        for url in ("https://i/bad", "https://i/none"):
            with self.assertRaises(Refused):
                self.s.sort(url, deleted=True)

    def test_failed_and_missing_reviews_are_tried_again(self):
        self.answer = lambda urls: AgentFailed("slow", 0.1)
        self.scan(post("good", 5))
        self.assertEqual((self.s.view()["error"], self.s.view()["done_at"], self.s.step), ("slow", None, ""))
        self.answer = lambda urls: [verdict("https://i/invented", True)]
        self.scan(post("good", 5))
        self.assertIn("1 posts were not reviewed", self.s.view()["error"])
        self.assertEqual(len(self.s.view()["items"]), 1)
        self.answer = lambda urls: [verdict(u, True) for u in urls]
        self.assertTrue(self.scan(post("good", 5))["good"]["review"]["keep"])
        self.assertEqual(self.s.view()["error"], "")

    def test_big_lists_are_split(self):
        self.answer = lambda urls: [verdict(u, n == 0) for n, u in enumerate(urls)]
        self.scan(*[post(str(n), 4) for n in range(80)])
        self.assertEqual(list(map(len, self.asked)), [35, 35, 10])
        self.assertEqual(self.kept_before, 2)

    def test_spending_cap_stops_it(self):
        (self.p.root / "config/budget.json").write_text('{"monthly_usd": 0}')
        self.scan(post("good", 5))
        self.assertEqual(self.asked, [])
        self.assertIn("spending cap", self.s.view()["error"])

    def test_nothing_read_is_not_a_finished_day(self):
        self.scan()
        self.assertIsNone(self.s.view()["done_at"])

    def test_runs_once_a_day_after_seven(self):
        eight = datetime.now().astimezone().replace(hour=8, minute=0)
        self.assertFalse(self.s.due(eight.replace(hour=6)))
        self.assertTrue(self.s.due(eight))
        self.s.write(lambda d: d.update(tries=[eight.isoformat()]))
        self.assertFalse(self.s.due(eight + timedelta(minutes=30)))
        self.assertTrue(self.s.due(eight + timedelta(hours=2)))
        self.s.write(lambda d: d.update(done_at=eight.isoformat()))
        self.assertFalse(self.s.due(eight + timedelta(hours=2)))
        self.assertTrue(self.s.due(eight + timedelta(days=1)))

    def test_schema_names_match_my_reels(self):
        mine = json.loads((ROOT / "config/my_reels.json").read_text())
        have = json.loads((ROOT / "prompts/standouts.schema.json").read_text())["properties"]["reviews"]["items"]["properties"]
        self.assertEqual(have["format"]["enum"], [*mine["formats"], ""])
        self.assertEqual(have["topic"]["enum"], [*mine["topics"], ""])
