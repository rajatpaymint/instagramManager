"""The creator's passphrase. Approvals are signed with a key that is never stored."""
import hashlib, hmac, json, os, secrets
from pathlib import Path
from app.store import Refused


class Auth:
    def __init__(self, path):
        self.path = Path(path)

    def _keys(self, passphrase, salt):
        raw = hashlib.scrypt(passphrase.encode(), salt=salt, n=2**15, r=8, p=1,
                             maxmem=64 * 1024 * 1024, dklen=64)
        return raw[:32], raw[32:]

    def is_set(self):
        return self.path.exists()

    def setup(self, passphrase):
        if self.is_set():
            raise Refused("A passphrase already exists.")
        if len(passphrase) < 10:
            raise Refused("Use at least 10 characters.")
        salt = secrets.token_bytes(16)
        check, _ = self._keys(passphrase, salt)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"salt": salt.hex(), "check": check.hex()}, f)

    def key(self, passphrase):
        if not self.is_set():
            raise Refused("Set your passphrase first.")
        saved = json.loads(self.path.read_text())
        check, key = self._keys(passphrase, bytes.fromhex(saved["salt"]))
        if not hmac.compare_digest(check.hex(), saved["check"]):
            raise Refused("That passphrase is not right.")
        return key


def sign(key, reel_id, gate, sha, at):
    return hmac.new(key, "\n".join((reel_id, gate, sha, at)).encode(), "sha256").hexdigest()
