#!/usr/bin/env python3
"""人工智能训练师状态体检（只读 + 可选生成样本）
用法: python3 trainer_status.py [--build]
"""
import os, sys, sqlite3, datetime, json, glob

DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
TRAIN = r"D:\timeplay\TimePlay\calendar_backend\training"
OUT = os.path.expandvars(r"%APPDATA%\声行\ai_trainer_report.md")

def db_stats():
    if not os.path.exists(DB):
        return {}
    conn = sqlite3.connect(DB)
    out = {}
    for t in ("chat_sessions", "chat_messages", "user_memory", "voice_metrics"):
        try:
            out[t] = conn.execute(f"SELECT COUNT(*) FROM [{t}]").fetchone()[0]
        except Exception:
            out[t] = None
    conn.close()
    return out

def build_samples(limit=200):
    if not os.path.exists(DB):
        print("DB 不存在，无法生成样本")
        return 0
    conn = sqlite3.connect(DB)
    rows = []
    try:
        rows = conn.execute(
            "SELECT content, role FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    except Exception as e:
        print(f"读取 chat_messages 失败: {e}")
    conn.close()
    out_dir = os.path.join(TRAIN, "data")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, "trainer_samples.jsonl")
    n = 0
    with open(out_file, "w", encoding="utf-8") as f:
        for content, role in reversed(rows):
            if not content:
                continue
            f.write(json.dumps({"role": role or "user", "content": content},
                               ensure_ascii=False) + "\n")
            n += 1
    print(f"已写入 {n} 条样本 -> {out_file}")
    return n

def main():
    stats = db_stats()
    print("=== AI 训练师体检 ===")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print("\n=== 训练目录 ===")
    if os.path.isdir(TRAIN):
        for sub in ("data", "saves", "output"):
            p = os.path.join(TRAIN, sub)
            if os.path.isdir(p):
                files = glob.glob(os.path.join(p, "**", "*"), recursive=True)
                files = [x for x in files if os.path.isfile(x)]
                print(f"  {sub}: {len(files)} 个文件")
            else:
                print(f"  {sub}: 不存在")
        print(f"  LLaMA-Factory: {'有' if os.path.isdir(os.path.join(TRAIN, 'LLaMA-Factory')) else '未发现'}")
    else:
        print("  训练目录不存在")
    print("\n=== 说明 ===")
    print("  在线安全优化走 patch_queue（声行软件重启后生效）")
    print("  离线蒸馏用 shengxing-distill-route，不在生产进程内训练")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# AI 训练师报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 数据统计: {stats}\n")
        f.write("- 在线优化: 仅 patch_queue，重启声行生效\n")
        f.write("- 离线训练: shengxing-distill-route\n")

    if "--build" in sys.argv:
        build_samples()

if __name__ == "__main__":
    main()
