"""Amendment A2: RQ5 (how pins change over time) and RQ6 (do tags stay where they were pinned).

Reads data/history/*.json (scripts/11_history.py), re-reads the tags of every hook repository that appears in a
frozen pin (cached in data/hook_tags_history.json, with the date), and writes results/history.json plus
results/rq5_changes.csv and results/rq6_frozen.csv.

    py scripts/12_history_analyse.py [--no-fetch]
"""
import argparse
import collections
import concurrent.futures as cf
import csv
import datetime
import glob
import json
import os
import re
import sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib

P2 = importlib.import_module("02_parse_and_tags")
A3 = importlib.import_module("03_analyse")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
RES = os.path.join(ROOT, "results")
SHA = re.compile(r"^[0-9a-f]{40}$")
FROZEN = re.compile(r"frozen:\s*(\S+)")


def canon(url, red):
    n = P2.norm(url)
    n = re.sub(r"^git://", "", n)
    r = red.get(n) or red.get("git://" + n) or {}
    if r.get("status") == 301 and r.get("location"):
        n = P2.norm(r["location"])
    return n


def parse(text, red):
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(doc, dict):
        return None
    comments = {}
    for line in text.splitlines():
        m = P2.REV_LINE.match(line)
        if m:
            comments.setdefault(m.group(1), m.group(2))
    out, seen = {}, collections.Counter()
    for r in doc.get("repos") or []:
        if not isinstance(r, dict):
            continue
        url = str(r.get("repo", ""))
        if url in ("local", "meta", "builtin") or not url:
            continue
        rev = None if r.get("rev") is None else str(r.get("rev"))
        c = canon(url, red)
        seen[c] += 1
        out[(c, seen[c])] = {"rev": rev, "comment": comments.get(rev) if rev else None}
    return out


def actor(c):
    who = (c["an"] + " " + c["ae"]).lower()
    subj = c.get("subject", "").lower()
    if "pre-commit-ci" in who or "[pre-commit.ci]" in subj:
        return "pre-commit.ci"
    if "dependabot" in who:
        return "Dependabot"
    if "renovate" in who:
        return "Renovate"
    if "[bot]" in who or re.search(r"\bbot\b", who):
        return "other bot"
    return "person"


def version_of(rev, comment):
    if rev and SHA.match(rev):
        m = FROZEN.search(comment or "")
        return A3.ver(m.group(1)) if m else None
    return A3.ver(rev) if rev else None


def days(a, b):
    return (datetime.datetime.fromisoformat(a.replace("Z", "+00:00")) -
            datetime.datetime.fromisoformat(b.replace("Z", "+00:00"))).total_seconds() / 86400


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args()
    red = json.load(open(os.path.join(DATA, "hook_redirects.json"), encoding="utf-8"))
    red = {re.sub(r"^git://", "", k): v for k, v in red.items()}
    rel = json.load(open(os.path.join(DATA, "tool_releases.json"), encoding="utf-8"))
    parsed = {c["key"]: c for c in json.load(open(os.path.join(DATA, "parsed.json"), encoding="utf-8"))}

    files = sorted(glob.glob(os.path.join(DATA, "history", "*.json")))
    fails = collections.Counter()
    repos, changes, frozen_pairs, unparsable = [], [], {}, 0
    for f in files:
        h = json.load(open(f, encoding="utf-8"))
        if not h.get("ok"):
            fails[(h.get("err") or "?").split(":")[0]] += 1
            continue
        snap_path = parsed.get(h["key"], {}).get("file", ".pre-commit-config.yaml")
        state, prev, n_changes = {}, None, 0
        commits = h["commits"]
        for c in commits:
            for fl in c["files"]:
                state[fl["path"]] = None if fl["status"] == "D" else h["texts"].get(fl["blob"])
            text = state.get(snap_path) or next((t for t in state.values() if t), None)
            cur = parse(text, red) if text else {}
            if cur is None:
                unparsable += 1
                continue
            for k, e in cur.items():
                if e["rev"] and SHA.match(e["rev"]):
                    m = FROZEN.search(e["comment"] or "")
                    if m:
                        frozen_pairs.setdefault((k[0], e["rev"], m.group(1)), {"repos": set(), "first": c["cd"]})
                        frozen_pairs[(k[0], e["rev"], m.group(1))]["repos"].add(h["key"])
            if prev:
                for k, e in cur.items():
                    if k in prev and prev[k]["rev"] and e["rev"] and prev[k]["rev"] != e["rev"]:
                        old_v, new_v = version_of(prev[k]["rev"], prev[k]["comment"]), version_of(e["rev"], e["comment"])
                        tool = P2.MIRRORS.get(k[0])
                        lat, skipped = None, None
                        rr = (rel.get(tool) or {}).get("releases") or {} if tool else {}
                        if new_v and rr:
                            up = next((d for v, d in rr.items() if A3.ver(v) == new_v), None)
                            if up:
                                lat = round(days(c["cd"], up), 2)
                            if old_v and new_v > old_v:
                                skipped = sum(1 for v in rr if A3.ver(v) and not A3.ver(v).is_prerelease
                                              and old_v < A3.ver(v) < new_v)
                        changes.append({"repo": h["key"], "hook": k[0], "old": prev[k]["rev"], "new": e["rev"],
                                        "old_v": str(old_v) if old_v else "", "new_v": str(new_v) if new_v else "",
                                        "direction": ("up" if old_v and new_v and new_v > old_v else
                                                      "down" if old_v and new_v and new_v < old_v else
                                                      "same version" if old_v and new_v else "unknown"),
                                        "actor": actor(c), "date": c["cd"], "commit": c["sha"],
                                        "tool": tool or "", "latency_days": lat, "skipped": skipped})
                        n_changes += 1
            prev = cur
        if commits:
            repos.append({"repo": h["key"], "commits": len(commits), "first": commits[0]["cd"],
                          "last": commits[-1]["cd"], "pin_changes": n_changes,
                          "age_days": round(days(commits[-1]["cd"], commits[0]["cd"]), 1)})

    # RQ6: where does each frozen tag point today?
    cache_p = os.path.join(DATA, "hook_tags_history.json")
    cache = json.load(open(cache_p, encoding="utf-8")) if os.path.exists(cache_p) else {"date": None, "tags": {}}
    need = sorted({k[0] for k in frozen_pairs} - set(cache["tags"]))
    if need and not a.no_fetch:
        with cf.ThreadPoolExecutor(8) as ex:
            for nurl, r in ex.map(P2.ls_tags, need):
                cache["tags"][nurl] = r
        cache["date"] = datetime.date.today().isoformat()
        json.dump(cache, open(cache_p, "w", encoding="utf-8"))
    frows = []
    for (hook, sha, tag), v in sorted(frozen_pairs.items()):
        t = cache["tags"].get(hook)
        if not t or t.get("rc") != 0:
            status = "hook repository unreadable"
        elif tag not in t["tags"]:
            status = "tag absent now"
        elif t["tags"][tag] == sha:
            status = "same commit"
        else:
            status = "tag points elsewhere"
        frows.append({"hook": hook, "sha": sha, "tag": tag, "status": status, "now": (t or {}).get("tags", {}).get(tag, ""),
                      "repos": len(v["repos"]), "first_seen": v["first"], "example_repo": sorted(v["repos"])[0]})

    ch = changes
    up = [c for c in ch if c["direction"] == "up"]
    by_actor = collections.Counter(c["actor"] for c in ch)
    lat = collections.defaultdict(list)
    for c in up:
        if c["latency_days"] is not None:
            lat["bot" if c["actor"] != "person" else "person"].append(c["latency_days"])
    out = {
        "history_files": len(files), "history_failures": dict(fails), "unparsable_versions": unparsable,
        "repos_with_history": len(repos),
        "commits_touching_config_median": A3.median([r["commits"] for r in repos]),
        "config_age_days_median": A3.median([r["age_days"] for r in repos]),
        "repos_with_any_pin_change": A3.pct(sum(1 for r in repos if r["pin_changes"]), len(repos)),
        "pin_changes": len(ch), "direction": dict(collections.Counter(c["direction"] for c in ch)),
        "actor": {k: A3.pct(v, len(ch)) for k, v in by_actor.most_common()},
        "latency_n": {k: len(v) for k, v in lat.items()},
        "latency_median_days": {k: A3.median(v) for k, v in lat.items()},
        "latency_median_days_by_actor": {k: A3.median([c["latency_days"] for c in up if c["actor"] == k and c["latency_days"] is not None])
                                         for k in by_actor},
        "latency_n_by_actor": {k: sum(1 for c in up if c["actor"] == k and c["latency_days"] is not None) for k in by_actor},
        "latency_negative": sum(1 for c in up if c["latency_days"] is not None and c["latency_days"] < 0),
        "latency_mw_bot_vs_person": A3.mannwhitney(lat["bot"], lat["person"]) if lat["bot"] and lat["person"] else None,
        "skipped_median_by_actor": {k: A3.median([c["skipped"] for c in up if c["skipped"] is not None and
                                                  (c["actor"] != "person") == (k == "bot")]) for k in ("bot", "person")},
        "frozen_pairs": len(frows), "frozen_status": dict(collections.Counter(r["status"] for r in frows)),
        "tags_read_on": cache["date"],
    }
    json.dump(out, open(os.path.join(RES, "history.json"), "w", encoding="utf-8"), indent=1, default=str)
    for name, rows in (("rq5_changes.csv", ch), ("rq6_frozen.csv", frows), ("rq5_repos.csv", repos)):
        if rows:
            with open(os.path.join(RES, name), "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
