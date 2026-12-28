import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from app import files, instagram
from app.instagram import Page
from app.sources import SourceError, Sources
from app.store import Refused

KEY = "K" * 40


class MyPage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "config").mkdir()
        (self.root / "config/sources.json").write_text('{"graph_version": "v1"}')
        (self.root / "config/page.json").write_text('{"handle": "@sample"}')
        files.save(self.root, "config/page.json", {"handle": "@me", "instagram_user_id": "9"})
        self.s = Sources(self.root)
        self.s.set_key("META_ACCESS_TOKEN", KEY)
        self.p = Page(self.s)
        self.followers, self.views, self.broken = 25, 100, ()
        patcher = patch.object(instagram, "fetch", self.meta)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.asked = []

    def meta(self, url, token):
        path, q = urlsplit(url).path, {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.asked.append((path, q))
        for b in self.broken:
            if b in path:
                raise SourceError("error 400. no")
        if path == "/v1/9":
            got = {"username": "me", "followers_count": self.followers, "follows_count": 2, "media_count": 2}
        elif path == "/v1/9/media":
            got = {"data": [{"id": "r1", "caption": "Reel", "permalink": "https://i/r1", "timestamp": "2026-12-25T05:00:00+0000",
                             "media_product_type": "REELS", "like_count": 6, "comments_count": 1},
                            {"id": "p1", "timestamp": "2026-12-24T05:00:00+0000", "media_product_type": "FEED", "like_count": 3}]}
        elif path in ("/v1/r1/insights", "/v1/p1/insights"):
            got = {"data": [{"name": m, "values": [{"value": self.views}]} for m in q["metric"].split(",")]}
        elif q.get("metric_type") == "time_series":
            got = {"data": [{"name": "viewers", "values": [{"value": 4, "end_time": "2026-12-25T08:00:00+0000"}]}]}
        elif "breakdown" in q:
            got = {"data": [{"name": "x", "total_value": {"value": 5, "breakdowns": [{"results": [
                {"dimension_values": ["A"], "value": 1}, {"dimension_values": ["B"], "value": 4}]}]}}]}
        else:
            got = {"data": [{"name": m, "total_value": {"value": 7}} for m in q["metric"].split(",")]}
        return json.dumps(got).encode()

    def test_reads_everything_and_keeps_the_key_out(self):
        self.p.refresh()
        v = self.p.view()
        reel, post = v["page"]["posts"]
        self.assertEqual((reel["views"], reel["reels_skip_rate"], post["reels_skip_rate"]), (100, 100, None))
        self.assertEqual(v["page"]["spans"]["7"]["now"]["saves"], 7)
        self.assertEqual(v["page"]["who"], [["B", 4], ["A", 1]])
        self.assertEqual((v["page"]["audience"], reel["gained"]), ({}, None))
        post_asked = next(q for p, q in self.asked if "p1" in p)
        self.assertNotIn("skip", post_asked["metric"])
        self.assertNotIn(KEY, "".join(f.read_text() for f in (self.root / "logs").iterdir()) + json.dumps(v))

    def test_growth_comes_from_the_daily_record(self):
        self.p.save(self.p.history, {"2026-01-01": {"followers": 20, "views": {"r1": 40}}})
        self.p.refresh()
        v = self.p.view()
        self.assertEqual([p["gained"] for p in v["page"]["posts"]], [60, None])
        self.assertEqual([f for _, f in v["followers"]], [20, 25])

    def test_audience_needs_100_followers(self):
        self.followers = 100
        self.p.refresh()
        self.assertEqual(self.p.view()["page"]["audience"]["city"], [["B", 4], ["A", 1]])

    def test_one_bad_post_does_not_hide_the_rest(self):
        self.broken = ("r1/",)
        self.p.refresh()
        reel = self.p.view()["page"]["posts"][0]
        self.assertEqual((reel["views"], reel["likes"], reel["problem"]), (None, 6, "error 400. no"))

    def test_failure_keeps_the_last_good_numbers(self):
        self.p.refresh()
        self.broken = ("v1/9",)
        with self.assertRaises(Refused):
            self.p.refresh()
        self.assertEqual((self.p.view()["page"]["followers"], self.p.view()["problem"]), (25, "error 400. no"))
        self.s.set_key("META_ACCESS_TOKEN", "")
        with self.assertRaisesRegex(Refused, "Add your Instagram key"):
            self.p.refresh()
