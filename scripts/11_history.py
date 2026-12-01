"""Amendment A2, RQ5/RQ6 data: the history of the pre-commit configuration in every repository that has one.

For each of the repositories in data/parsed.json: a blob-less clone made without credentials, the commits
reachable from the snapshot commit (data/heads.json) that change .pre-commit-config.yaml or .yml, and the file
text at each of them. One JSON per repository in data/history/. The clone is deleted at once (disk is short).

    py scripts/11_history.py [--workers 4] [--limit N]
"""
import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import sys
import stat
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "history")
TMP = os.path.join(DATA, "hist_tmp")
PATHS = [".pre-commit-config.yaml", ".pre-commit-config.yml"]
ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
GIT = ["git", "-c", "credential.helper=", "-c", "core.askPass=", "-c", "core.longpaths=true"]
SEP = "\x1f"


def run(args, cwd=None, timeout=1800, binary=False):
    p = subprocess.run(GIT + args, cwd=cwd, env=ENV, capture_output=True, timeout=timeout)
    return p.returncode, (p.stdout if binary else p.stdout.decode("utf-8", "replace")), \
        p.stderr.decode("utf-8", "replace")[-400:]


def rm(d):
    def fix(func, path, _):
        os.chmod(path, stat.S_IWRITE)
        func(path)
    if os.path.exists(d):
        shutil.rmtree(d, onexc=fix)


def free_gb():
    return shutil.disk_usage(DATA).free / 1e9


def one(key, sha):
    out = os.path.join(OUT, key.replace("/", "__") + ".json")
    if os.path.exists(out):
        return key, "cached"
    while free_gb() < 6:
        time.sleep(30)
    d = os.path.join(TMP, key.replace("/", "__"))
    rm(d)
    rec = {"key": key, "snapshot": sha, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ok": False}
    try:
        rc, _, err = run(["clone", "--filter=blob:none", "--no-checkout", "--quiet",
                          "https://github.com/%s.git" % key, d])
        if rc != 0:
            rec["err"] = "clone: " + err
            return key, save(out, rec)
        rc, _, _ = run(["cat-file", "-e", sha + "^{commit}"], cwd=d)
        if rc != 0:
            rc, _, err = run(["fetch", "--quiet", "origin", sha], cwd=d)
            if rc != 0:
                rec["err"] = "snapshot commit not reachable: " + err
                return key, save(out, rec)
        fmt = SEP.join(["%H", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%s"])
        # -p makes git prefetch every needed blob in one batch; the diff text itself is discarded
        rc, log, err = run(["log", "--no-renames", "--no-abbrev", "--format=@@C" + fmt, "--raw", "-p", sha, "--"] + PATHS, cwd=d)
        if rc != 0:
            rec["err"] = "log: " + err
            return key, save(out, rec)
        commits, cur = [], None
        for line in log.splitlines():
            if line.startswith("@@C"):
                f = line[3:].split(SEP)
                cur = {"sha": f[0], "an": f[1], "ae": f[2], "ad": f[3], "cn": f[4], "ce": f[5], "cd": f[6],
                       "subject": f[7] if len(f) > 7 else "", "files": []}
                commits.append(cur)
            elif line.startswith(":") and cur is not None:
                meta, path = line.split("\t", 1)
                parts = meta.split()
                cur["files"].append({"path": path, "blob": parts[3], "status": parts[4]})
        blobs = sorted({f["blob"] for c in commits for f in c["files"] if not set(f["blob"]) <= {"0"}})
        texts = {}
        if blobs:
            p = subprocess.run(GIT + ["cat-file", "--batch"], cwd=d, env=ENV, input=("\n".join(blobs) + "\n").encode(),
                               capture_output=True, timeout=1800)
            buf, i = p.stdout, 0
            while i < len(buf):
                nl = buf.index(b"\n", i)
                head = buf[i:nl].decode().split()
                i = nl + 1
                if len(head) < 3 or head[1] == "missing":
                    continue
                size = int(head[2])
                texts[head[0]] = buf[i:i + size].decode("utf-8", "replace")
                i += size + 1
        rec.update(ok=True, commits=commits[::-1], texts=texts,
                   missing_blobs=[b for b in blobs if b not in texts])
        return key, save(out, rec)
    except subprocess.TimeoutExpired as e:
        rec["err"] = "timeout: %s" % e
        return key, save(out, rec)
    finally:
        rm(d)


def save(path, rec):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False)
    return "ok" if rec["ok"] else rec.get("err", "")[:120]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(TMP, exist_ok=True)
    parsed = json.load(open(os.path.join(DATA, "parsed.json"), encoding="utf-8"))
    heads = json.load(open(os.path.join(DATA, "heads.json"), encoding="utf-8"))
    keys = [c["key"] for c in parsed]
    if a.limit:
        keys = keys[:a.limit]
    print("repositories:", len(keys), "free GB:", round(free_gb(), 1), flush=True)
    done = 0
    with cf.ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(one, k, heads[k]["sha"]) for k in keys]
        for f in cf.as_completed(futs):
            k, s = f.result()
            done += 1
            if s != "cached":
                print("%4d/%d %s %s" % (done, len(keys), k, s), flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
