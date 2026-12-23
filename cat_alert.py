"""Posts to Discord when a new cat is listed at Annenberg PetSpace or Rory To The Rescue.

Needs only Python 3.9+. Settings (environment variables):
  DISCORD_WEBHOOK_URL  required
  DISCORD_MENTION      optional, e.g. @everyone or <@your_user_id>

  python cat_alert.py              check once
  python cat_alert.py --loop 5     check every 5 minutes until stopped
  python cat_alert.py --show-all   post photos of every available cat once, no ping
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PETSPACE_API = os.environ.get("PETSPACE_API", "https://www.annenbergpetspace.org/api/v1/animals")
RORY_API = os.environ.get("RORY_API", "https://www.shelterluv.com/api/v3/available-animals/15046")
RORY_PAGE = "https://rorytotherescue.org/pages/adopt"
STATE_FILE = Path(os.environ.get("STATE_FILE", Path(__file__).with_name("seen.json")))
USER_AGENT = "cat-alert/1.0 (personal adoption notifier)"

FORGET_AFTER = 3   # checks a cat must be missing before a return counts as new
WARN_AFTER = 6     # failed checks in a row before Discord is told


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def age_text(months):
    if months < 1:
        return "under 1 month"
    y, m = divmod(months, 12)
    parts = []
    if y:
        parts.append(f"{y} yr")
    if m:
        parts.append(f"{m} mo")
    return " ".join(parts)


def petspace():
    animals, url, pages = [], PETSPACE_API, 0
    while url and pages < 20:
        data = get_json(url)
        animals += data["data"]
        url = (data.get("links") or {}).get("next")
        pages += 1
    cats = {}
    for a in animals:
        x = a["attributes"]
        if str(x.get("type")).lower() != "cat" or x.get("status") != "adoptable":
            continue
        age = x.get("age") or {}
        cats[str(a["id"])] = {
            "name": (x.get("name") or "Unnamed").strip(),
            "sex": (x.get("sex") or "").capitalize(),
            "age": age_text((age.get("years") or 0) * 12 + (age.get("months") or 0)) if age else "",
            "about": x.get("description") or "",
            "photo": x.get("coverPhotoImage"),
            "url": f"https://www.annenbergpetspace.org/adopt/{a['id']}",
        }
    return cats


def rory():
    cats = {}
    for a in get_json(RORY_API)["animals"]:
        name = (a.get("name") or "Unnamed").strip()
        # "(Pre Adopt)" means already spoken for. If the tag is removed, the cat alerts as new.
        if str(a.get("species")).lower() != "cat" or re.search(r"pre[\s-]*adopt", name, re.I):
            continue
        born, age = a.get("birthday"), ""
        if born:
            days = (time.time() - int(born)) / 86400
            age = age_text(int(days / 30.44))
        photos = a.get("photos") or []
        link = str(a.get("public_url") or "")
        cats[str(a["nid"])] = {
            "name": name,
            "sex": a.get("sex") or "",
            "age": age,
            "born": born,
            "about": " / ".join(filter(None, [a.get("breed"), a.get("primary_color")])),
            "photo": photos[0].get("url") if photos else None,
            "url": link if link.startswith("https://") else RORY_PAGE,
        }
    # The feed has no "bonded" field; a shared birthday is only a hint of littermates.
    for c in cats.values():
        mates = [o["name"] for o in cats.values() if o is not c and c["born"] and o["born"] == c["born"]]
        if mates:
            c["about"] += f"\nSame listed birthday as {', '.join(mates)} (possible littermates)"
    return cats


SOURCES = {
    "petspace": ("Annenberg PetSpace", petspace, 0x2A9D8F),
    "rory": ("Rory To The Rescue", rory, 0xE76F51),
}


def post(payload):
    hook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not hook:
        sys.exit("DISCORD_WEBHOOK_URL is not set.")
    payload = {"username": "Cat Alert", **payload}
    body = json.dumps(payload).encode()
    for _ in range(4):
        req = urllib.request.Request(
            hook, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            urllib.request.urlopen(req, timeout=30).close()
            return
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise RuntimeError(f"Discord refused the message (HTTP {e.code})") from None
            time.sleep(min(float(e.headers.get("Retry-After") or 2), 30))
    raise RuntimeError("Discord kept rate limiting the message")


def embed(cat, place, color):
    e = {
        "title": cat["name"][:250],
        "url": cat["url"],
        "description": cat["about"][:350],
        "color": color,
        "footer": {"text": place},
    }
    facts = " · ".join(filter(None, [cat["sex"], cat["age"]]))
    if facts:
        e["description"] = f"**{facts}**\n{e['description']}"
    if cat["photo"]:
        e["image"] = {"url": cat["photo"]}
    return e


def load():
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def save(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    tmp.replace(STATE_FILE)


def check():
    state = load()
    mention = os.environ.get("DISCORD_MENTION", "").strip()
    for key, (place, fetch, color) in SOURCES.items():
        s = state.setdefault(key, {"seen": {}, "fails": 0, "started": False})
        try:
            cats = fetch()
        except Exception as e:  # one shelter being down must not stop the other
            s["fails"] += 1
            print(f"{place}: check failed ({type(e).__name__}: {e})")
            save(state)
            if s["fails"] == WARN_AFTER:
                post({"content": f"⚠️ I haven't been able to read {place}'s list for {WARN_AFTER} checks in a row. "
                                 "Check their site directly until this is fixed."})
            continue
        if s["fails"] >= WARN_AFTER:
            post({"content": f"✅ {place}'s list is readable again."})
        s["fails"] = 0

        seen = s["seen"]  # id -> consecutive checks missing
        for cid in list(seen):
            seen[cid] = 0 if cid in cats else seen[cid] + 1
            if seen[cid] >= FORGET_AFTER:
                del seen[cid]
        new = [cid for cid in cats if cid not in seen]

        if not s["started"]:
            lines = [f"[{c['name']}]({c['url']}) {c['sex']} {c['age']}".strip() for c in cats.values()]
            text = "\n".join(lines) or "No cats listed right now."
            post({"embeds": [{"title": f"Now watching {place}: {len(cats)} available",
                              "description": text[:4000], "color": color}]})
            seen.update(dict.fromkeys(cats, 0))
            s["started"] = True
        else:
            for i in range(0, len(new), 10):
                batch = new[i:i + 10]
                noun = "cat" if len(batch) == 1 else "cats"
                post({"content": f"{mention} 🐱 {len(batch)} new {noun} at **{place}**".strip(),
                      "allowed_mentions": {"parse": ["everyone", "users", "roles"] if mention else []},
                      "embeds": [embed(cats[c], place, color) for c in batch]})
                seen.update(dict.fromkeys(batch, 0))
                save(state)
        save(state)
        print(f"{place}: {len(cats)} available, {len(new)} new")


def show_all():
    failed = False
    for place, fetch, color in SOURCES.values():
        try:
            cats = list(fetch().values())
        except Exception as e:
            print(f"{place}: could not read the list ({type(e).__name__}: {e})")
            failed = True
            continue
        for i in range(0, len(cats), 10):
            head = f"📷 Available now at **{place}** ({len(cats)})" if i == 0 else ""
            post({"content": head, "allowed_mentions": {"parse": []},
                  "embeds": [embed(c, place, color) for c in cats[i:i + 10]]})
        print(f"{place}: posted {len(cats)} cats, {sum(bool(c['photo']) for c in cats)} with photos")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    if "--show-all" in sys.argv:
        show_all()
        sys.exit()
    if "--loop" in sys.argv:
        minutes = max(2.0, float(sys.argv[sys.argv.index("--loop") + 1]))
        while True:
            print(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
            try:
                check()
            except Exception as e:
                print(f"Will retry next time: {e}")
            time.sleep(minutes * 60)
    check()
