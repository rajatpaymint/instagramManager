"""Stops private details from being published. Runs before every push, once this is done:

    git config core.hooksPath tools/hooks

Put the words that must never be published in my/private_terms.txt, one on each line. It never prints what it found.
"""
import re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = re.compile(r"(^|/)\.env$|^(my|logs|reels)/")
KINDS = {
    "key": re.compile(r"EAA[A-Za-z0-9]{30,}|\bIG[A-Za-z0-9_-]{50,}|\bsk-[A-Za-z0-9_-]{30,}|AIza[A-Za-z0-9_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}"
                      r"|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY"),
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    "home folder": re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/"),
    "account ID": re.compile(r"(?<![0-9A-Za-z])\d{15,20}(?![0-9A-Za-z])"),
    "Cloudflare address": re.compile(r"[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev"),
}
ALLOWED = {"noreply@anthropic.com"}
FINGERPRINT = re.compile(r"sha512-[A-Za-z0-9+/]+=*")  # npm writes these, and they can look like keys


class Stop(Exception):
    """The check could not run, so nothing may be published."""


def git(root, *args, given=None):
    got = subprocess.run(["git", *args], cwd=root, input=given, capture_output=True)
    if got.returncode:
        raise Stop(f"Git could not run {args[0]}.")
    return got.stdout


def private_terms(root):
    path = Path(root) / "my/private_terms.txt"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    words = [l.strip() for l in lines if l.strip() and not l.startswith("#")]
    if not words:
        raise Stop("my/private_terms.txt is missing or empty. List your name, handle and account ID there, one on each line.")
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I)


def look(text, where, kinds):
    return [f"{where}:{n}: {kind}" for n, line in enumerate(text.splitlines(), 1) for kind, pattern in kinds.items()
            if any(m.group() not in ALLOWED for m in pattern.finditer(FINGERPRINT.sub("", line)))]


def check(root, commits):
    """Reads every object that would be new on GitHub, including files a later commit removed."""
    kinds, out = {**KINDS, "private term": private_terms(root)}, []
    new = [*commits, "--not", "--remotes"]
    # Names come from each commit, because Git lists two files with the same contents only once.
    paths = {p for c in git(root, "rev-list", *new).decode().split()
             for p in git(root, "ls-tree", "-r", "-z", "--name-only", c).decode(errors="replace").split("\0") if p}
    for path in paths:
        if PRIVATE.search(path):
            out.append(f"{path}: private file")
        out += [f"a file name: {g.rpartition(': ')[2]}" for g in look(path, "name", kinds)]
    for line in git(root, "rev-list", "--objects", *new).decode(errors="replace").splitlines():
        id, _, path = line.partition(" ")
        kind = git(root, "cat-file", "-t", id).decode().strip()
        if kind == "tree":
            continue
        data = git(root, "cat-file", kind, id)
        if b"\0" in data:
            if not path.endswith(".woff2"):
                out.append(f"{path}: cannot be read as text, so check it by hand")
            continue
        out += look(data.decode(errors="replace"), path or f"{kind} {id[:8]}", kinds)
    return sorted(set(out))


def main():
    pushed = [l.split()[1] for l in sys.stdin.read().splitlines() if l.strip()] if "--hook" in sys.argv else ["HEAD"]
    commits = [c for c in pushed if set(c) != {"0"}]  # zeros mean a branch is being deleted
    try:
        found = check(ROOT, commits) if commits else []
    except Exception as e:
        sys.exit(f"Not published. The private details check could not run: {e}")
    if found:
        sys.exit("Not published. Private details were found:\n  " + "\n  ".join(found))
    print("No private details found.")


if __name__ == "__main__":
    main()
