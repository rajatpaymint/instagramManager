import tempfile, unittest
from app.cloud import NoAnswer
from app.giveaways import Giveaways
from app.store import Refused
from tests import test_giveaways as base


class FakeCloud:
    """Remembers what it was told. The real worker is tested by cloud/test.mjs."""
    def __init__(self):
        self.on, self.rows, self.people, self.calls, self.fail, self.busy = True, {}, [], [], {}, 0

    def ready(self):
        return self.on

    def call(self, action, **b):
        self.calls.append(action)
        if action in self.fail:
            raise self.fail[action]
        if action in ("move", "live"):
            self.rows[b["g"]["id"]] = {k: b["g"][k] for k in ("sha", "status")} | {"why": ""}
            if action == "move":
                self.people = [{"giveaway": b["g"]["id"], **p} for p in b["people"]]
        if action == "stop":
            self.busy -= 1
            return {"known": True, "busy": self.busy >= 0, "people": self.people}
        if action == "state":
            return {"now": 1, "checked": None, "problem": "", "giveaways": self.rows, "people": self.people}
        return {}


class Moving(unittest.TestCase):
    get, send, comment, says, go = base.Flow.get, base.Flow.send, base.Flow.comment, base.Flow.says, base.Flow.go

    def setUp(self):
        base.Flow.setUp(self)
        self.g = Giveaways(self.g.s, self.get, self.send, FakeCloud())
        self.cloud = self.g.cloud

    def card(self):
        return self.g.view()["giveaways"][0]

    def on_mac(self):
        self.cloud.on = False
        id = self.go()
        self.cloud.on = True
        self.comment(1)
        self.g.check()
        return id

    def test_move_takes_progress_and_silences_this_mac(self):
        id = self.on_mac()
        self.g.to_cloud(id)
        self.assertEqual([(p["who"], p["state"]) for p in self.cloud.people], [("p1", "sent")])
        sent = len(self.sent)
        self.comment(2)
        self.says("p1", "Send it")
        self.g.check()
        self.assertEqual((len(self.sent), self.card()["place"], self.card()["status"]), (sent, "cloud", "live"))
        with self.assertRaises(Refused):
            self.g.to_cloud(id)

    def test_unclear_move_messages_nobody_until_repeated(self):
        id = self.on_mac()
        self.cloud.fail["move"] = NoAnswer("x")
        with self.assertRaises(Refused):
            self.g.to_cloud(id)
        sent, move = len(self.sent), self.g.read()[id]["move"]
        self.comment(2)
        self.g.check()
        self.assertEqual((len(self.sent), self.card()["moving"]), (sent, True))
        for change in (lambda: self.g.save({**base.FORM, "id": id}), lambda: self.g.go_live(id, self.card()["sha"])):
            with self.assertRaises(Refused):
                change()
        self.cloud.fail.clear()
        seen, call = [], self.cloud.call
        self.cloud.call = lambda action, **b: (seen.append(b.get("move")), call(action, **b))[1]
        self.g.to_cloud(id)
        self.assertEqual((seen[0], self.card()["moving"]), (move, False))

    def test_coming_back_brings_progress_and_waits_for_the_last_message(self):
        id = self.on_mac()
        self.g.to_cloud(id)
        self.cloud.people[0]["state"] = "delivered"
        self.cloud.people.append({"giveaway": id, "comment": "c2", "who": "p2", "name": "u2", "at": self.cloud.people[0]["at"], "dm_at": None, "person": None, "state": "unsure", "why": ""})
        self.cloud.busy = 1
        self.g.to_mac(id)
        sent = len(self.sent)
        self.comment(2)
        self.comment(3)
        self.g.check()
        self.assertEqual({p["name"]: p["state"] for p in self.card()["people"]}, {"u1": "delivered", "u2": "unsure", "u3": "sent"})
        self.assertEqual(len(self.sent), sent + 2)  # one DM and one public reply, for u3 only

    def test_unreachable_cloud_needs_force_to_come_back(self):
        id = self.on_mac()
        self.g.to_cloud(id)
        self.cloud.fail = dict.fromkeys(("stop", "state", "pause", "remove"), NoAnswer("x"))
        for change in (self.g.to_mac, self.g.pause):
            with self.assertRaises(Refused):
                change(id)
        self.assertEqual((self.card()["place"], self.card()["status"]), ("cloud", "live"))
        self.assertIn("could not be read", self.g.view()["cloud"]["problem"])
        self.g.to_mac(id, force=True)
        self.assertEqual(self.card()["place"], "mac")

    def test_page_follows_cloudflare(self):
        id = self.go()
        self.assertEqual((self.card()["place"], self.cloud.calls[-1]), ("cloud", "state"))
        self.cloud.rows[id].update(status="paused", why="refused")
        self.assertEqual((self.card()["status"], self.card()["why"]), ("paused", "refused"))
        self.g.go_live(id, self.card()["sha"])
        self.cloud.rows.clear()
        self.assertEqual(self.card()["status"], "paused")

    def test_versions_wait_for_an_updated_cloudflare(self):
        self.cloud.fail["versions"] = Refused("old sender")
        with self.assertRaisesRegex(Refused, "cloud-setup.command"):
            self.go(keyword="investor1, investor 1")
        self.assertEqual((self.card()["status"], "live" in self.cloud.calls), ("draft", False))
        id = self.card()["id"]
        self.g.to_mac(id)
        self.g.go_live(id, self.card()["sha"])
        with self.assertRaisesRegex(Refused, "cloud-setup.command"):
            self.g.to_cloud(id)
        self.assertEqual((self.card()["place"], self.card()["moving"]), ("mac", False))
        self.cloud.fail.clear()
        self.g.to_cloud(id)
        self.assertEqual(self.card()["place"], "cloud")

    def test_follow_check_waits_for_an_updated_cloudflare(self):
        with self.assertRaisesRegex(Refused, "cloud-setup.command"):  # it understands versions, not follow checks
            self.go(skip=True)
        self.assertEqual(self.card()["status"], "draft")
        call, seen = self.cloud.call, []
        self.cloud.call = lambda action, **b: {"skip": True} if action == "versions" else (seen.append(b), call(action, **b))[1]
        self.g.go_live(self.card()["id"], self.card()["sha"])
        self.assertEqual((self.card()["status"], [b for b in seen if "g" in b][-1]["g"]["words"]["skip"]), ("live", True))

    def test_one_word_works_with_the_older_cloudflare(self):
        self.cloud.fail["versions"] = Refused("old sender")
        self.go()
        self.assertEqual(self.card()["status"], "live")

    def test_refused_go_live_is_not_shown_as_live(self):
        self.cloud.fail["live"] = Refused("no")
        with self.assertRaises(Refused):
            self.go()
        self.assertEqual(self.card()["status"], "paused")


if __name__ == "__main__":
    unittest.main()
