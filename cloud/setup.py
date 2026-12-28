"""Run by the creator through cloud-setup.command. Puts the giveaway sender on the creator's own Cloudflare account.

Safe to run again, for example after changing the Instagram key. It never prints a key, and it starts no giveaway.
"""
import json, os, secrets, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from app import files
from app.cloud import Cloud, NoAnswer
from app.sources import Sources
from app.store import Refused

NAME = "reel-engine-giveaways"
ENV = {**os.environ, "WRANGLER_SEND_METRICS": "false", "CLOUDFLARE_LOAD_DEV_VARS_FROM_DOT_ENV": "false"}


def stop(text):
    sys.exit("\n" + text)


def wrangler(*args, show=False, given=None, **env):
    """`show` lets Wrangler talk to the creator directly, for logging in and for questions."""
    got = subprocess.run([str(HERE / "node_modules/.bin/wrangler"), *args], cwd=HERE, env={**ENV, **env}, text=True,
                         input=given, stdout=None if show else subprocess.PIPE, stderr=None if show else subprocess.STDOUT)
    return got.returncode == 0, "" if show else got.stdout


def parsed(text, opening):
    """Wrangler can print a notice before its JSON."""
    return json.loads(text[text.index(opening):])


def account():
    ok, text = wrangler("whoami", "--json")
    if not ok:
        print("Your browser will open. Log in to Cloudflare and approve Wrangler there.")
        if not wrangler("login", show=True)[0]:
            stop("You are not logged in to Cloudflare. Nothing was put online.")
        ok, text = wrangler("whoami", "--json")
    accounts = parsed(text, "{").get("accounts", []) if ok else []
    if not accounts:
        stop("Wrangler could not read your Cloudflare account. Nothing was put online.")
    if len(accounts) == 1:
        return accounts[0]["id"]
    for n, a in enumerate(accounts, 1):
        print(f"  {n}. {a['name']}")
    pick = input("Which account should run the giveaways? Type its number: ").strip()
    if not pick.isdecimal() or not 1 <= int(pick) <= len(accounts):
        stop("That is not one of the numbers. Nothing was put online.")
    return accounts[int(pick) - 1]["id"]


def database(who):
    for new in (False, True):
        if new:
            ok, text = wrangler("d1", "create", NAME, CLOUDFLARE_ACCOUNT_ID=who)
            if not ok:
                stop("The database could not be made:\n" + text)
        ok, text = wrangler("d1", "list", "--json", CLOUDFLARE_ACCOUNT_ID=who)
        if not ok:
            stop("Your Cloudflare databases could not be read:\n" + text)
        for d in parsed(text, "["):
            if d["name"] == NAME:
                return d["uuid"]
    stop("The database was made but could not be found. Run this again.")


def config(root, who, db):
    s = Sources(root).config()
    handle = files.load(root, "config/page.json")["handle"].lstrip("@")
    return {"name": NAME, "main": "worker.js", "compatibility_date": "2026-12-01", "account_id": who, "workers_dev": True, "preview_urls": False,
            "triggers": {"crons": ["* * * * *"]}, "d1_databases": [{"binding": "DB", "database_name": NAME, "database_id": db}],
            "vars": {"GRAPH_VERSION": s["graph_version"], "INSTAGRAM_USER_ID": s["instagram_user_id"], "PROFILE": f"https://www.instagram.com/{handle}/"}}


def address(path):
    for line in path.read_text(encoding="utf-8").splitlines():
        for t in json.loads(line).get("targets") or []:
            if "workers.dev" in t:
                return t if t.startswith("https://") else "https://" + t
    stop("It is online, but its address was not found. Run this again.")


def main():
    root = HERE.parent
    try:
        files.ready(root)
    except Refused as e:
        stop(str(e))
    sources = Sources(root)
    keys = sources.keys()
    if not keys.get("META_ACCESS_TOKEN"):
        stop("Add your Instagram key in Reel Engine first, under Sources.")
    if not (HERE / "node_modules/.bin/wrangler").exists():
        stop("Wrangler is not installed. Open Terminal in the cloud folder and run: npm ci")
    print("1 of 4. Checking your Cloudflare account...")
    who = account()
    print("2 of 4. Preparing the database...")
    (HERE / "wrangler.json").write_text(json.dumps(config(root, who, database(who)), indent=1), encoding="utf-8")
    print("3 of 4. Putting the sender online. If Cloudflare asks for a workers.dev name, pick any name you like.\n")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        if not wrangler("deploy", show=True, WRANGLER_OUTPUT_FILE_PATH=str(out))[0]:
            stop("It could not be put online. The reason is above.")
        url = address(out)
    print("\n4 of 4. Storing your Instagram key there, encrypted...")
    key = keys.get("CLOUD_KEY") or secrets.token_urlsafe(32)
    ok, text = wrangler("secret", "bulk", given=json.dumps({"META_ACCESS_TOKEN": keys["META_ACCESS_TOKEN"], "SYNC_KEY": key}))
    if not ok:
        for hide in (key, keys["META_ACCESS_TOKEN"]):
            text = text.replace(hide, "[hidden]")
        stop("The key could not be stored:\n" + text)
    sources.set_key("CLOUD_KEY", key)
    sources.set_key("CLOUD_URL", url)
    cloud, last = Cloud(sources.keys), ""
    for _ in range(18):  # a new address can take a minute to work
        try:
            cloud.call("key")
            print("\nDone. Cloudflare can reach your Instagram.\nNothing has moved yet: your giveaways still run from this Mac.")
            return
        except (NoAnswer, Refused) as e:
            last = str(e)
            time.sleep(5)
    stop(f"It is online, but the check failed: {last}\nYour giveaways still run from this Mac.")


if __name__ == "__main__":
    main()
