#!/usr/bin/env python3
"""团队经理状态看板（只读）"""
import os, sys, json, subprocess, datetime, urllib.request

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
# scripts -> shengxing-team-manager -> skills -> .trae -> agent-team
TRAE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AGENT_TEAM = os.path.join(TRAE_DIR, "agent-team")
VERIFY = os.path.join(AGENT_TEAM, "scripts", "verify_team.py")
QUEUE = os.path.join(AGENT_TEAM, "patch_queue", "pending.json")
OUT = os.path.join(APPDATA, "team_status.md")

def backend():
    try:
        with urllib.request.urlopen("http://localhost:8000/api/health", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
            return f"OK pid={d.get('pid')}"
    except Exception as e:
        return f"未运行 ({e})"

def patrol():
    p = os.path.join(APPDATA, "patrol_report.log")
    if not os.path.exists(p):
        return "无巡检日志"
    age = (datetime.datetime.now().timestamp() - os.path.getmtime(p)) / 60
    return f"最后更新 {age:.0f} 分钟前"

def queue_count():
    if not os.path.exists(QUEUE):
        return 0
    try:
        return len(json.load(open(QUEUE, "r", encoding="utf-8")))
    except Exception:
        return -1

def main():
    print("=" * 56)
    print(f"声行 AgentTeam 经理看板  {datetime.datetime.now():%Y-%m-%d %H:%M}")
    print("=" * 56)
    print(f"后端: {backend()}")
    print(f"巡警: {patrol()}")
    print(f"Patch 队列: {queue_count()} 项待应用")

    print("\n--- 绑定验证 ---")
    try:
        r = subprocess.run([sys.executable, VERIFY], capture_output=True, text=True, timeout=30)
        last = [l for l in r.stdout.splitlines() if "结果:" in l or "失败" in l]
        print("  " + (" / ".join(last) if last else f"exit={r.returncode}"))
    except Exception as e:
        print(f"  验证异常: {e}")

    print("\n--- 各角色在岗 ---")
    roles = {
        "架构师": "shengxing-runtime-check / db-integrity",
        "后端": "query-train / query-flight / schedule / memory",
        "前端": "build-verify / asr-diagnose",
        "QA": "rebuild-smoke-test",
        "审校": "crash-triage / knowledge-base",
        "优化师": "watchdog / distill-route",
        "清理师": "shengxing-cleaner",
        "AI训练师": "shengxing-ai-trainer",
        "记忆训练师": "shengxing-memory-trainer",
        "语音体验官": "shengxing-voice-check",
        "安全审计师": "shengxing-security-audit",
        "发布管理员": "shengxing-release-manager",
        "文档管理员": "shengxing-docs-curator",
        "经理": "shengxing-team-manager",
    }
    for name, skills in roles.items():
        print(f"  {name}: {skills}")

    os.makedirs(APPDATA, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 团队状态 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 后端: {backend()}\n- 巡警: {patrol()}\n- Patch 队列: {queue_count()} 项\n")
    print(f"\n看板已写入 {OUT}")

if __name__ == "__main__":
    main()
