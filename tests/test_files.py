import json, tempfile, unittest
from pathlib import Path
from app import files
from app.pipeline import Pipeline
from app.sources import Sources
from app.store import Refused, Store


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.put("config/page.json", {"handle": "@sample", "instagram_user_id": ""})
        self.put("config/sources.json", {"graph_version": "v1"})
        self.put("knowledge/lessons.md", "sample")

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def test_yours_wins_and_the_sample_is_the_fallback(self):
        self.assertEqual(files.load(self.root, "config/page.json")["handle"], "@sample")
        self.put("my/config/page.json", {"handle": "@me"})
        self.assertEqual(files.load(self.root, "config/page.json"), {"handle": "@me"})
        self.assertEqual(files.load(self.root, "knowledge/lessons.md"), "sample")

    def test_saving_never_changes_the_sample(self):
        before = (self.root / "config/page.json").read_bytes()
        files.save(self.root, "config/page.json", {"handle": "@me"})
        self.assertEqual((self.root / "config/page.json").read_bytes(), before)
        self.assertEqual(files.load(self.root, "config/page.json"), {"handle": "@me"})

    def test_a_damaged_private_file_is_named_and_not_replaced(self):
        for bad in (b"{", b"\xff\xfe"):
            self.put("my/config/page.json", "")
            (self.root / "my/config/page.json").write_bytes(bad)
            with self.assertRaisesRegex(Refused, "my/config/page.json"):
                files.load(self.root, "config/page.json")

    def test_the_account_id_comes_from_the_page_and_agents_never_see_it(self):
        self.put("my/config/page.json", {"handle": "@me", "instagram_user_id": "9"})
        s = Sources(self.root)
        self.assertEqual((s.config()["instagram_user_id"], s.config()["graph_version"]), ("9", "v1"))
        self.assertEqual(Pipeline(Store(self.root), self.root, sources=s).page(), {"handle": "@me"})


if __name__ == "__main__":
    unittest.main()
