import contextlib, io, json, os, shutil, stat, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from app import files, sources
from app.sources import SourceError, Sources, add_multiples, item
from app.store import Refused

ROOT = Path(__file__).parent.parent
OLD = datetime.now(timezone.utc) - timedelta(days=4)
KEY = "k" * 40


class SourcesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "config", self.root / "config")
        self.s = Sources(self.root)

    def test_multiples_compare_same_format_and_skip_new_posts(self):
        shorts = [item("YouTube", "a", "s", "u", OLD, views=100, format="Short") for _ in range(5)]
        hit = item("YouTube", "a", "hit", "u", OLD, views=400, format="Short")
        long = item("YouTube", "a", "long", "u", OLD, views=9000, format="Long video")
        new = item("YouTube", "a", "new", "u", datetime.now(timezone.utc), views=5000, format="Short")
        got = {i["title"]: i["multiple"] for i in add_multiples(shorts + [hit, long, new])}
        self.assertEqual((got["hit"], got["long"], got["new"]), (4.0, None, None))

    def test_youtube_reads_likes(self):
        feed = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/"><entry>
<title>t</title><link href="https://www.youtube.com/shorts/x"/><published>2026-12-01T00:00:00+00:00</published>
<media:group><media:community><media:starRating count="7"/><media:statistics views="90"/></media:community></media:group>
</entry></feed>'''
        with patch.object(sources, "fetch", return_value=feed):
            got = sources.youtube({"username": "a", "youtube": "UC"})[0]
        self.assertEqual((got["views"], got["likes"]), (90, 7))

    def test_instagram_needs_ten(self):
        few = [item("Instagram", "a", "r", "u", OLD, views=10) for _ in range(9)]
        self.assertIsNone(add_multiples(few)[0]["multiple"])

    def test_one_broken_source_does_not_stop_the_rest(self):
        def bad():
            raise SourceError("error 429.")
        got = self.s._collect([("A", "x", lambda: [1, 2]), ("B", "y", bad), ("C", "z", lambda: {}["no"])], {"D": "off"})
        self.assertEqual({r["source"]: (r["status"], r["count"]) for r in got["report"]},
                         {"A": ("ok", 2), "B": ("failed", 0), "C": ("failed", 0), "D": ("off", 0)})

    def test_keys_are_private_and_other_lines_stay(self):
        (self.root / ".env").write_text("OTHER=1\nX_BEARER_TOKEN=\n")
        self.s.set_key("X_BEARER_TOKEN", KEY)
        self.assertEqual(self.s.keys(), {"X_BEARER_TOKEN": KEY})
        self.assertIn("OTHER=1", (self.root / ".env").read_text())
        self.assertEqual(stat.S_IMODE(os.stat(self.root / ".env").st_mode), 0o600)
        for bad in ("short", KEY + "\nEVIL=1"):
            with self.assertRaises(Refused):
                self.s.set_key("X_BEARER_TOKEN", bad)
        self.s.set_key("X_BEARER_TOKEN", "")
        self.assertEqual(self.s.keys(), {})

    def test_x_cap_stops_before_spending(self):
        with patch.object(sources, "x_posts", return_value=[{}] * 30) as ask:
            self.s.x_search("q", KEY, 30)
            self.assertEqual(self.s.x_spent(), 0.15)
            (self.root / "logs/x_usage.jsonl").write_text(json.dumps({"at": sources.now(), "usd": 4.9}) + "\n")
            with self.assertRaisesRegex(SourceError, "cap"):
                self.s.x_search("q", KEY, 30)
            self.assertEqual(ask.call_count, 1)

    def test_instagram_and_x_answers(self):
        ig = {"business_discovery": {"media": {"data": [
            {"media_product_type": "REELS", "caption": "Hi", "permalink": "https://i/1", "timestamp": "2026-12-01T10:00:00+0000", "view_count": 7},
            {"media_product_type": "FEED", "permalink": "https://i/2"}]}}}
        with patch.object(sources, "fetch", return_value=json.dumps(ig).encode()) as f:
            got = sources.instagram({"username": "a"}, KEY, "1", "v27.0")
            self.assertEqual([(g["url"], g["views"]) for g in got], [("https://i/1", 7)])
            self.assertNotIn(KEY, f.call_args.args[0])
        x = {"data": [{"id": "5", "text": "Post", "created_at": "2026-12-25T10:00:00.000Z", "public_metrics": {"like_count": 3, "repost_count": 2}}]}
        with patch.object(sources, "fetch", return_value=json.dumps(x).encode()):
            got = sources.x_posts("q", KEY, 30)[0]
            self.assertEqual((got["url"], got["likes"], got["reposts"]), ("https://x.com/i/status/5", 3, 2))

    def test_waits_as_long_as_asked_but_not_forever(self):
        self.assertEqual(sources.wait_for({"x-ratelimit-reset": "7"}), 8)
        self.assertEqual(sources.wait_for({"Retry-After": "900"}), 15)
        self.assertEqual(sources.wait_for({}), 5)

    def test_unsafe_feed_and_address(self):
        with self.assertRaises(SourceError):
            sources.xml(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')
        with self.assertRaises(SourceError):
            sources.fetch("file:///etc/passwd")
        for bad in ("https://evil.com/@a", "http://www.youtube.com/@a", "https://www.youtube.com/watch?v=1"):
            with self.assertRaises(Refused):
                sources.find_channel(bad)

    def test_the_account_id_is_found_from_the_key(self):
        files.save(self.root, "config/page.json", {"handle": "@Me", "audience": "x"})
        self.s.set_key("META_ACCESS_TOKEN", KEY)
        pages = {"data": [{"id": "1"}, {"id": "2", "instagram_business_account": {"id": "8", "username": "other"}},
                          {"id": "3", "instagram_business_account": {"id": "9", "username": "me"}}]}
        with patch.object(sources, "fetch", return_value=json.dumps(pages).encode()):
            self.s.connect()
        self.assertEqual(files.load(self.root, "config/page.json"), {"handle": "@Me", "audience": "x", "instagram_user_id": "9"})
        with patch.object(sources, "fetch", return_value=b'{"data": []}'), self.assertRaisesRegex(Refused, "cannot see @me"):
            self.s.connect()

    def test_testing_the_key_connects_the_account_first(self):
        files.save(self.root, "config/page.json", {"handle": "@me"})
        self.s.set_key("META_ACCESS_TOKEN", KEY)
        pages = {"data": [{"id": "3", "instagram_business_account": {"id": "9", "username": "me"}}]}
        with patch.object(sources, "fetch", return_value=json.dumps(pages).encode()), patch.object(sources, "instagram", return_value=[{"views": 5}]) as read:
            self.assertIn("Instagram works", self.s.test("META_ACCESS_TOKEN"))
        self.assertEqual(read.call_args.args[2], "9")
        self.assertEqual(read.call_args.args[0]["username"], files.load(self.root, "config/competitors.json")["accounts"][0]["username"])

    def test_connecting_waits_for_the_users_own_page(self):
        self.s.set_key("META_ACCESS_TOKEN", KEY)
        with patch.object(sources, "fetch") as ask, self.assertRaisesRegex(Refused, "key was saved"):
            self.s.connect()
        ask.assert_not_called()

    def test_competitor_cache_notices_changes(self):
        with patch.object(sources, "youtube", return_value=[]) as ask:
            self.s.competitors()
            n = ask.call_count
            self.s.competitors()
            self.assertEqual(ask.call_count, n)
            p = self.root / "config/competitors.json"
            d = json.loads(p.read_text())
            d["accounts"].pop()
            files.save(self.root, "config/competitors.json", d)
            self.s.competitors()
            self.assertGreater(ask.call_count, n)


if __name__ == "__main__":
    unittest.main()
