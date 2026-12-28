#!/usr/bin/env python3
"""
版本守护 —— 发布管理员子能力
每次守护启动、或每 30 分钟检查一次 GitHub 上的最新 release tag，
如发现本地落后，打报告并自动触发 rebuild + deploy 流程
用法：python version_sync.py --check     # 只查版本差
      python version_sync.py --sync      # 查 + 自动触发 deploy
"""
import os, sys, json, time, datetime, subprocess, urllib.request

LOG = os.path.expandvars(r"%APPDATA%\声行\version_sync.log")
REPORT = os.path.expandvars(r"%APPDATA%\声行\version_sync_report.md")
CF = 0x08000000 if sys.platform == "win32" else 0
ENV = os.environ.copy()
ENV.update({
    "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "GCM_INTERACTIVE": "never",
    "SSH_ASKPASS_REQUIRE": "never", "BASH_ENV": "",
})

GITHUB_API = "https://api.github.com/repos/zejunlong5-spec/shengxing-desktop/releases/latest"
DEV_ROOT = r"D:\timeplay\TimePlay"
PROD_ROOT = r"D:\timeplay\ShengXing"
CURRENT_VERSION_FILE = os.path.join(PROD_ROOT, "version.json")  # 生产目录的版本标记

def log(msg, level="INFO"):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line)

def get_local_version():
    """读生产目录的 version.json，没有就读 git describe"""
    vfile = CURRENT_VERSION_FILE
    if os.path.exists(vfile):
        try:
            d = json.load(open(vfile, encoding="utf-8"))
            return d.get("version", ""), d.get("commit", "")
        except Exception: pass
    # fallback: git describe
    try:
        r = subprocess.run(["git", "-C", DEV_ROOT, "describe", "--tags", "--always"],
                           capture_output=True, text=True, timeout=10, encoding="utf-8",
                           creationflags=CF, env=ENV)
        return r.stdout.strip(), ""
    except Exception:
        return "", ""

def get_remote_latest():
    """取 GitHub release 最新 tag"""
    try:
        req = urllib.request.Request(GITHUB_API, headers={"Accept": "application/vnd.github.v3+json",
                                                          "User-Agent": "shengxing-team-daemon"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            d = json.load(resp)
        return d.get("tag_name", ""), d.get("published_at", ""), d.get("html_url", "")
    except Exception as e:
        log(f"远端版本获取失败: {e}", "WARN")
        return "", "", ""

def main():
    args = sys.argv[1:]
    local_ver, local_commit = get_local_version()
    remote_ver, remote_date, remote_url = get_remote_latest()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 判断落后：tag 不一样就算落后
    behind = remote_ver and local_ver and remote_ver != local_ver
    # 如果没有 release tag，就比较 git HEAD
    if not remote_ver:
        # fallback: 直接查 main HEAD
        try:
            r = subprocess.run(["git", "-C", DEV_ROOT, "rev-parse", "HEAD"],
                               capture_output=True, text=True, timeout=10, encoding="utf-8",
                               creationflags=CF, env=ENV)
            local_head = r.stdout.strip()
            r2 = subprocess.run(["git", "-C", DEV_ROOT, "ls-remote", "origin", "refs/heads/main"],
                                capture_output=True, text=True, timeout=10, encoding="utf-8",
                                creationflags=CF, env=ENV)
            remote_head = r2.stdout.split()[0] if r2.stdout.strip() else ""
            behind = remote_head and local_head and remote_head != local_head
            # 2026-12-29 修正：remote != local 不等于"落后"。若 origin/main 是 HEAD 的祖先，
            # 说明远端只追到我们某个旧提交，本地是领先（ahead，还没推）——不能报落后刷假警报。
            if behind:
                try:
                    r3 = subprocess.run(
                        ["git", "-C", DEV_ROOT, "merge-base", "--is-ancestor", remote_head, local_head],
                        capture_output=True, text=True, timeout=10,
                        encoding="utf-8", creationflags=CF, env=ENV)
                    if r3.returncode == 0:
                        behind = False   # 本地包含远端全部提交 → 本地领先，不算落后
                except Exception:
                    pass
            remote_ver = remote_head[:8] if remote_head else "unknown"
            local_ver = local_head[:8] if local_head else "unknown"
        except Exception: pass

    lines = [f"# 版本守护报告（{now}）", "",
             f"| 维度 | 本地 | 远端 | 状态 |",
             f"|------|------|------|------|",
             f"| Git HEAD | {local_ver[:10]} | {remote_ver[:10]} | {'落后 ⚠️' if behind else '同步 ✅'} |"]
    if remote_url:
        lines.append(f"| Release URL | — | [link]({remote_url}) | |")
    if local_commit:
        lines.append(f"| 本地 commit | {local_commit[:10]} | — | |")

    if behind:
        lines.append("")
        lines.append("## 建议操作")
        lines.append("1. 让发布管理员 rebuild 一次前端：`npm --prefix frontend run build`")
        lines.append("2. 重新打包 Electron：`npm --prefix frontend run dist`")
        lines.append("3. 把 `dist/` 覆盖到 `D:\\timeplay\\ShengXing`")
        log(f"⚠️ 版本落后！本地={local_ver[:10]} 远端={remote_ver[:10]}", "WARN")
    else:
        log(f"版本同步 ✅ 本地={local_ver[:10]} 远端={remote_ver[:10]}")

    lines.append("")
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    if "--sync" in args and behind:
        log("--sync 触发 rebuild（简化版：仅 fetch/pull，不自动 dist）")
        subprocess.run(["git", "-C", DEV_ROOT, "fetch", "origin"], timeout=30, encoding="utf-8",
                       creationflags=CF, env=ENV)
        subprocess.run(["git", "-C", DEV_ROOT, "pull", "origin", "main", "--ff-only"], timeout=30, encoding="utf-8",
                       creationflags=CF, env=ENV)
        log("已 git pull，需要手动或 rebuild 角色执行 dist")

    return 1 if behind else 0

if __name__ == "__main__":
    sys.exit(main())
