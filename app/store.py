"""Reel state on disk. The only module that writes status.json."""
import hashlib, json, os, re, threading
from datetime import datetime
from pathlib import Path

MOVES = {
    "researching": {"scoring"},
    "scoring": {"awaiting_topic_approval"},
    "awaiting_topic_approval": {"scripting", "researching", "rejected"},
    "scripting": {"fact_checking"},
    "fact_checking": {"awaiting_script_approval", "scripting"},
    "awaiting_script_approval": {"awaiting_footage", "scripting", "fact_checking", "rejected"},
    "awaiting_footage": {"awaiting_script_approval", "scripting"},
    "rejected": set(),
}
for _stage in MOVES:
    if _stage != "rejected":
        MOVES[_stage].add("rejected")
ID = re.compile(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]{1,60}")


class Refused(Exception):
    """A rule stopped this action. The message is shown to the creator."""


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, root):
        self.reels = Path(root) / "reels"
        self.reels.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def path(self, reel_id, name=""):
        if not ID.fullmatch(reel_id):
            raise Refused("That reel ID is not valid.")
        return self.reels / reel_id / name

    def write(self, reel_id, name, data):
        target = self.path(reel_id, name)
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)

    def read(self, reel_id, name="status.json"):
        try:
            return json.loads(self.path(reel_id, name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise Refused(f"{name} does not exist for this reel.")

    def sha(self, reel_id, name):
        return hashlib.sha256(self.path(reel_id, name).read_bytes()).hexdigest()

    def create(self, slug, source="agents", mode="idea", raw=""):
        if source not in ("agents", "own") or mode not in ("idea", "shape", "keep"):
            raise Refused("Unknown way to start a reel.")
        if source == "own" and not raw.strip():
            raise Refused("Write your idea first.")
        slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")[:40].strip("-") or "reel"
        with self.lock:
            base, n = f"{now()[:10]}-{slug}", 1
            reel_id = base
            while self.path(reel_id).exists():
                n += 1
                reel_id = f"{base}-{n}"
            self.path(reel_id).mkdir()
            if source == "own":
                self.write(reel_id, "input.md", raw)
            self.write(reel_id, "status.json", {
                "id": reel_id, "source": source, "mode": mode,
                "stage": "scripting" if source == "own" else "researching",
                "created_at": now(), "updated_at": now(), "target_seconds": 35,
                "revisions": {"script": 0}, "approvals": {}, "blocked": None, "errors": []})
        return reel_id

    def update(self, reel_id, change):
        with self.lock:
            status = self.read(reel_id)
            change(status)
            status["updated_at"] = now()
            self.write(reel_id, "status.json", status)
            return status

    def move(self, reel_id, to):
        def change(status):
            if to not in MOVES[status["stage"]]:
                raise Refused(f"A reel cannot go from {status['stage']} to {to}.")
            status["stage"], status["blocked"] = to, None
        return self.update(reel_id, change)

    def block(self, reel_id, reason):
        """Keep the stage so Retry continues from the same step."""
        return self.update(reel_id, lambda s: s.update(blocked=reason))
