#!/usr/bin/env python3
"""团队历史情报摘要：让所有角色从历史对话/测试/报告中熟悉工作流程"""
import os, sqlite3, glob, datetime, json

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
DB = os.path.join(APPDATA, "calendar.db")
OUT = os.path.join(APPDATA, "team_history_digest.md")
BACKEND = r"D:\timeplay\TimePlay\calendar_backend"
WORKSPACE = r"E:\OneDrive\文档\Trae-CN\default"

REPORTS = ["patrol_report.log", "cleaner_report.log", "ai_trainer_report.md",
           "memory_trainer_report.md", "team_status.md", "voice_report.md",
           "security_report.md", "release_report.md", "docs_report.md",
           "github_recommendations.json"]

def main():
    lines = [f"# 团队历史情报摘要 {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
    if os.path.exists(DB):
        conn = sqlite3.connect(DB)
        sess = conn.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0]
        msgs = conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0]
        roles = conn.execute("SELECT role, COUNT(*) FROM chat_messages GROUP BY role").fetchall()
        mem = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
        recent = conn.execute("SELECT content FROM chat_messages WHERE role='user' ORDER BY id DESC LIMIT 8").fetchall()
        conn.close()
        lines += ["## 历史对话", f"- 会话数: {sess}", f"- 消息总数: {msgs}",
                  "- 角色分布: " + ", ".join(f"{r}={c}" for r, c in roles),
                  f"- 长期记忆: {mem} 条", "- 最近用户消息:"]
        for (c,) in recent:
            lines.append("  - " + (c or "").strip()[:80])
    else:
        lines.append("## 历史对话\n- DB 不存在")

    tests = glob.glob(os.path.join(BACKEND, "tests", "*.py"))
    logs = glob.glob(os.path.join(BACKEND, "training", "*.log"))
    docs = glob.glob(os.path.join(WORKSPACE, "*.md")) + glob.glob(os.path.join(WORKSPACE, "*.docx"))
    lines += ["", "## 历史测试与资料",
              f"- 后端测试文件: {len(tests)} 个 ({BACKEND}\\tests)",
              f"- 训练日志: {len(logs)} 个 ({BACKEND}\\training)",
              f"- 工作区文档: {len(docs)} 个"]

    lines += ["", "## 历史报告"]
    for name in REPORTS:
        p = os.path.join(APPDATA, name)
        if os.path.exists(p):
            t = datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
            lines.append(f"- {name} (更新 {t})")
        else:
            lines.append(f"- {name} (暂无)")

    text = "\n".join(lines) + "\n"
    os.makedirs(APPDATA, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    print(f"已写入 {OUT}")

if __name__ == "__main__":
    main()
