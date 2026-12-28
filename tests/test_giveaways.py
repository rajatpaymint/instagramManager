import json, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from app import files
from app.giveaways import NEED, Giveaways, Unsure, plain, wants
from app.sources import SourceError
from app.store import Refused

NOW = datetime.now().astimezone()
FORM = {"keyword": "TERM", "post": "reel", "replies": ["one", "two"], "dm1": "Hi", "follow_button": "Follow me", "button": "Send it", "dm2": "Here",
        "link": "https://drive.google.com/x", "link_title": "Get it"}


class FakeSources:
    def __init__(self, root):
        self.root = root

    def config(self):
        return {"instagram_user_id": "me", "graph_version": "v1"}

    def keys(self):
        return {"META_ACCESS_TOKEN": "user-key"}


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.follows = {}  # what Meta says about each person. Anyone else gets an error
        self.have, self.comments, self.chats, self.sent, self.fail = set(NEED), [], [], [], None
        (Path(tmp.name) / "config").mkdir()
        (Path(tmp.name) / "config/page.json").write_text('{"handle": "@sample"}')
        files.save(Path(tmp.name), "config/page.json", {"handle": "@me", "instagram_user_id": "me"})
        self.g = Giveaways(FakeSources(Path(tmp.name)), self.get, self.send)

    def get(self, url, token):
        who = urlsplit(url).path.removeprefix("/v1/")
        if who in self.follows:
            if isinstance(self.follows[who], Exception):
                raise self.follows[who]
            return json.dumps(self.follows[who])
        return json.dumps({
            "me/permissions": {"data": [{"permission": p, "status": "granted"} for p in self.have]},
            "me/accounts": {"data": [{"id": "page", "access_token": "page-key", "instagram_business_account": {"id": "me"}}]},
            "reel/comments": {"data": self.comments}, "page/conversations": {"data": self.chats}}[urlsplit(url).path.removeprefix("/v1/")])

    def send(self, url, token, body):
        if self.fail:
            raise self.fail
        self.sent.append((urlsplit(url).path.removeprefix("/v1/"), body))
        return {"recipient_id": body.get("recipient", {}).get("comment_id", "").replace("c", "p")}

    def comment(self, n, text="Term!", after=60, who=None):
        self.comments.insert(0, {"id": f"c{n}", "text": text, "username": f"u{n}", "from": {"id": who or f"p{n}"},
                                 "timestamp": (NOW + timedelta(seconds=after)).isoformat()})

    def says(self, person, text, at=None):
        at = (at or datetime.now().astimezone()).isoformat()
        self.chats.append({"updated_time": at, "messages": {"data": [{"created_time": at, "from": {"id": person}, "message": text}]}})

    def go(self, **change):
        id = self.g.save({**FORM, **change})
        self.g.go_live(id, self.g.view()["giveaways"][0]["sha"])
        return id

    def states(self):
        return {p["name"]: p["state"] for p in self.g.view()["giveaways"][0]["people"]}

    def test_keyword_is_a_short_request(self):
        self.assertTrue(wants("term \U0001F64F", "TERM") and wants("Term sheet please", "TERM"))
        self.assertFalse(wants("terms", "TERM") or wants("this will hurt you in the long term", "TERM"))

    def test_any_version_of_the_keyword_counts(self):
        both = "investor1, investor 1"
        for text in ("Investor1", "INVESTOR 1 please", "investor  1!"):
            self.assertTrue(wants(text, both), text)
        for text in ("investor", "1 investor", "investor 10", "investor and 1", "investor 1 is what I would like"):
            self.assertFalse(wants(text, both), text)

    def test_versions_are_tidied(self):
        self.g.save({**FORM, "keyword": " Investor1 ,investor   1,, INVESTOR1 "})
        self.assertEqual(self.g.view()["giveaways"][0]["keyword"], "Investor1, investor 1")

    def test_someone_using_two_versions_is_messaged_once(self):
        self.go(keyword="investor1, investor 1")
        self.comment(1, "investor1", who="p1")
        self.comment(2, "investor 1", who="p1")
        self.g.check()
        self.assertEqual(sum("comment_id" in b.get("recipient", {}) for _, b in self.sent), 1)

    def test_adding_a_version_reaches_people_who_already_commented_it(self):
        id = self.go(keyword="investor1")
        self.comment(1, "investor 1")
        self.g.check()
        self.assertEqual(self.sent, [])
        since = self.g.read()[id]["since"]
        self.g.pause(id)
        self.g.save({**FORM, "id": id, "keyword": "investor1, investor 1"})
        self.assertEqual(self.g.read()[id]["since"], since)
        self.g.go_live(id, self.g.view()["giveaways"][0]["sha"])
        self.g.check()
        self.assertEqual(self.states(), {"u1": "sent"})
        self.g.pause(id)
        self.g.save({**FORM, "id": id, "keyword": "other"})
        self.assertIsNone(self.g.read()[id]["since"])

    def test_two_live_giveaways_cannot_answer_the_same_comment(self):
        self.go(keyword="investor1, investor 1")
        for keyword in ("INVESTOR1", "investor", "deck, investor 1"):
            with self.assertRaisesRegex(Refused, "Another live"):
                self.go(keyword=keyword)

    def dms(self):
        return {b["recipient"]["comment_id"]: b["message"]["attachment"]["payload"]["text"] for _, b in self.sent if "comment_id" in b.get("recipient", {})}

    def test_known_followers_get_the_giveaway_at_once(self):
        self.go(skip=True)
        self.follows["p1"] = {"is_user_follow_business": True, "id": "p1"}
        self.comment(1)
        self.g.check()
        self.says("p1", "Send it")
        self.g.check()
        self.assertEqual((self.dms(), len(self.sent), self.states()), ({"c1": "Here"}, 2, {"u1": "skipped"}))
        card = self.g.view()["giveaways"][0]
        self.assertEqual([card[k] for k in ("asked", "sent", "tapped", "delivered")], [1, 1, 0, 1])

    def test_anything_but_a_clear_yes_counts_as_not_following(self):
        self.go(skip=True)
        answers = [{"is_user_follow_business": False}, {"id": "p2"}, {"is_user_follow_business": "true"}, [], None,
                   SourceError("User consent is required to access the user profile."), TimeoutError("no answer"), OSError("gone")]
        for n, a in enumerate(answers):
            self.follows[f"p{n}"] = a
            self.comment(n)
        self.g.check()
        self.g.check()
        self.assertEqual(self.dms(), {f"c{n}": "Hi" for n in range(len(answers))})
        self.assertEqual((set(self.states().values()), self.g.problem), ({"sent"}, ""))

    def test_follow_check_is_off_unless_approved(self):
        id = self.go()
        self.follows["p1"] = {"is_user_follow_business": True}
        self.comment(1)
        self.g.check()
        self.assertEqual(self.dms(), {"c1": "Hi"})
        before = self.g.view()["giveaways"][0]["sha"]
        self.g.write(lambda d: d[id].update(skip=True))  # changed without approval
        self.comment(2)
        self.g.check()
        self.assertEqual(list(self.dms()), ["c1"])
        self.assertNotEqual(self.g.view()["giveaways"][0]["sha"], before)

    def test_giveaways_saved_before_the_follow_check_stay_approved(self):
        id = self.go()
        self.g.write(lambda d: d[id].pop("skip", None))
        self.comment(1)
        self.g.check()
        self.assertEqual((self.dms(), self.g.view()["giveaways"][0]["skip"]), ({"c1": "Hi"}, False))

    def test_nothing_is_sent_before_approval_or_after_pause(self):
        id = self.g.save(FORM)
        self.comment(1)
        self.g.check()
        self.assertEqual(self.sent, [])
        self.g.go_live(id, self.g.view()["giveaways"][0]["sha"])
        self.g.pause(id)
        self.g.check()
        self.assertEqual(self.sent, [])

    def test_changed_words_need_approval_again(self):
        id = self.go()
        with self.assertRaisesRegex(Refused, "Pause it"):
            self.g.save({**FORM, "id": id})
        self.g.write(lambda d: d[id].update(dm1="Changed in secret"))
        self.comment(1)
        self.g.check()
        self.assertEqual(self.sent, [])
        self.g.pause(id)
        with self.assertRaisesRegex(Refused, "words changed"):
            self.g.go_live(id, "old")

    def test_full_flow_messages_each_person_once(self):
        self.go()
        self.comment(0, after=-3600)
        self.comment(1)
        self.comment(2, "nice reel")
        self.comment(3, who="me")
        self.comment(4, who="p1")
        for _ in range(3):
            self.g.check()
        self.assertEqual([p for p, _ in self.sent], ["page/messages", "c1/replies"])
        buttons = self.sent[0][1]["message"]["attachment"]["payload"]["buttons"]
        self.assertEqual([(b["title"], b.get("url")) for b in buttons], [("Follow me", "https://www.instagram.com/me/"), ("Send it", None)])
        self.says("p1", "what is this?")
        self.says("p1", "Follow me")
        self.g.check()
        self.assertEqual(len(self.sent), 2)
        self.says("p1", "Send it")
        for _ in range(3):
            self.g.check()
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.sent[2][1]["recipient"], {"id": "p1"})
        self.assertIn(FORM["link"], json.dumps(self.sent[2][1]))
        self.assertEqual(self.states(), {"u1": "delivered"})
        self.assertNotIn("-key", self.g.path.read_text())

    def test_second_message_without_a_link(self):
        self.go(link="", link_title="")
        self.comment(1)
        self.g.check()
        self.says("p1", "Send it")
        self.g.check()
        self.assertEqual(self.sent[2][1], {"recipient": {"id": "p1"}, "message": {"text": "Here"}})
        self.assertEqual(self.states(), {"u1": "delivered"})

    def test_unclear_answer_is_never_sent_twice(self):
        self.go()
        self.comment(1)
        self.fail = Unsure("timeout")
        self.g.check()
        self.fail = None
        self.g.check()
        self.assertEqual((self.sent, self.states()), ([], {"u1": "unsure"}))

    def test_three_refusals_pause_it(self):
        self.go()
        for n in range(1, 6):
            self.comment(n, after=60 + n)
        self.fail = SourceError("error 403. no")
        self.g.check()
        g = self.g.view()["giveaways"][0]
        self.assertEqual((g["status"], g["asked"]), ("paused", 3))
        self.assertIn("3 messages in a row", g["why"])

    def test_late_tap_is_not_answered(self):
        id = self.go()
        self.comment(1)
        self.g.check()
        self.g.write(lambda d: d[id]["people"]["c1"].update(dm_at=(NOW - timedelta(days=2)).isoformat()))
        self.says("p1", "send it!", NOW - timedelta(hours=30))
        self.g.check()
        self.assertEqual((len(self.sent), self.states()), (2, {"u1": "late"}))

    def test_few_at_a_time(self):
        self.go()
        for n in range(1, 13):
            self.comment(n, after=60 + n)
        self.g.check()
        self.assertEqual(len(self.sent), 16)
        self.g.check()
        self.assertEqual(len(self.sent), 24)

    def test_typed_button_words_match(self):
        self.assertEqual({plain(t) for t in ("I'm following \u2705", "I\u2019m Following", "im following!")}, {"im following"})

    def test_default_follow_message(self):
        id = self.g.save(FORM)
        self.assertIn("follow", self.g.view()["follow"]["dm1"])
        self.g.follow({"dm1": "New default", "follow_button": "F", "button": "Tap", "do": "follow"})
        self.assertEqual(self.g.view()["follow"], {"dm1": "New default", "follow_button": "F", "button": "Tap"})
        self.assertEqual(self.g.read()[id]["dm1"], "Hi")
        with self.assertRaises(Refused):
            self.g.follow({"dm1": "", "follow_button": "F", "button": "Tap"})

    def test_bad_forms_and_missing_permissions(self):
        for bad in ({"keyword": "no-dashes"}, {"keyword": ","}, {"keyword": "ok, x"}, {"keyword": "a b c d e f"}, {"keyword": "aa,bb,cc,dd,ee,ff"}, {"button": "x" * 21}, {"button": "follow me!"}, {"link": "http://a.b/c"}, {"link": "javascript:x"}):
            with self.assertRaises(Refused):
                self.g.save({**FORM, **bad})
        for half in ({"link": ""}, {"link_title": ""}):
            id = self.g.save({**FORM, **half})
            with self.assertRaisesRegex(Refused, "leave both empty"):
                self.g.go_live(id, "")
        self.have.remove("pages_messaging")
        with self.assertRaisesRegex(Refused, "pages_messaging"):
            self.go()
