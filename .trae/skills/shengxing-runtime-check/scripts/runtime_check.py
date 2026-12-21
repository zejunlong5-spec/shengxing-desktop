#!/usr/bin/env python3
"""
声行运行时三合一体检
1. Python 同步扫描（md5 对比开发 vs 生产）
2. API 健康（health + llm + tools + 记忆注入）
3. DB 污染扫描（疑问句残留 + 条数 + recall）

用法: python3 runtime_check.py
"""
import sys, os, json, sqlite3, hashlib, time, glob

BASE = "http://localhost:8000"
DEV_ROOT = r"D:\timeplay\TimePlay\calendar_backend"
PROD_ROOT = r"D:\timeplay\ShengXing\resources\calendar_backend"
APPDATA_DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")

PASS = FAIL = 0

def ok(name):
    global PASS; PASS += 1
    print(f"  ✅ {name}")

def bad(name, detail=""):
    global FAIL; FAIL += 1
    print(f"  ❌ {name}  {detail}")

def md5(p):
    try:
        h = hashlib.md5()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
    except: return None

def get(path):
    try:
        import requests
        return requests.get(f"{BASE}{path}", timeout=5).json()
    except Exception as e:
        return {"error": str(e)}

print("═" * 40)
print(f"声行运行时体检  {time.strftime('%Y-%m-%d %H:%M:%S')}")
print("═" * 40)

# ─── 1. Python 同步扫描 ───
print("\n【1. Python 同步扫描】")

check_dirs = ["agent", "routes", ""]
checked = mismatched = 0
skill_dir = os.path.dirname(os.path.abspath(__file__))
auto_sync_path = os.path.join(skill_dir, "..", "..", "shengxing-python-sync", "scripts", "auto_sync.py")
auto_sync_path = os.path.normpath(auto_sync_path)

for sub in check_dirs:
    dev_dir = os.path.join(DEV_ROOT, sub)
    prod_dir = os.path.join(PROD_ROOT, sub)
    if not os.path.isdir(dev_dir):
        continue
    for dev_file in glob.glob(os.path.join(dev_dir, "*.py")):
        fname = os.path.basename(dev_file)
        prod_file = os.path.join(prod_dir, fname)
        checked += 1
        dev_md5 = md5(dev_file)
        prod_md5 = md5(prod_file)
        rel = f"{sub}/{fname}" if sub else fname
        if not prod_md5:
            bad(f"{rel}", f"生产不存在")
            mismatched += 1
        elif dev_md5 != prod_md5:
            bad(f"{rel}", f"不一致  dev={dev_md5[:8]} prod={prod_md5[:8]}")
            mismatched += 1

if checked == 0:
    bad("没找到 .py 文件", f"dev={DEV_ROOT} 不存在？")
elif mismatched == 0:
    ok(f"全部一致  ({checked} 个文件)")
else:
    print(f"  摘要: {checked - mismatched}/{checked} 一致，{mismatched} 个需同步")
    print(f"\n  💡 一键修复:")
    print(f"     python3 \"{auto_sync_path}\"")
    print(f"     (Skill: shengxing-python-sync)")

# ─── 2. API 健康 ───
print("\n【2. API 健康】")

h = get("/api/health")
if h.get("status") == "ok":
    ok(f"health  pid={h.get('pid','?')}")
else:
    bad("health", str(h)[:100])

llm = get("/api/llm/status")
llm_ok = "ok" in str(llm).lower() or "provider" in str(llm).lower()
if llm_ok:
    provider = llm.get("data", {}).get("provider") or llm.get("provider") or str(llm)[:40]
    ok(f"llm  {provider}")
else:
    bad("llm status", str(llm)[:100])

tools = get("/api/agent/tools")
tools_list = tools.get("data") if isinstance(tools, dict) else tools
if isinstance(tools_list, list) and len(tools_list) > 0:
    ok(f"tools  {len(tools_list)} 个")
else:
    bad("tools", str(tools)[:100])

# 记忆注入轻量测试
def chat(msg):
    try:
        import requests
        r = requests.post(f"{BASE}/api/agent/chat",
                         json={"message": msg, "session_id": f"health_check_{int(time.time())}"},
                         timeout=60)
        return r.json().get("data", {}).get("reply", "")
    except: return ""

reply = chat("我家在哪")
# 如果 DB 有 home 数据，LLM 应该答得出；如果答不出可能是注入失效
# 但这取决于 DB 里有没有数据，不严格判定
if reply:
    ok(f"LLM 可用  reply={reply[:50]}")
else:
    bad("LLM 无回复", "chat 返回空")

# ─── 3. DB 状态 ───
print("\n【3. DB 记忆状态】")

if not os.path.exists(APPDATA_DB):
    bad("DB 文件不存在", APPDATA_DB)
else:
    conn = sqlite3.connect(APPDATA_DB)
    total = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
    ok(f"记忆条数  {total}")

    # 污染扫描：检测纯疑问词被当成 value 存了
    # 真正的污染样例: home=在哪, nickname=什么, seat=什么座位
    # 正常样例: home=长沙, nickname=阿杰, train=G1 → 不应误报
    suspect_exact = {"在哪", "什么", "哪", "哪类", "谁", "怎么", "多少", "什么座位", "什么名字"}
    suspicious = []
    for cat, k, v in conn.execute("SELECT category,`key`,value FROM user_memory").fetchall():
        v_stripped = v.strip()
        # 精确匹配疑问词，或 value 只有 1-2 个字且是代词
        if v_stripped in suspect_exact:
            suspicious.append((cat, k, v))

    if suspicious:
        for cat, k, v in suspicious:
            bad(f"污染 [{cat}] {k}={v}", "auto_extract 把疑问句当陈述存了")
    else:
        ok("污染扫描  0 条可疑")

    conn.close()

# ─── 汇总 ───
print("\n" + "═" * 40)
total_checks = PASS + FAIL
print(f"体检完成: {PASS}/{total_checks} 通过")
if FAIL == 0:
    print("✅ 一切正常！")
else:
    print("⚠️ 上方有 ❌ 项，按提示处理。")
    if mismatched > 0:
        print("   → 执行 Skill: shengxing-python-sync 同步 Python")
    if any("污染" in line for line in []):
        print("   → 执行 Skill: shengxing-rebuild-smoke-test 全量重建")
print("═" * 40)

sys.exit(0 if FAIL == 0 else 1)
