#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cas_commit.py — 临时索引 + commit-tree + compare-and-swap 原子提交。

只提交 job 中列出的文件及其替换，不把工作区其他未提交/已暂存改动带入。
提交基于固定的 H0；若期间 HEAD 前进，update-ref CAS 失败，分支不动。
提交后用 H0/C/T 三方合并把本次改动同步回工作区，保留他人的在途修改：
  - 若工作区已含相同改动，合并结果不变，不写盘；
  - 若提交窗口内工作区被再次修改，跳过回写并警告，绝不覆盖；
  - 若与他人在途改动重叠冲突，不写盘并警告（commit 本身已成功）。

用法：
  python cas_commit.py --repo D:\\timeplay\\TimePlay --job job.json

job.json：
{
  "message": "refactor: ...",
  "forbidden": ["stopPhrases"],
  "files": [
    {"path": "src/a.js", "replacements": [
      {"old": "唯一旧文本", "new": "新文本", "count": 1}
    ]},
    {"path": "src/new.js", "from_disk": true}
  ]
}

约束：
- 现有文件必须给 replacements；每处 old 的出现次数必须等于 count（默认 1）。
- from_disk 仅用于 H0 中不存在的新文件，且文件必须在磁盘上。
- 任一目标路径已在真实索引中被暂存时中止，避免打乱用户暂存区。
- forbidden 命中暂存 diff 的 +/- 行时中止（用来确认没混入他人功能标记）。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile


def die(msg, code=1):
    print(f"ABORT: {msg}", file=sys.stderr)
    sys.exit(code)


def git(repo, args, env=None, check=True):
    r = subprocess.run(["git"] + args, cwd=repo, capture_output=True, env=env)
    if check and r.returncode != 0:
        sys.stderr.write(r.stderr.decode("utf-8", errors="replace"))
        die(f"git {' '.join(args)} failed rc={r.returncode}")
    return r


def norm(data):
    return data.decode("utf-8-sig").replace("\r\n", "\n")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def merge_worktree(repo, base, ours, theirs, tmpdir):
    """git merge-file -p ours base theirs；返回 (rc, merged_text)。"""
    paths = []
    for name, text in (("base", base), ("ours", ours), ("theirs", theirs)):
        p = os.path.join(tmpdir, name + ".txt")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        paths.append(p)
    r = git(repo, ["merge-file", "-p", paths[1], paths[0], paths[2]], check=False)
    return r.returncode, r.stdout.decode("utf-8", errors="replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--job", required=True)
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    with open(args.job, "r", encoding="utf-8-sig") as f:
        job = json.load(f)
    message = job["message"]
    forbidden = job.get("forbidden", [])
    files = job["files"]
    rels = [x["path"].replace("\\", "/") for x in files]
    if len(set(rels)) != len(rels):
        die("duplicate path in job")
    if not files:
        die("job.files is empty")

    h0 = git(repo, ["rev-parse", "HEAD"]).stdout.decode().strip()
    branch = git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.decode().strip()
    if branch == "HEAD":
        die("detached HEAD; refusing to update branch")
    print(f"H0={h0} branch={branch}")

    staged = set(git(repo, ["diff", "--cached", "--name-only"]).stdout.decode().splitlines())
    staged_hits = [r for r in rels if r in staged]
    if staged_hits:
        die(f"target paths already staged by someone: {staged_hits}", 3)

    tmpdir = tempfile.mkdtemp(prefix="cas_commit_")
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = os.path.join(tmpdir, "index")
    git(repo, ["read-tree", h0], env=env)

    plans = []  # (rel, mode, T_text_or_None, C_raw_or_None, disk_path)
    for spec, rel in zip(files, rels):
        disk_path = os.path.join(repo, rel.replace("/", os.sep))
        tracked = git(repo, ["ls-tree", h0, "--", rel]).stdout.decode().strip()
        if spec.get("from_disk"):
            if tracked:
                die(f"{rel}: from_disk only for new files not in H0")
            if not os.path.isfile(disk_path):
                die(f"{rel}: from_disk file missing on disk")
            plans.append((rel, "100644", None, None, disk_path))
            continue

        if not tracked:
            die(f"{rel}: not in H0 (use from_disk for a new file)")
        mode = tracked.split()[0]
        h_text = norm(git(repo, ["show", f"{h0}:{rel}"]).stdout)
        t_text = h_text
        for rep in spec.get("replacements", []):
            old, new = rep["old"], rep["new"]
            expected = int(rep.get("count", 1))
            n = t_text.count(old)
            if n != expected:
                die(f"{rel}: anchor expected {expected}, got {n}: {old[:100]!r}", 4)
            t_text = t_text.replace(old, new)
        if t_text == h_text:
            die(f"{rel}: replacements produced no change")
        t_path = os.path.join(tmpdir, "T_" + str(len(plans)) + ".txt")
        with open(t_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(t_text)

        c_raw = None
        if os.path.isfile(disk_path):
            with open(disk_path, "rb") as f:
                c_raw = f.read()
        plans.append((rel, mode, (h_text, t_text), c_raw, t_path))

    # 写入临时索引
    for rel, mode, t_pair, c_raw, src in plans:
        # from_disk 的 src 是磁盘新文件；其余是 T 临时文件
        blob = git(repo, ["hash-object", "-w", src]).stdout.decode().strip()
        git(repo, ["update-index", "--add", "--cacheinfo", f"{mode},{blob},{rel}"], env=env)

    names = sorted(git(repo, ["diff", "--cached", "--name-only", h0], env=env)
                   .stdout.decode().splitlines())
    if names != sorted(rels):
        die(f"temp index names mismatch: {names}", 5)

    cached = git(repo, ["diff", "--cached", h0], env=env).stdout.decode("utf-8", errors="replace")
    for line in cached.splitlines():
        if not line.startswith(("+", "-")) or line.startswith(("+++", "---")):
            continue
        for marker in forbidden:
            if marker and marker in line:
                die(f"forbidden marker {marker!r} in staged diff: {line[:160]}", 6)

    stat = git(repo, ["diff", "--cached", "--stat", h0], env=env).stdout.decode("utf-8", errors="replace")
    print(stat.strip())

    msg_path = os.path.join(tmpdir, "message.txt")
    with open(msg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(message.rstrip("\n") + "\n")
    tree = git(repo, ["write-tree"], env=env).stdout.decode().strip()
    new_commit = git(repo, ["commit-tree", tree, "-p", h0, "-F", msg_path]).stdout.decode().strip()
    print("new_commit =", new_commit)

    cur = git(repo, ["rev-parse", "HEAD"]).stdout.decode().strip()
    if cur != h0:
        die(f"HEAD moved {h0} -> {cur}; CAS not attempted (commit object dangling)", 7)
    r = git(repo, ["update-ref", f"refs/heads/{branch}", new_commit, h0], check=False)
    if r.returncode != 0:
        die("update-ref CAS failed; branch unchanged (commit object dangling)", 8)

    rr = git(repo, ["reset", "-q", "HEAD", "--"] + rels, check=False)
    if rr.returncode != 0:
        print("WARN: commit created but index refresh failed: "
              + rr.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
    print("COMMITTED:", new_commit)

    # 提交后把改动三方合并回工作区；绝不覆盖并发保存或冲突内容
    for rel, mode, t_pair, c_raw, src in plans:
        if t_pair is None or c_raw is None:
            continue
        h_text, t_text = t_pair
        disk_path = os.path.join(repo, rel.replace("/", os.sep))
        try:
            with open(disk_path, "rb") as f:
                now_raw = f.read()
        except FileNotFoundError:
            print(f"WARN {rel}: worktree file missing after commit; not recreated")
            continue
        if digest(now_raw) != digest(c_raw):
            print(f"WARN {rel}: worktree changed during commit; left untouched, "
                  f"apply commit {new_commit} changes manually if needed")
            continue

        c_text = norm(c_raw)
        rc, merged = merge_worktree(repo, h_text, c_text, t_text, tmpdir)
        if rc != 0:
            print(f"WARN {rel}: merge conflict with in-flight edits; worktree left untouched")
            continue
        if merged == c_text:
            print(f"worktree already contains change: {rel}")
            continue

        # 写前再做一次哈希 CAS，缩小与编辑器保存的竞争窗口
        with open(disk_path, "rb") as f:
            check_raw = f.read()
        if digest(check_raw) != digest(c_raw):
            print(f"WARN {rel}: worktree changed before write; left untouched")
            continue
        crlf = b"\r\n" in c_raw
        bom = c_raw.startswith(b"\xef\xbb\xbf")
        out = merged.replace("\n", "\r\n") if crlf else merged
        data = out.encode("utf-8")
        if bom:
            data = b"\xef\xbb\xbf" + data
        with open(disk_path, "wb") as f:
            f.write(data)
        print(f"synced change into worktree (preserving in-flight edits): {rel}")

    print("DONE. tmp=" + tmpdir)


if __name__ == "__main__":
    main()
