#!/usr/bin/env python3
"""记忆测试安全包装：跑 memory_test.py 前快照 user_memory，跑完恢复，避免测试数据污染"""
import os, sys, sqlite3, subprocess, time

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.join(HERE, "memory_test.py")
DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")

def snapshot():
    conn = sqlite3.connect(DB)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_memory)").fetchall()]
        rows = conn.execute("SELECT * FROM user_memory").fetchall()
        return cols, rows
    finally:
        conn.close()

def restore(cols, rows):
    conn = sqlite3.connect(DB)
    try:
        conn.execute("DELETE FROM user_memory")
        placeholders = ",".join("?" * len(cols))
        conn.executemany(f"INSERT INTO user_memory({','.join(cols)}) VALUES({placeholders})", rows)
        conn.commit()
    finally:
        conn.close()

def main():
    cols, rows = snapshot()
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
        restore(cols, rows)
        print(f"已恢复 user_memory 快照（{len(rows)} 条）")
    sys.exit(code)

if __name__ == "__main__":
    main()
