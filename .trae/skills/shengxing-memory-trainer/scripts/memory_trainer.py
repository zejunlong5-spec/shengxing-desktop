#!/usr/bin/env python3
"""记忆训练大师：全量历史对话挖掘 + 审计 + 可选写入
用法: python3 memory_trainer.py [--apply]
"""
import os, sys, sqlite3, re, datetime, json

DB = os.path.expandvars(r"%APPDATA%\声行\calendar.db")
OUT = os.path.expandvars(r"%APPDATA%\声行\memory_trainer_report.md")

# 疑问句拦截（与生产 auto_extract 一致）
QUESTION = re.compile(r"[\?？]|(?:吗|呢|什么|哪|怎么|多少|几(?:个|点)?|有没有|是不是|好不好|想知道)")
# 测试污染值（冒烟/测试留下的，如 长沙833、测试427）
TEST_VALUE = re.compile(r"(?:\d{2,}$|测试)")

PATTERNS = [
    ("location", "home", re.compile(r"(?:我家|家)(?:在|住(?:在|于)?|是|就是)?\s*([^\s，。！？]{2,15})")),
    ("location", "work", re.compile(r"(?:我)?(?:上班|工作)(?:在|于|是)?\s*([^\s，。！？]{2,15})")),
    ("location", "school", re.compile(r"(?:我)?(?:上学|学校)(?:在|于|是)?\s*([^\s，。！？]{2,15})")),
    ("person", "nickname", re.compile(r"(?:以后叫我|叫我|我叫)\s*([^\s，。！？]{1,6})(?:就好|就行|好了)?")),
    ("route", "train", re.compile(r"(?:常坐|经常坐|习惯坐|常乘|经常乘)\s*([GgDd][0-9]{1,4})\s*次?")),
    ("preference", "seat", re.compile(r"(?:我|我是|我会)(?:喜欢|偏好|倾向)(?:坐|选)?([^\s，。！？]{2,15})(?:的位置|座位|的座位)?")),
    ("location", "hangout", re.compile(r"(?:常去|经常去|常到)([^\s，。！？]{2,15})")),
]
# 导航习惯：在A（准备/要）骑车/步行/走路/开车去B
NAV_RE = re.compile(r"(?:在|从)([^\s，。！？]{2,20}?)\s*(?:准备|要)?(?:骑车|步行|走路|开车)去\s*([^\s，。！？]{2,15})")

def audit(conn):
    print("=== 记忆审计 ===")
    rows = conn.execute("SELECT category,`key`,value FROM user_memory").fetchall()
    print(f"  总条数: {len(rows)}")
    bad = [r for r in rows if not r[2] or len(r[2].strip()) < 2 or r[2].strip() in ("在哪", "什么")]
    if bad:
        print(f"  ⚠ 可疑条目 {len(bad)}:")
        for r in bad[:10]:
            print(f"    [{r[0]}] {r[1]}={r[2]}")
    else:
        print("  无过短/疑问词污染条目")
    test_like = [r for r in rows if TEST_VALUE.search(r[2] or "")]
    if test_like:
        print(f"  ⚠ 疑似测试残留 {len(test_like)} 条:")
        for r in test_like:
            print(f"    [{r[0]}] {r[1]}={r[2]}")
    return rows

def mine(conn):
    """从全量历史用户消息挖掘候选，按 频次优先 / 首次出现 选择"""
    rows = conn.execute(
        "SELECT content FROM chat_messages WHERE role IN ('user','human') ORDER BY id").fetchall()
    stats = {"messages": len(rows), "skipped_question": 0, "skipped_test": 0}
    counts = {}   # (cat,key) -> {value: [count, first_idx, last_idx]}
    for idx, (content,) in enumerate(rows):
        if not content:
            continue
        if QUESTION.search(content):
            stats["skipped_question"] += 1
            continue
        found = []
        for cat, key, pat in PATTERNS:
            m = pat.search(content)
            if m:
                found.append((cat, key, m.group(1).strip()))
        for m in NAV_RE.finditer(content):
            found.append(("location", "frequent_start", m.group(1).strip()))
            found.append(("location", "hangout", m.group(2).strip()))
        for cat, key, val in found:
            val = val.strip(" ，。！？")
            val = re.sub(r"^(?:要|我|现在|在|从)+", "", val)  # 去掉"要在/我现在要/在"这类前缀
            if len(val) < 2 or TEST_VALUE.search(val):
                stats["skipped_test"] += 1
                continue
            d = counts.setdefault((cat, key), {})
            if val not in d:
                d[val] = [0, idx, idx]
            d[val][0] += 1
            d[val][2] = idx
    chosen = {}
    for (cat, key), vals in counts.items():
        # 频次高优先；同频取最早出现
        best = sorted(vals.items(), key=lambda kv: (-kv[1][0], kv[1][1]))[0][0]
        chosen[(cat, key)] = {"value": best, "count": vals[best][0], "candidates": len(vals)}
    return chosen, stats

def main():
    if not os.path.exists(DB):
        print(f"DB 不存在: {DB}")
        sys.exit(1)
    conn = sqlite3.connect(DB)
    audit(conn)
    chosen, stats = mine(conn)
    print(f"\n=== 历史对话挖掘（{stats['messages']} 条用户消息）===")
    print(f"  跳过疑问句 {stats['skipped_question']} 条，跳过测试值 {stats['skipped_test']} 次")
    for (cat, key), info in chosen.items():
        print(f"  [{cat}] {key} = {info['value']}  (出现 {info['count']} 次 / 候选 {info['candidates']} 个)")

    apply = "--apply" in sys.argv
    if apply and chosen:
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        changed = 0
        for (cat, key), info in chosen.items():
            cur = conn.execute("SELECT value FROM user_memory WHERE user_id='default' AND category=? AND `key`=?",
                               (cat, key)).fetchone()
            if cur:
                if cur[0] != info["value"]:
                    conn.execute("UPDATE user_memory SET value=?, updated_at=? WHERE user_id='default' AND category=? AND `key`=?",
                                 (info["value"], now, cat, key))
                    print(f"  ✏ 更新 [{cat}] {key}: {cur[0]} -> {info['value']}")
                    changed += 1
            else:
                conn.execute("INSERT INTO user_memory(user_id,category,`key`,value,created_at,updated_at) VALUES('default',?,?,?,?,?)",
                             (cat, key, info["value"], now, now))
                print(f"  ➕ 新增 [{cat}] {key} = {info['value']}")
                changed += 1
        conn.commit()
        print(f"\n已写入 {changed} 条变更")
    elif chosen:
        print("\n（只读模式，加 --apply 才写入）")

    total = conn.execute("SELECT COUNT(*) FROM user_memory").fetchone()[0]
    print(f"当前记忆总数: {total}")
    conn.close()

    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 记忆训练报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 扫描历史用户消息: {stats['messages']}\n")
        f.write(f"- 候选 {len(chosen)} 条，当前记忆总数 {total}\n\n")
        for (cat, key), info in chosen.items():
            f.write(f"- [{cat}] {key} = {info['value']} (出现 {info['count']} 次)\n")

if __name__ == "__main__":
    main()
