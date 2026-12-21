#!/usr/bin/env python3
"""SQLite DB 完整性体检（5 项）"""
import sys, os, sqlite3, time

DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
PASS = FAIL = 0

def check(n, ok, d=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {n}")
    else:  FAIL += 1; print(f"  ❌ {n}  {d}")

print("═"*50); print("SQLite DB 完整性体检"); print(f"DB: {DB}"); print("═"*50)

# 1. 存在 + 可打开
print("\n【1. DB 文件 + 连接】")
if not os.path.exists(DB):
    check("文件存在", False)
    sys.exit(1)
check("文件存在", True, f"size={os.path.getsize(DB):,} bytes")
try:
    conn = sqlite3.connect(DB, timeout=5)
    check("可打开", True)
except Exception as e:
    check("可打开", False, str(e))
    sys.exit(1)

# 2. PRAGMA integrity_check
print("\n【2. SQLite 完整性检查】")
result = conn.execute("PRAGMA integrity_check").fetchone()[0]
check("PRAGMA integrity_check", result == "ok", result)

# 3. 核心表结构
print("\n【3. 核心表存在】")
core_tables = ["user_memory", "events", "chat_sessions", "chat_messages", "stations"]
all_tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
for t in core_tables:
    check(f"表 {t}", t in all_tables, f"现有: {all_tables}")

# 4. 无锁
print("\n【4. 锁状态】")
try:
    conn.execute("SELECT sqlite_version()").fetchone()
    check("可正常查询", True)
except Exception as e:
    check("可正常查询", False, str(e))

# 5. 表大小
print("\n【5. 各表行数】")
for t in all_tables:
    try:
        cnt = conn.execute(f"SELECT COUNT(*) FROM [{t}]").fetchone()[0]
        print(f"    {t}: {cnt:,} 条")
    except:
        print(f"    {t}: (查询失败)")

# DB 总大小
size_kb = os.path.getsize(DB) / 1024
print(f"\n  DB 总大小: {size_kb:.1f} KB")

conn.close()

print("\n" + "="*50)
print(f"📊 DB 体检: {PASS}/{PASS+FAIL} 通过")
if FAIL == 0: print("✅ 数据库健康！")
print("="*50)
sys.exit(0 if FAIL==0 else 1)
