import contextlib, http.client, io, json, shutil, tempfile, threading, unittest
from pathlib import Path
from app.pipeline import Pipeline
from app.server import App, make_server
from app.store import Store

ROOT = Path(__file__).parent.parent
PASS = "correct horse battery"


def fake(name, inputs, prompts, on_start):
    row = {"time": "0-4s", "say": "Hello", "screen": "", "motion": "", "sound": ""}
    return ({"hooks": [], "rows": [row], "caption": "Hi", "injection_attempts": []} if name == "scriptwriter"
            else {"claims": [], "flags": [], "injection_attempts": []}), 0


class Server(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for d in ("config", "knowledge"):
            shutil.copytree(ROOT / d, self.root / d)
        (self.root / "web").mkdir()
        (self.root / "web" / "index.html").write_text("t={{TOKEN}}")
        (self.root / ".env").write_text("SECRET")
        self.app = App(self.root, self.root / "auth.json", Pipeline(Store(self.root), self.root, fake))
        self.server = make_server(self.app, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        send = {"X-Token": self.app.token, **{k.replace("_", "-"): v for k, v in headers.items()}}
        c.request(method, path, None if body is None else json.dumps(body), send)
        r = c.getresponse()
        text = r.read().decode()
        c.close()
        return r.status, text

    def test_page_gets_token(self):
        self.assertEqual(self.ask("GET", "/"), (200, "t=" + self.app.token))

    def test_outsiders_are_refused(self):
        self.assertEqual(self.ask("GET", "/api/state", Host="evil.com")[0], 403)
        self.assertEqual(self.ask("GET", "/api/state", Origin="https://evil.com")[0], 403)
        self.assertEqual(self.ask("POST", "/api/setup", {"passphrase": PASS}, X_Token="no")[0], 403)
        self.assertFalse(self.app.auth.is_set())

    def test_big_and_bad_requests(self):
        self.assertEqual(self.ask("POST", "/api/reels", Content_Length="2000000")[0], 413)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.ask("POST", "/api/reels", [1])[0], 400)

    def test_files_outside_web_are_hidden(self):
        for path in ("/../.env", "/%2e%2e/.env", "/.env"):
            status, text = self.ask("GET", path)
            self.assertEqual(status, 404)
            self.assertNotIn("SECRET", text)

    def test_whole_flow_and_passphrase_stays_private(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.ask("POST", "/api/setup", {"passphrase": PASS})[0], 200)
            _, text = self.ask("POST", "/api/reels", {"source": "own", "mode": "keep", "raw": "Hello"})
            reel = json.loads(text)["id"]
            while self.app.pipeline.running():
                pass
            _, seen = self.ask("GET", f"/api/reels/{reel}")
            sha = json.loads(seen)["sha"]["script"]
            body = {"gate": "script", "passphrase": "wrong wrong wrong", "seen_sha": sha}
            status, text = self.ask("POST", f"/api/reels/{reel}/approve", body)
            self.assertEqual((status, json.loads(text)["error"]), (409, "That passphrase is not right."))
            status, text = self.ask("POST", f"/api/reels/{reel}/approve", {**body, "passphrase": PASS})
            self.assertEqual(status, 200, text)
        _, after = self.ask("GET", f"/api/reels/{reel}")
        self.assertTrue(json.loads(after)["script_approved"])
        saved = "".join(p.read_text(errors="ignore") for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(PASS, saved + err.getvalue() + after)

    def test_five_wrong_tries_wait(self):
        self.ask("POST", "/api/setup", {"passphrase": PASS})
        body = {"gate": "script", "passphrase": "wrong wrong wrong", "seen_sha": ""}
        for _ in range(5):
            self.ask("POST", "/api/reels/2026-01-01-x/approve", body)
        _, text = self.ask("POST", "/api/reels/2026-01-01-x/approve", {**body, "passphrase": PASS})
        self.assertIn("Wait 30 seconds", text)

    def test_giveaway_needs_the_passphrase(self):
        self.ask("POST", "/api/setup", {"passphrase": PASS})
        form = {"do": "save", "keyword": "TERM", "post": "1", "replies": ["a"], "dm1": "a", "follow_button": "f", "button": "b", "dm2": "c",
                "link": "https://a.bc/d", "link_title": "e"}
        _, text = self.ask("POST", "/api/giveaways", form)
        body = {"do": "live", "id": json.loads(text)["id"], "seen_sha": "", "passphrase": "wrong wrong wrong"}
        status, text = self.ask("POST", "/api/giveaways", body)
        self.assertEqual((status, json.loads(text)["error"]), (409, "That passphrase is not right."))
        self.assertEqual(self.app.gifts.view()["giveaways"][0]["status"], "draft")

    def test_unknown_reel_and_action(self):
        self.assertEqual(self.ask("GET", "/api/reels/2026-01-01-none")[0], 409)
        self.assertEqual(self.ask("POST", "/api/reels/2026-01-01-none/dance", {})[0], 404)

    def test_facts_and_competitors(self):
        f = self.app.load("knowledge/facts.json")[0]["text"]
        _, text = self.ask("POST", "/api/facts", {"do": "confirm", "old": f, "text": "Fixed", "limits": ""})
        self.assertEqual(json.loads(text)[0], {"text": "Fixed", "limits": "", "confirmed": True})
        self.assertEqual(self.ask("POST", "/api/competitors", {"do": "add", "username": "@New.page"})[0], 200)
        reel = {"do": "add", "account": "new.page", "url": "https://www.instagram.com/reel/abc/?x=1",
                "views": "2,50,000", "about": "Hook"}
        _, text = self.ask("POST", "/api/competitor-reels", reel)
        self.assertEqual(json.loads(text)["reels"][0]["views"], 250000)
        for bad in ({"url": "javascript:alert(1)"}, {"url": "https://evil.com/instagram.com"}, {"views": "lots"}):
            self.assertEqual(self.ask("POST", "/api/competitor-reels", {**reel, **bad})[0], 409)


if __name__ == "__main__":
    unittest.main()
