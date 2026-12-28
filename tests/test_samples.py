import json, shutil, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from app import files
from app.giveaways import Giveaways
from app.pipeline import Pipeline
from app.server import App
from app.store import Refused, Store
from cloud import setup

ROOT = Path(__file__).parent.parent
FORM = {"keyword": "TERM", "post": "reel", "replies": ["one"], "dm1": "Hi", "follow_button": "Follow me", "button": "Send it",
        "dm2": "Here", "link": "", "link_title": ""}


class Samples(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("config", "knowledge"):
            shutil.copytree(ROOT / d, self.root / d)
        self.app = App(self.root, self.root / "auth.json", Pipeline(Store(self.root), self.root))

    def mine(self, **more):
        files.save(self.root, "config/page.json", {"handle": "@me", "instagram_user_id": "9", **more})

    def test_sample_is_recognised_even_when_copied(self):
        self.assertTrue(files.is_sample(self.root))
        files.save(self.root, "config/page.json", files.load(self.root, "config/page.json"))
        self.assertTrue(files.is_sample(self.root))
        self.mine()
        self.assertFalse(files.is_sample(self.root))
        self.assertFalse(self.app.state()["sample"])

    def test_giveaways_never_go_out_with_the_sample_profile(self):
        g = self.app.gifts
        id = g.save(FORM)
        for change in (lambda: g.go_live(id, ""), lambda: g.to_cloud(id)):
            with self.assertRaisesRegex(Refused, "sample page"):
                change()
        self.mine(instagram_user_id="")
        with self.assertRaisesRegex(Refused, "not connected"):
            g.go_live(id, "")

    def test_cloudflare_setup_stops_before_doing_anything(self):
        with patch.object(setup, "wrangler") as run, patch.object(setup, "HERE", self.root / "cloud"):
            with self.assertRaisesRegex(SystemExit, "sample page"):
                setup.main()
        run.assert_not_called()

    def test_sample_facts_cannot_be_confirmed_unchanged(self):
        fact = files.load(self.root, "knowledge/facts.json")[0]["text"]
        with self.assertRaisesRegex(Refused, "sample"):
            self.app.facts({"do": "confirm", "old": fact, "text": fact + " "})
        self.assertTrue(self.app.facts({"do": "confirm", "old": fact, "text": "Something true"})[0]["confirmed"])

    def test_daily_scan_does_not_spend_money_on_the_sample(self):
        with patch.object(self.app.ideas, "due", return_value=True), patch.object(self.app.ideas, "start") as start:
            self.app.ideas.turn()
            start.assert_not_called()
            self.mine()
            self.app.ideas.turn()
            start.assert_called_once()

    def test_nothing_is_written_for_one_person(self):
        shipped = [p for d in ("app", "web", "cloud", "prompts", "config", "knowledge") for p in (ROOT / d).glob("*")
                   if p.suffix in (".py", ".js", ".mjs", ".md", ".json", ".html")]
        for p in shipped:
            self.assertNotRegex(p.read_text(encoding="utf-8"), r"(?i)\braj" + r"at", p.name)
        for p in (ROOT / "prompts").glob("*.md"):
            self.assertNotRegex(p.read_text(encoding="utf-8"), r"(?i)\b(he|him|his)\b", p.name)

    def test_the_sample_cannot_be_taken_for_a_real_person(self):
        page = files.read(ROOT / "config/page.json", "page")
        self.assertGreater(len(page["handle"].lstrip("@")), 30)  # Instagram allows 30, so nobody can own it
        self.assertEqual(page["instagram_user_id"], "")
        self.assertEqual(files.read(ROOT / "knowledge/posted.json", "posted"), [])
        for f in files.read(ROOT / "knowledge/facts.json", "facts"):
            self.assertTrue(f["text"].startswith("SAMPLE: ") and not f["confirmed"])

    def test_the_default_follow_message_tells_nobodys_story(self):
        from app.giveaways import FOLLOW
        self.assertNotRegex(FOLLOW["dm1"], r"(?i)\b(I've|I have|my|startup|raising|selling)\b")

    def test_agents_write_for_the_users_own_audience(self):
        for p in (ROOT / "prompts").glob("*.md"):
            self.assertNotRegex(p.read_text(encoding="utf-8"), r"(?i)\b(founders?|startups?|hindi)\b", p.name)
        self.assertNotRegex((ROOT / "config/scoring.json").read_text(encoding="utf-8"), r"(?i)founder")

    def test_the_sample_plan_goes_once_the_page_is_your_own(self):
        p = Pipeline(Store(self.root), self.root)
        self.assertEqual(len(p.plan()), 2)
        files.save(self.root, "config/page.json", {"handle": "@baker"})
        self.assertEqual(p.plan(), [])
        files.save(self.root, "knowledge/plan30.json", [{"hook": "Mine"}])
        self.assertEqual(p.plan(), [{"hook": "Mine"}])


if __name__ == "__main__":
    unittest.main()
