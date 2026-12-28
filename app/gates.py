"""Rules that must pass before the creator can approve."""
import hmac, re
from app.auth import sign
from app.store import Refused, now

GATES = {"topic": ("topic.json", "awaiting_topic_approval", "scripting"),
         "script": ("script.json", "awaiting_script_approval", "awaiting_footage")}
MUST_FIX = {"investment_advice", "confidential", "compliance"}
# "false" and "unsupported" are notes. The creator often knows things that are not public.
GAP = re.compile(r"\[YOU\b[^\]]*\]?", re.I)


def spoken(script):
    return " ".join(" ".join(row["say"] for row in script["rows"]).split())


def check_verbatim(raw, script):
    if spoken(script) != " ".join(raw.split()):
        raise Refused("The agent changed your words, so its version was not used.")


def problems(store, reel_id):
    """Everything stopping script approval, in plain words."""
    script = store.read(reel_id, "script.json")
    # Only what viewers get, and what the creator can edit. Unused hooks do not count.
    used = [row.get(k, "") for row in script["rows"] for k in ("say", "screen")] + [script.get("caption", "")]
    out = [f"Fill this gap: {g}" for text in used for g in GAP.findall(text)]
    check = store.read(reel_id, "factcheck.json")
    if check["script_sha256"] != store.sha(reel_id, "script.json"):
        return out + ["The script changed after its fact check. Check it again."]
    return out + [f"{f['quote']}: {f['reason']}" for f in check["flags"] if f["kind"] in MUST_FIX]


def approve(store, auth, reel_id, gate, passphrase, seen_sha):
    if gate not in GATES:
        raise Refused("Unknown approval.")
    name, stage, after = GATES[gate]
    key = auth.key(passphrase)
    with store.lock:
        if store.read(reel_id)["stage"] != stage:
            raise Refused("This reel is not waiting for that approval.")
        sha = store.sha(reel_id, name)
        if sha != seen_sha:
            raise Refused("This changed after you opened it. Read it again.")
        if gate == "script" and (left := problems(store, reel_id)):
            raise Refused(" ".join(left))
        at = now()
        record = {"sha256": sha, "at": at, "signature": sign(key, reel_id, gate, sha, at)}
        store.update(reel_id, lambda s: s["approvals"].update({gate: record}))
        return store.move(reel_id, after)


def is_approved(store, reel_id, gate, key=None):
    """Hash check always. Signature check too whenever the key is available."""
    record = store.read(reel_id)["approvals"].get(gate)
    if not record or record["sha256"] != store.sha(reel_id, GATES[gate][0]):
        return False
    if key is None:
        return True
    good = sign(key, reel_id, gate, record["sha256"], record["at"])
    return hmac.compare_digest(good, record["signature"])
