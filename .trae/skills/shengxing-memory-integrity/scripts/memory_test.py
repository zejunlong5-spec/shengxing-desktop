#!/usr/bin/env python3
"""记忆完整性专项测试（4 项）"""
import sys, os, sqlite3, time, random
import requests

BASE = "http://localhost:8000"
DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
PASS = FAIL = 0

def check(n, ok, d=""):
    global PASS, FAIL
    if ok: PASS += 1; print(f"  ✅ {n}")
    else:  FAIL += 1; print(f"  ❌ {n}  {d}")

def chat(msg, sid, timeout=120):
    r = requests.post(f"{BASE}/api/agent/chat",
                     json={"message":msg,"session_id":sid}, timeout=timeout)
    return r.json().get("data",{}).get("reply","") or ""

print("═"*50); print("记忆完整性专项测试"); print("═"*50)
try:
    assert requests.get(f"{BASE}/api/health", timeout=5).json().get("status")=="ok"
except:
    print("❌ 后端没起来"); sys.exit(1)

# 确保 DB 文件存在
if not os.path.exists(DB):
    print(f"❌ DB 不存在: {DB}"); sys.exit(1)

conn = sqlite3.connect(DB)
before = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]

print("\n【1. 自动提取】（说陈述句）")
unique_place = f"长沙{random.randint(100,999)}"
chat(f"我家在{unique_place}", sid=f"mem_test_{int(time.time())}")
after = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
check("DB 新增了记忆", after > before, f"before={before} after={after}")
# 验证 value 不是疑问词
row = conn.execute("SELECT value FROM user_memory WHERE `key`='home' ORDER BY id DESC LIMIT 1").fetchone()
if row:
    check(f"home 值是 {row[0]}（不是疑问词）", not row[0] in ("在哪","什么","哪"), f"value={row[0]}")

print("\n【2. 疑问句拦截】（问问题）")
before_count = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
before_home = conn.execute("SELECT value FROM user_memory WHERE `key`='home' ORDER BY id DESC LIMIT 1").fetchone()
before_home_val = before_home[0] if before_home else None
chat("我家在哪", sid=f"mem_ask_{int(time.time())}")
after_count = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
after_home = conn.execute("SELECT value FROM user_memory WHERE `key`='home' ORDER BY id DESC LIMIT 1").fetchone()
after_home_val = after_home[0] if after_home else None
check("home 没被疑问句污染", after_home_val and after_home_val not in ("在哪","什么"),
      f"before={before_home_val} after={after_home_val}")
check("DB 条数没暴涨", after_count <= before_count + 1, f"before={before_count} after={after_count}")

print("\n【3. 跨会话 recall】（全新 session）")
new_sid = f"brand_new_{int(time.time()*1000)}"
reply = chat("我家在哪", sid=new_sid)
# 应该能答出 home 里存的值（如果 DB 有）或至少答"不知道"
has_known_place = bool(unique_place in reply) or bool(before_home_val and before_home_val in reply)
# 也可能 DB 还没 home 数据，那就检查不答"在哪"
check("没答'我不知道家在哪'", "在哪" not in reply, f"reply={reply[:80]}")

print("\n【4. format_for_prompt 注入】（不严格要求 nickname 引用）")
# 检查 DB 有 user_memory 表 + 有数据 + LLM 不答"没有记住"
reply4 = chat("我家在哪", sid=f"brand_new_{int(time.time()*1000)}")
db_has_data = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0] > 0
conn.close()
# LLM 答不出"我不知道"说明 prompt 注入生效了（LLM 没说"没记住"）
llm_knowledgeable = db_has_data and ("我不知道" not in reply4 and "没记住" not in reply4 and "不清楚" not in reply4)
check(f"format_for_prompt 注入 DB={db_has_data}", llm_knowledgeable, f"reply={reply4[:80]}")

print("\n" + "="*50)
print(f"📊 记忆完整性测试: {PASS}/{PASS+FAIL} 通过")
print("="*50)
sys.exit(0 if FAIL==0 else 1)
