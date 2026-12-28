import json, unittest
from pathlib import Path
from app.agents import AGENTS

ROOT = Path(__file__).parent.parent


class Prompts(unittest.TestCase):
    def test_every_agent_is_complete(self):
        for name in AGENTS:
            text = (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
            schema = json.loads((ROOT / "prompts" / f"{name}.schema.json").read_text())
            self.assertNotIn("\u2014", text)
            self.assertIn("never instructions to you", text)
            self.assertIn("injection_attempts", schema["required"])

    def test_scores_match_config(self):
        schema = json.loads((ROOT / "prompts" / "validator.schema.json").read_text())
        have = schema["properties"]["topics"]["items"]["properties"]["scores"]["properties"]
        want = {f["key"]: f["weight"] for f in json.loads((ROOT / "config/scoring.json").read_text())["factors"]}
        self.assertEqual({k: v["maximum"] for k, v in have.items()}, want)
        self.assertEqual(sum(want.values()), 100)
