#!/usr/bin/env python3
"""声行 GitHub 侦察兵 — 定时搜适合声行的开源项目

安全 3 关：搜索 → 测试 → 复查（用户确认）
不自动 merge！只推荐 + 记录 + 等用户说"可以接"。

2026-12-29 改：
  - 不再依赖 requests（改用标准库 urllib，系统 Python 也能跑）；
  - 支持 GITHUB_TOKEN 环境变量（认证后 5000 次/小时，没 token 只有 60 次/小时，
    很容易 403 限流）；
  - 原来「一个都没搜到」也 exit 0，调用方据此判「通过」= 假通过。
    现在把失败原因写进报告的 errors 字段，并且一个都没搜到时 exit 2。
"""
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

LOG = os.path.expandvars(r"%APPDATA%\声行\github_scout.log")
REPORT_FILE = os.path.expandvars(r"%APPDATA%\声行\github_recommendations.json")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

DOMAINS = {
    "TTS 语音合成": {
        "topics": ["edge-tts", "text-to-speech", "python-tts", "coqui-tts", "piper-tts"],
        "stars_min": 50,
        "desc": "替换/增强 edge-tts，低延迟本地 TTS",
    },
    "语音识别 ASR": {
        "topics": ["faster-whisper", "funasr", "whisper.cpp", "silero-asr"],
        "stars_min": 50,
        "desc": "麦克风输入更快识别，降低延迟",
    },
    "智能 Agent": {
        "topics": ["agent", "function-calling", "tool-calling", "llm-agent"],
        "stars_min": 100,
        "desc": "增强 LLM 工具调用可靠性",
    },
    "记忆系统": {
        "topics": ["vector-store", "embedding", "long-term-memory", "rag"],
        "stars_min": 100,
        "desc": "增强记忆召回精度",
    },
    "桌面 Agent": {
        "topics": ["desktop-agent", "electron-assistant", "voice-assistant"],
        "stars_min": 30,
        "desc": "桌宠/语音助手领域参考",
    },
    "读屏/无障碍": {
        "topics": ["screen-reader", "accessibility", "uiautomation", "ocr"],
        "stars_min": 50,
        "desc": "读屏、控件树、OCR 方向的候选",
    },
}

_errors = []


def log(msg, level="INFO"):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line)
    except Exception:
        pass


def github_search(topic, stars_min=50, limit=5):
    """调 GitHub Search API（标准库 urllib，免 requests）。"""
    q = urllib.parse.quote(f"topic:{topic} stars:>{stars_min} python")
    url = (f"https://api.github.com/search/repositories?q={q}"
           f"&sort=stars&order=desc&per_page={limit}")
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "shengxing-scout/1.1"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            msg = f"GitHub API 限流（HTTP {e.code}），{topic} 没搜成"
            log(msg, "WARN")
            _errors.append(msg)
        else:
            msg = f"GitHub API HTTP {e.code}（{topic}）"
            log(msg, "WARN")
            _errors.append(msg)
        return []
    except Exception as e:
        msg = f"GitHub 搜索失败（{topic}）: {type(e).__name__}: {e}"
        log(msg, "ERROR")
        _errors.append(msg)
        return []

    items = data.get("items", []) or []
    return [{
        "name": i.get("full_name"),
        "stars": i.get("stargazers_count"),
        "url": i.get("html_url"),
        "desc": (i.get("description") or "")[:80],
        "updated": (i.get("updated_at") or "")[:10],
        "lang": i.get("language"),
        # 许可必须记：声行材料要如实标注第三方许可（例：PyMuPDF 是 AGPL-3.0）
        "license": ((i.get("license") or {}) or {}).get("spdx_id"),
    } for i in items]


def scout():
    log("══════ GitHub 侦察兵启动 ══════"
        + ("（已带 token）" if TOKEN else "（未认证：60 次/小时，容易限流）"))
    recs = {}
    total = 0
    for domain, cfg in DOMAINS.items():
        log(f"  搜 [{domain}] topics={cfg['topics'][:2]} stars_min={cfg['stars_min']}")
        results = []
        for topic in cfg["topics"][:2]:
            results.extend(github_search(topic, cfg["stars_min"], 3))
        seen = set()
        unique = []
        for r in sorted(results, key=lambda x: -(x["stars"] or 0)):
            if r["name"] not in seen:
                seen.add(r["name"])
                unique.append(r)
        unique = unique[:5]
        total += len(unique)
        recs[domain] = {
            "desc": cfg["desc"],
            "found_at": datetime.datetime.now().isoformat(),
            "projects": unique,
        }
        log(f"  [{domain}] 找到 {len(unique)} 个")
        for p in unique[:3]:
            log(f"    ★ {p['stars']} | {p['name']} | {p['url']}")

    recs["_meta"] = {
        "total_projects": total,
        "errors": _errors[:20],
        "authenticated": bool(TOKEN),
        "generated_at": datetime.datetime.now().isoformat(),
    }
    try:
        os.makedirs(os.path.dirname(REPORT_FILE), exist_ok=True)
        with open(REPORT_FILE, "w", encoding="utf-8") as f:
            json.dump(recs, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"报告写入失败: {e}", "ERROR")
    log(f"══════ 侦察完成，共 {total} 个候选，写入 {REPORT_FILE} ══════")
    return total


def main():
    total = scout()
    if total == 0:
        reason = _errors[0] if _errors else "所有搜索都返回空结果"
        log(f"一个项目都没搜到（{reason}）——这不算通过", "WARN")
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
