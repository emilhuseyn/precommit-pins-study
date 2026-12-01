"""Amendment A2, RQ6: classify every frozen pair whose tag does not peel to the frozen hash.

Reads results/rq6_frozen.csv (scripts/12_history_analyse.py), re-reads the tag refs of the hook repositories
involved WITHOUT peeling (cached in data/hook_tags_raw.json with the date), applies two mechanical rules and then
the hand classification in research/rq6_hand.json. Writes results/rq6_classified.csv and results/rq6.json.

    py scripts/13_rq6_classify.py [--no-fetch]
"""
import argparse
import collections
import csv
import datetime
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
RES = os.path.join(ROOT, "results")
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")


def raw_refs(hook):
    p = subprocess.run(["git", "-c", "credential.helper=", "ls-remote", "--tags", "https://" + hook + ".git"],
                       capture_output=True, text=True, env=ENV, timeout=120, stdin=subprocess.DEVNULL)
    peeled, obj = {}, {}
    for line in p.stdout.splitlines():
        sha, ref = line.split("\t")
        name = ref[len("refs/tags/"):]
        if name.endswith("^{}"):
            peeled[name[:-3]] = sha
        else:
            obj[name] = sha
    for n, s in obj.items():
        peeled.setdefault(n, s)
    return {"rc": p.returncode, "peeled": peeled, "object": obj}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args()
    rows = list(csv.DictReader(open(os.path.join(RES, "rq6_frozen.csv"), encoding="utf-8")))
    hand = json.load(open(os.path.join(ROOT, "research", "rq6_hand.json"), encoding="utf-8"))["cases"]
    cache_p = os.path.join(DATA, "hook_tags_raw.json")
    cache = json.load(open(cache_p, encoding="utf-8")) if os.path.exists(cache_p) else {"date": None, "refs": {}}
    need = sorted({r["hook"] for r in rows if r["status"] in ("tag points elsewhere", "tag absent now")} - set(cache["refs"]))
    if need and not a.no_fetch:
        for h in need:
            cache["refs"][h] = raw_refs(h)
        cache["date"] = datetime.date.today().isoformat()
        json.dump(cache, open(cache_p, "w", encoding="utf-8"))

    out, unclassified = [], []
    for r in rows:
        cls, by, bydesign = None, "rule", False
        if r["status"] == "same commit":
            cls = "same commit"
        elif r["status"] == "hook repository unreadable":
            cls = "hook repository unreadable"
        else:
            ref = cache["refs"].get(r["hook"]) or {"peeled": {}, "object": {}}
            tag = r["tag"]
            alt = tag[1:] if tag.startswith("v") else "v" + tag
            if ref["object"].get(tag) == r["sha"]:
                cls = "same commit (hash is the annotated tag object)"
            elif tag not in ref["peeled"] and ref["peeled"].get(alt) == r["sha"]:
                cls = "same commit (comment adds or drops the v prefix)"
            elif r["hook"] + "|" + tag in hand:
                h = hand[r["hook"] + "|" + tag]
                cls, by, bydesign = h["class"], "hand", h["moving_by_design"]
            else:
                unclassified.append(r)
                cls = "UNCLASSIFIED"
        out.append(dict(r, final=cls, classified_by=by, moving_by_design=bydesign))

    pairs = collections.Counter(o["final"] for o in out)
    cases = collections.Counter(f for (_, _, f) in {(o["hook"], o["tag"], o["final"]) for o in out})
    moved = [o for o in out if o["final"] == "tag moved to another commit"]
    res = {
        "frozen_pairs": len(out),
        "pairs_by_class": dict(pairs.most_common()),
        "hook_tag_cases_by_class": dict(cases.most_common()),
        "moved_pairs_moving_by_design": sum(1 for o in moved if o["moving_by_design"]),
        "moved_pairs_release_tag": sum(1 for o in moved if not o["moving_by_design"]),
        "moved_release_tag_cases": sorted({o["hook"] + " " + o["tag"] for o in moved if not o["moving_by_design"]}),
        "moved_release_tag_configurations": sum(int(o["repos"]) for o in moved if not o["moving_by_design"]),
        "unclassified": len(unclassified),
        "raw_tags_read_on": cache["date"],
    }

    # (a) the snapshot: SHA pins that RQ3 could resolve only through their frozen comment
    by_sha = {(o["hook"], o["sha"]): o["final"] for o in out}
    by_sha_only = {o["sha"]: o["final"] for o in out}
    snap = collections.Counter()
    for e in csv.DictReader(open(os.path.join(RES, "entries.csv"), encoding="utf-8")):
        if e["resolved_by"] == "frozen comment":
            snap[by_sha.get((e["hook"], e["rev"])) or by_sha_only.get(e["rev"]) or "not in the history frame"] += 1
    res["snapshot_frozen_comment_pins"] = sum(snap.values())
    res["snapshot_frozen_comment_by_class"] = dict(snap.most_common())

    with open(os.path.join(RES, "rq6_classified.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    json.dump(res, open(os.path.join(RES, "rq6.json"), "w", encoding="utf-8"), indent=1)
    print(json.dumps(res, indent=1))
    for r in unclassified:
        print("UNCLASSIFIED", r["hook"], r["tag"], r["sha"], r["status"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
