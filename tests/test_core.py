import json, tempfile, unittest
from pathlib import Path
from app import agents, gates
from app.auth import Auth
from app.store import Refused, Store

ROOT = Path(__file__).parent.parent
PASS = "correct horse battery"


class Core(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = Store(self.tmp.name)
        self.a = Auth(Path(self.tmp.name) / "private" / "auth.json")
        self.a.setup(PASS)

    def ready(self, say="Hello founders", flags=()):
        r = self.s.create("Test", "own", "keep", say)
        self.s.write(r, "script.json", {"rows": [{"say": say}], "caption": "Hi"})
        self.s.write(r, "factcheck.json", {"script_sha256": self.s.sha(r, "script.json"),
                                           "flags": list(flags)})
        self.s.move(r, "fact_checking")
        self.s.move(r, "awaiting_script_approval")
        return r

    def approve(self, r, word=PASS):
        return gates.approve(self.s, self.a, r, "script", word, self.s.sha(r, "script.json"))

    def test_cannot_skip_a_stage(self):
        r = self.s.create("x")
        with self.assertRaises(Refused):
            self.s.move(r, "awaiting_footage")

    def test_same_name_gets_its_own_folder(self):
        self.assertNotEqual(self.s.create("x"), self.s.create("x"))

    def test_path_escape_is_refused(self):
        with self.assertRaises(Refused):
            self.s.path("../../etc", "passwd")

    def test_raw_input_is_kept(self):
        r = self.s.create("x", "own", "shape", "mera idea\n")
        self.assertEqual(self.s.path(r, "input.md").read_text(encoding="utf-8"), "mera idea\n")

    def test_approve_then_edit_voids(self):
        r = self.ready()
        self.assertEqual(self.approve(r)["stage"], "awaiting_footage")
        key = self.a.key(PASS)
        self.assertTrue(gates.is_approved(self.s, r, "script", key))
        self.s.write(r, "script.json", {"rows": [{"say": "Changed"}]})
        self.assertFalse(gates.is_approved(self.s, r, "script", key))

    def test_wrong_passphrase(self):
        r = self.ready()
        with self.assertRaises(Refused):
            self.approve(r, "wrong horse battery")
        self.assertEqual(self.s.read(r)["stage"], "awaiting_script_approval")

    def test_forged_approval_fails_signature(self):
        r = self.ready()
        fake = {"sha256": self.s.sha(r, "script.json"), "at": "now", "signature": "0" * 64}
        self.s.update(r, lambda s: s["approvals"].update(script=fake))
        self.assertFalse(gates.is_approved(self.s, r, "script", self.a.key(PASS)))

    def test_gap_blocks(self):
        with self.assertRaisesRegex(Refused, "YOU"):
            self.approve(self.ready("[YOU: your reason]"))

    def test_gaps_in_unused_hooks_do_not_block(self):
        r = self.ready()
        extra = {"hooks": [{"line": "[YOU: story]"}], "left_out": [{"what": "[YOU: x]"}]}
        self.s.write(r, "script.json", {"rows": [{"say": "Hi", "motion": "[YOU: prop]"}], "caption": "", **extra})
        self.s.write(r, "factcheck.json", {"script_sha256": self.s.sha(r, "script.json"), "flags": []})
        self.assertEqual(gates.problems(self.s, r), [])

    def test_gaps_on_screen_and_in_caption_block(self):
        r = self.ready()
        self.s.write(r, "script.json", {"rows": [{"say": "Hi", "screen": "[YOU: a]"}], "caption": "[YOU: b]"})
        self.s.write(r, "factcheck.json", {"script_sha256": self.s.sha(r, "script.json"), "flags": []})
        self.assertEqual(len(gates.problems(self.s, r)), 2)

    def test_stale_page_blocks(self):
        with self.assertRaisesRegex(Refused, "changed after you opened"):
            gates.approve(self.s, self.a, self.ready(), "script", PASS, "old")

    def test_stale_fact_check_blocks(self):
        r = self.ready()
        self.s.write(r, "script.json", {"rows": [{"say": "New"}]})
        with self.assertRaisesRegex(Refused, "Check it again"):
            self.approve(r)

    def test_fact_flags_never_block(self):
        r = self.ready(flags=[{"kind": k, "quote": "a", "reason": "b"} for k in ("false", "unsupported")])
        self.assertEqual(self.approve(r)["stage"], "awaiting_footage")

    def test_compliance_flags_block(self):
        for kind in ("investment_advice", "confidential", "compliance"):
            with self.assertRaisesRegex(Refused, "c: d"):
                self.approve(self.ready(flags=[{"kind": kind, "quote": "c", "reason": "d"}]))

    def test_keep_mode_is_word_for_word(self):
        gates.check_verbatim("one two\nthree", {"rows": [{"say": "one two"}, {"say": "three"}]})
        with self.assertRaises(Refused):
            gates.check_verbatim("one two", {"rows": [{"say": "one too"}]})

    def test_agents_get_no_file_or_shell_tools(self):
        for name in agents.AGENTS:
            (Path(self.tmp.name) / f"{name}.schema.json").write_text("{}")
            cmd = agents.command(name, self.tmp.name)
            self.assertIn(cmd[cmd.index("--tools") + 1], ("", "WebSearch,WebFetch"))
            self.assertIn("--strict-mcp-config", cmd)

    def test_ideas_use_the_users_own_topics(self):
        mine = {"formats": {"Vlog": ""}, "topics": {"Baking": "", "Bread": ""}}
        cmd = agents.command("standouts", ROOT / "prompts", {"my_reels": mine})
        fields = json.loads(cmd[cmd.index("--json-schema") + 1])["properties"]["reviews"]["items"]["properties"]
        self.assertEqual((fields["format"]["enum"], fields["topic"]["enum"]), (["Vlog", ""], ["Baking", "Bread", ""]))

    def test_thinking_agents_use_opus_5_6(self):
        for name in ("competitor", "validator", "scriptwriter", "factcheck"):
            self.assertEqual(agents.AGENTS[name][0], "claude-opus-5-6")

    def test_agent_errors_are_not_hidden(self):
        with self.assertRaises(agents.AgentFailed):
            agents.parse("")
        with self.assertRaises(agents.AgentFailed):
            agents.parse(json.dumps({"is_error": True, "subtype": "error_max_budget_usd"}))


if __name__ == "__main__":
    unittest.main()
