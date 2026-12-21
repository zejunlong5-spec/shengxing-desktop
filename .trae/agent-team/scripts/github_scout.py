#!/usr/bin/env python3
"""
声行 GitHub 侦察兵 — 定时搜适合声行的开源项目
安全 3 关：搜索 → 测试 → 复查（用户确认）

不自动 merge！只推荐 + 记录 + 等用户说"可以接"。
"""
import os, sys, json, time, datetime, urllib.parse

LOG = os.path.expandvars(r"%APPDATA%\声行\github_scout.log")
REPORT_FILE = os.path.expandvars(r"%APPDATA%\声行\github_recommendations.json")

# 声行需要的技术领域 + 关键词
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
}

def log(msg, level="INFO"):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] [{level}] {msg}"
    with open(LOG, "a", encoding="utf-8") as f: f.write(line + "\n")
    print(line)

def github_search(topic, stars_min=50, limit=5):
    """调 GitHub Search API"""
    import requests
    q = urllib.parse.quote(f"topic:{topic} stars:>{stars_min} python")
    url = f"https://api.github.com/search/repositories?q={q}&sort=stars&order=desc&per_page={limit}"
    try:
        r = requests.get(url, timeout=10,
                        headers={"Accept":"application/vnd.github.v3+json",
                                 "User-Agent":"shengxing-scout/1.0"})
        if r.status_code == 403:
            log("GitHub API rate limit reached", "WARN")
            return []
        if r.status_code != 200:
            log(f"GitHub API error {r.status_code}", "WARN")
            return []
        items = r.json().get("items", [])
        return [{
            "name": i["full_name"],
            "stars": i["stargazers_count"],
            "url": i["html_url"],
            "desc": (i["description"] or "")[:80],
            "updated": i["updated_at"][:10],
            "lang": i["language"],
        } for i in items]
    except Exception as e:
        log(f"GitHub 搜索失败: {e}", "ERROR")
        return []

def scout():
    log("══════ GitHub 侦察兵启动 ══════")
    recs = {}
    for domain, cfg in DOMAINS.items():
        log(f"  搜 [{domain}] topics={cfg['topics']} stars_min={cfg['stars_min']}")
        results = []
        for topic in cfg["topics"][:2]:  # 每类只搜前 2 个 topic，省 API
            results.extend(github_search(topic, cfg["stars_min"], 3))
        # 去重（按 name）
        seen = set(); unique = []
        for r in sorted(results, key=lambda x:-x["stars"]):
            if r["name"] not in seen:
                seen.add(r["name"]); unique.append(r)
        unique = unique[:5]
        recs[domain] = {
            "desc": cfg["desc"],
            "found_at": datetime.datetime.now().isoformat(),
            "projects": unique,
        }
        log(f"  [{domain}] 找到 {len(unique)} 个")
        for p in unique[:3]:
            log(f"    ⭐ {p['stars']} | {p['name']} | {p['url']}")

    # 落盘
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(recs, f, ensure_ascii=False, indent=2)
    log(f"══════ 侦察完成，写入 {REPORT_FILE} ══════")

def main():
    scout()

if __name__ == "__main__":
    main()
