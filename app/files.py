"""Settings and knowledge. Yours live in my/, which Git ignores. The published files are samples."""
import json
from pathlib import Path
from app.store import Refused


def find(root, name):
    mine = Path(root) / "my" / name
    return mine if mine.exists() else Path(root) / name


def read(path, shown):
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text) if path.suffix == ".json" else text
    except (OSError, ValueError) as e:  # never fall back to the sample: that is someone else's life
        raise Refused(f"{shown} cannot be read ({type(e).__name__}). Fix it, or delete it to go back to the sample.")


def load(root, name):
    path = find(root, name)
    return read(path, str(path.relative_to(root)))


def save(root, name, data):
    path = Path(root) / "my" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def is_sample(root):
    """Compared by handle, so a copied sample is caught too."""
    sample = read(Path(root) / "config/page.json", "config/page.json")
    return load(root, "config/page.json")["handle"].strip().lower() == sample["handle"].strip().lower()


def ready(root):
    """Before anything reaches Instagram. The follow button must never open someone else's profile."""
    if is_sample(root):
        raise Refused("This is still the sample page. Put your own details in my/config/page.json first.")
    if not load(root, "config/page.json").get("instagram_user_id"):
        raise Refused("Your Instagram account is not connected yet. Paste your Instagram key in Sources.")
