#!/usr/bin/env python3
"""声行安全与隐私审计（只读）"""
import os, re, sys, subprocess, datetime, json

REPO = r"D:\timeplay\TimePlay"
OUT = os.path.expandvars(r"%APPDATA%\声行\security_report.md")
_ENV = os.environ.copy()
_ENV.update({"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "GCM_INTERACTIVE": "never"})

# 常见密钥特征
PATTERNS = [
    ("zhipu", re.compile(r"[0-9a-f]{32}\.[A-Za-z0-9]{16}")),
    ("sk-key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("amap-key", re.compile(r"(?:amap|gaode)[^\n]{0,20}?[0-9a-f]{32}", re.I)),
    ("generic-secret", re.compile(r"(?:api[_-]?key|secret|token)\s*[:=]\s*['\"][^'\"]{12,}['\"]", re.I)),
]
SKIP_DIRS = {".git", "node_modules", ".venv", ".venv_broken_backup", "dist", "dist-electron",
             "build", "saved", "saves", "__pycache__", "win-unpacked", "python-runtime"}

def mask(s):
    return s[:6] + "..." + s[-4:] if len(s) > 12 else "***"

def git(args):
    try:
        return subprocess.run(["git", "-C", REPO] + args, capture_output=True,
                              text=True, timeout=15,
                              creationflags=0x08000000 if sys.platform == "win32" else 0,
                              env=_ENV).stdout.strip()
    except Exception as e:
        return f"ERR: {e}"

def scan_tree():
    hits = []
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            if not fn.lower().endswith((".py", ".js", ".ts", ".cjs", ".json", ".env", ".yaml", ".yml", ".txt")):
                continue
            p = os.path.join(root, fn)
            try:
                if os.path.getsize(p) > 2 * 1024 * 1024:
                    continue
                text = open(p, "r", encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            for name, pat in PATTERNS:
                m = pat.search(text)
                if m:
                    hits.append((name, os.path.relpath(p, REPO), mask(m.group(0))))
    return hits

def main():
    print("=" * 50)
    print("声行安全与隐私审计")
    print("=" * 50)

    remotes = git(["remote", "-v"])
    print("\n[远端]\n", remotes or "(无)")

    tracked = git(["ls-files"]).splitlines()
    risky = [f for f in tracked if f.lower().endswith((".env", ".db", ".sqlite", ".key", ".pem")) or "calendar.db" in f.lower()]
    print("\n[git 跟踪的敏感文件]", risky or "无")

    print("\n[密钥模式扫描]")
    hits = scan_tree()
    if not hits:
        print("  未发现明显密钥")
    for name, path, masked in hits[:15]:
        print(f"  ⚠ {name} in {path}: {masked}")

    st = git(["status", "--porcelain"]).splitlines()
    print(f"\n[未提交改动] {len(st)} 个文件")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 安全审计报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 远端:\n```\n{remotes}\n```\n")
        f.write(f"- 敏感文件被跟踪: {risky or '无'}\n")
        f.write(f"- 密钥扫描命中: {len(hits)}\n")
        for name, path, masked in hits[:20]:
            f.write(f"  - {name} in {path}: {masked}\n")
        f.write(f"- 未提交改动: {len(st)} 个文件\n")
    print(f"\n报告已写入 {OUT}")

if __name__ == "__main__":
    main()
