"""Refresh the Steam subscription numbers on the Portfolio pages. Runs weekly on GitHub (.github/workflows/update-counts.yml);
by hand: python tools/update_counts.py [--dry]

- Numbers are cumulative subscriptions from Steam's public API (no key needed).
- tools/workshop_counts.json lists the items behind each number and keeps the last count of every item. Each of our items
  belongs to one mod only, so the mods add up to our own total. An item Steam no longer shows keeps its last count, so a
  number never falls.
- New Workshop items of the profile are found by themselves and sorted by title (title_rules, first match wins). One that
  matches no rule goes to "unsorted" and counts in the total only.
- others_on_the_map: items by other people that use our map directly (map packs, mods with the map built in, compatibility patches). They count for New Map and in the total.
- In the pages, data-count="..." marks a number and data-count-date marks the date. Any problem stops the script before a
  page is touched.
"""
import datetime
import json
import os
import re
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "tools", "workshop_counts.json")
API = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
PAGES = ["projects.html", "projects/mods.html"] + ["projects/mods/%s.html" % m for m in
                                                   ("384", "307", "new-map", "custom-characters")]


def get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "workshop-counts"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def fetch(ids):
    q = {"itemcount": len(ids)}
    q.update({"publishedfileids[%d]" % i: x for i, x in enumerate(ids)})
    got = json.loads(get(API, urllib.parse.urlencode(q).encode()))["response"]["publishedfiledetails"]
    return {d["publishedfileid"]: d for d in got if d.get("result") == 1}


def own_items(profile, app):
    """Ids on the profile's public Workshop page. Only used to notice new items: a failure here is not fatal."""
    ids = []
    try:
        for page in range(1, 6):
            t = get("https://steamcommunity.com/profiles/%s/myworkshopfiles/?appid=%s&numperpage=30&p=%d" % (profile, app, page))
            new = [i for i in dict.fromkeys(re.findall(r"sharedfiles/filedetails/\?id=(\d+)", t)) if i not in ids]
            ids += new
            if len(new) < 30:
                break
    except OSError as e:
        print("could not list the profile's items:", e)
    return ids


def own_ids(d):
    return [i for ids in d["mods"].values() for i in ids] + d["unsorted"]


def totals(d):
    c = d["counts"]
    out = {name: sum(c[i] for i in ids) for name, ids in d["mods"].items()}
    out["own"] = sum(c[i] for i in own_ids(d))
    out["others"] = sum(c[i] for i in d["others_on_the_map"])
    out["new-map"] += out["others"]
    out["total"] = out["own"] + out["others"]
    return out


def main(dry=False):
    d = json.load(open(DATA, encoding="utf-8"))
    known = own_ids(d) + d["others_on_the_map"]
    ids = known + [i for i in own_items(d["profile"], d["app"]) if i not in known]
    got = fetch(ids)
    if len(got) < 0.8 * len(known):
        sys.exit("Steam answered for only %d of %d items: nothing changed" % (len(got), len(known)))
    for i in ids:
        if i not in known and i in got and got[i].get("creator") == d["profile"]:
            title = got[i].get("title", "")
            mod = next((m for rx, m in d["title_rules"] if re.search(rx, title, re.I)), None)
            (d["mods"][mod] if mod else d["unsorted"]).append(i)
            print("new item: %s %s -> %s" % (i, title, mod or "unsorted, total only"))
    for i in own_ids(d) + d["others_on_the_map"]:
        d["counts"][i] = max(d["counts"].get(i, 0), int(got.get(i, {}).get("lifetime_subscriptions", 0)))
    now = datetime.datetime.now(datetime.timezone.utc)
    d["date"] = "%d %s" % (now.day, now.strftime("%B %Y"))
    num = totals(d)

    pages, seen = {}, set()
    for p in PAGES:
        s = open(os.path.join(ROOT, p), encoding="utf-8").read()
        keys = re.findall(r'data-count="([\w-]+)"', s)
        if not keys or set(keys) - set(num):
            sys.exit("%s: number marks missing or unknown: %s" % (p, keys))
        seen |= set(keys)
        s = re.sub(r'(data-count="([\w-]+)">)[\d,]+', lambda m: m.group(1) + "{:,}".format(num[m.group(2)]), s)
        pages[p] = re.sub(r"(data-count-date>)[^<]+", lambda m: m.group(1) + d["date"], s)
    if {"total", "own", "others"} - seen:
        sys.exit("a page lost its total")
    for m in sorted(set(num) - seen):
        if num[m]:
            print("no card shows %s yet: its %d count in the total only" % (m, num[m]))
    print(d["date"], num)
    if dry:
        return
    for p, s in pages.items():
        open(os.path.join(ROOT, p), "w", encoding="utf-8", newline="\n").write(s)
    with open(DATA, "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main("--dry" in sys.argv)
