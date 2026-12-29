#!/usr/bin/env python3
"""记忆测试安全包装：跑 memory_test.py 前快照，跑完恢复，避免测试数据污染真实库。

2026-12-29 加固（原来只快照/恢复 user_memory）：
1. 记忆向量表一起快照恢复（否则恢复后向量与记忆对不上，语义召回悄悄失效）。
2. 清理本次测试产生的会话与消息（memory_test.py 通过 HTTP 打到**正在运行的真实后端**，
   会把「我家在长沙123」这种假记忆写进真库、把测试对话留进 chat_messages——
   实测 2026-12-29 有一条 `home=里人克医院` 就是 E2E 会话「陪家里人克医院」被旧正则抽出来的）。
3. 只删**测试会话前缀 + 本次运行期间创建**的记录，不碰用户自己的历史。
"""
import datetime
import os
import sqlite3
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.join(HERE, "memory_test.py")
DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")

# 记忆相关的表（缺哪张就跳过哪张）
MEM_TABLES = ("user_memory", "user_memory_vec", "user_memory_vec_local")
# 测试会话前缀（memory_test.py / E2E / 电池测试用过的）
TEST_SESSION_PREFIXES = ("mem_test_%", "brand_new_%", "e2e_%", "battery_%", "smoke_%", "test_%")


def snapshot():
    conn = sqlite3.connect(DB)
    data = {}
    try:
        for table in MEM_TABLES:
            try:
                cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
                if not cols:
                    continue
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
                data[table] = (cols, rows)
            except sqlite3.Error:
                continue
        return data
    finally:
        conn.close()


def restore(data, start_ts):
    conn = sqlite3.connect(DB)
    removed_chat = 0
    try:
        for table, (cols, rows) in data.items():
            conn.execute(f"DELETE FROM {table}")
            if rows:
                placeholders = ",".join("?" * len(cols))
                conn.executemany(
                    f"INSERT INTO {table}({','.join(cols)}) VALUES({placeholders})", rows
                )
        # 清理本次测试留下的会话/消息（只删测试前缀 + 本次运行期间创建的）
        for prefix in TEST_SESSION_PREFIXES:
            try:
                cur = conn.execute(
                    "DELETE FROM chat_messages WHERE session_id LIKE ? AND created_at >= ?",
                    (prefix, start_ts),
                )
                removed_chat += cur.rowcount or 0
                conn.execute(
                    "DELETE FROM chat_sessions WHERE id LIKE ? "
                    "AND (created_at >= ? OR last_message_at >= ?)",
                    (prefix, start_ts, start_ts),
                )
            except sqlite3.Error:
                continue
        conn.commit()
    finally:
        conn.close()
    return removed_chat


def main():
    if not os.path.exists(DB):
        print(f"❌ DB 不存在: {DB}")
        sys.exit(1)

    start_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    data = snapshot()
    n_mem = len(data.get("user_memory", ([], []))[1])
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    code = 1
    try:
        r = subprocess.run([sys.executable, TEST], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300, env=env)
        print(r.stdout or "")
        if r.stderr:
            print(r.stderr)
        code = r.returncode
    finally:
        removed = restore(data, start_ts)
        print(f"已恢复快照：user_memory {n_mem} 条（含向量表 {len(data) - 1} 张），"
              f"清理测试会话消息 {removed} 条")
    sys.exit(code)


if __name__ == "__main__":
    main()
