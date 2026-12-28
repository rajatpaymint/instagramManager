import subprocess, tempfile, unittest
from pathlib import Path
from tools.check_public import Stop, check

SAFE = "1+x@users.noreply.github.com"


class CheckPublic(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.put("my/private_terms.txt", "# one on each line\nSecretname\n")
        self.put(".gitignore", "my/\n")
        self.commit("README.md", "hello from secretnamed")  # a longer word is a different word

    def git(self, *a, email=SAFE):
        subprocess.run(["git", "-c", "user.name=x", "-c", f"user.email={email}", "-c", "core.hooksPath=/dev/null", *a],
                       cwd=self.root, check=True, capture_output=True)

    def put(self, name, text):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    def commit(self, name, text, message="m", **kw):
        self.put(name, text)
        self.git("add", "-f", name, **kw)
        self.git("commit", "-q", "-m", message, **kw)

    def found(self):
        return check(self.root, ["HEAD"])

    def test_clean_repo_passes(self):
        self.assertEqual(self.found(), [])

    def test_each_kind_is_caught_and_never_repeated(self):
        for text in ("EAA" + "b" * 40, "gh" + "p_" + "c" * 36, "sk-" + "d" * 40, "me@" + "mail.com", "/Us" + "ers/me/x",
                     "1" * 17, "by SECRETNAME", "https://a.b." + "workers.dev"):
            with self.subTest(text[:6]):
                self.commit("a.txt", "fine\n" + text)
                got = self.found()
                self.assertTrue(any("a.txt:2" in g for g in got), got)
                self.assertNotIn(text, "\n".join(got))

    def test_package_fingerprints_are_not_keys(self):
        print_ = "sha512-ab+IG" + "x" * 60 + "=="
        self.commit("lock.json", f'"integrity": "{print_}"')
        self.assertEqual(self.found(), [])
        self.commit("lock.json", f'"integrity": "{print_}", "k": "IG{"y" * 60}"')
        self.assertEqual(len(self.found()), 1)

    def test_removed_later_is_still_caught(self):
        self.commit("a.txt", "Secretname")
        self.commit("a.txt", "clean now")
        self.assertTrue(self.found())

    def test_authors_messages_and_names_of_files(self):
        self.commit("a.txt", "x", email="me@" + "mail.com")
        self.assertIn("email address", " ".join(self.found()))
        self.commit("b.txt", "x", message="for Secretname")
        self.commit("secretname.txt", "x")
        self.assertGreaterEqual(sum("private term" in g for g in self.found()), 2)

    def test_private_files_and_unreadable_ones(self):
        for name in (".env", "my/config/page.json", "logs/a.json", "reels/a/script.md"):
            self.commit(name, "x")
        self.commit("photo.jpg", b"\0\1\2")
        self.assertEqual(len(self.found()), 5)

    def test_no_list_means_no_upload(self):
        for text in (None, "", "# nothing\n"):
            (self.root / "my/private_terms.txt").unlink(missing_ok=True)
            if text is not None:
                self.put("my/private_terms.txt", text)
            with self.assertRaises(Stop):
                self.found()


if __name__ == "__main__":
    unittest.main()
