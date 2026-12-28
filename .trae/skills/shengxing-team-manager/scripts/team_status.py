#!/usr/bin/env python3
"""团队经理看板 + 派单分诊（2026-12-28 升级版）

原版只打印「后端/巡警/Patch 队列」三行，从不看 role_inbox，导致几百条告警
只进不出、无人分诊无人催办。本版补上经理真正该做的四件事：

  1) 各角色收件箱积压统计
  2) 按问题聚类去重（去时间戳/数字/PID），算出真实问题数
  3) 规则分诊：噪音 / 验证脚本自身调用错误 / 产品问题 / 待人工判定
  4) 输出 team_manager_digest.md（每轮覆盖，不膨胀）并写催办

红线：只分类、只催办、只写报告；绝不自动改源码、绝不重新打包。
"""
import os
import re
import sys
import json
import datetime
import subprocess
import urllib.request
import collections

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
TRAE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AGENT_TEAM = os.path.join(TRAE_DIR, "agent-team")
VERIFY = os.path.join(AGENT_TEAM, "scripts", "verify_team.py")
QUEUE = os.path.join(AGENT_TEAM, "patch_queue", "pending.json")
OUT = os.path.join(APPDATA, "team_status.md")
DIGEST = os.path.join(APPDATA, "team_manager_digest.md")
INBOX = os.path.join(APPDATA, "role_inbox")

NOISE = [
    ("后端未运行误报", re.compile(r"后端健康.*连不上|Max retries exceeded|HTTPConnectionPool")),
    ("外部服务限流", re.compile(r"外部限流|news/hotspots")),
    ("版本落后（预期）", re.compile(r"版本落后")),
]
SCRIPT_BUG = [
    ("验证脚本调错接口/参数", re.compile(r'loc":\["(query|body|path)"|Not Found|missing')),
]
PRODUCT = [
    ("导航附近搜索无结果", re.compile(r"附近搜索.*pois=0|pois=0")),
    ("地理编码失败", re.compile(r"地理编码.*source=none")),
    ("接口超时", re.compile(r"timeout", re.I)),
    ("crash 日志新错误", re.compile(r"crash 新错误|crash\.log.*关键词")),
    ("功能验证失败", re.compile(r"功能验证师.*失败")),
]


def backend():
    try:
        with urllib.request.urlopen("http://localhost:8000/api/health", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
            return "OK pid=%s" % d.get("pid")
    except Exception as e:
        return "未运行 (%s)" % str(e)[:40]


def patrol():
    p = os.path.join(APPDATA, "patrol_report.log")
    if not os.path.exists(p):
        return "无巡检日志"
    age = (datetime.datetime.now().timestamp() - os.path.getmtime(p)) / 60
    return "最后更新 %.0f 分钟前" % age


def queue_count():
    if not os.path.exists(QUEUE):
        return 0
    try:
        return len(json.load(open(QUEUE, "r", encoding="utf-8")))
    except Exception:
        return -1


def norm(msg):
    m = re.sub(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", "", msg)
    m = re.sub(r"\b\d+\b", "N", m)
    m = re.sub(r"\s+", " ", m).strip()
    return m[:120]


def classify(msg):
    for name, pat in NOISE:
        if pat.search(msg):
            return "噪音", name
    for name, pat in SCRIPT_BUG:
        if pat.search(msg):
            return "验证脚本自身问题", name
    if re.search(r"文档审计|标记块外", msg):
        return "文档措辞需人工改", "文档审计"
    for name, pat in PRODUCT:
        if pat.search(msg):
            return "产品问题", name
    return "待人工判定", ""


def scan_inbox():
    boxes = []
    if not os.path.isdir(INBOX):
        return boxes
    for fn in sorted(os.listdir(INBOX)):
        if not fn.endswith(".jsonl"):
            continue
        path = os.path.join(INBOX, fn)
        rows = []
        bad = 0
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        bad += 1
        except Exception:
            continue
        mt = datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%m-%d %H:%M")
        boxes.append({"role": fn[:-6], "count": len(rows), "bad": bad, "mtime": mt, "rows": rows})
    boxes.sort(key=lambda b: b["count"], reverse=True)
    return boxes


def triage(boxes):
    clusters = {}   # key -> dict
    order = []
    for b in boxes:
        for r in b["rows"]:
            msg = r.get("msg") or ""
            k = norm(msg)
            if not k:
                continue
            c = clusters.get(k)
            if c is None:
                cat, sub = classify(msg)
                c = {"n": 0, "roles": set(), "cat": cat, "sub": sub, "sample": msg.strip()[:110]}
                clusters[k] = c
                order.append(k)
            c["n"] += 1
            c["roles"].add(b["role"])
    return [clusters[k] for k in order]


def render_digest(boxes, clusters):
    total = sum(b["count"] for b in boxes)
    bycat = collections.Counter(c["cat"] for c in clusters)
    cnt_bycat = collections.Counter()
    for c in clusters:
        cnt_bycat[c["cat"]] += c["n"]

    L = []
    L.append("# 团队经理分诊报告 %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    L.append("")
    L.append("- 收件箱积压合计 **%d 条**，去重后 **%d 类**问题" % (total, len(clusters)))
    for cat in ("噪音", "验证脚本自身问题", "文档措辞需人工改", "产品问题", "待人工判定"):
        if cat in cnt_bycat:
            L.append("- %s：%d 类 / %d 条" % (cat, bycat[cat], cnt_bycat[cat]))
    L.append("")
    L.append("## 积压总览")
    L.append("")
    L.append("| 角色 | 条数 | 最后写入 |")
    L.append("|---|---|---|")
    for b in boxes:
        L.append("| %s | %d | %s |" % (b["role"], b["count"], b["mtime"]))
    L.append("")
    L.append("## 去重后问题分诊（按次数）")
    L.append("")
    L.append("| 次数 | 分类 | 摘要 | 归属 |")
    L.append("|---|---|---|---|")
    for c in sorted(clusters, key=lambda x: x["n"], reverse=True):
        L.append("| %d | %s | %s | %s |" % (c["n"], c["cat"], c["sample"].replace("|", "/"), ",".join(sorted(c["roles"]))))
    L.append("")
    L.append("## 经理意见")
    L.append("")
    if not clusters:
        L.append("- 收件箱干净，无待办。")
    else:
        noise_n = cnt_bycat.get("噪音", 0)
        script_n = cnt_bycat.get("验证脚本自身问题", 0)
        doc_n = cnt_bycat.get("文档措辞需人工改", 0)
        prod_n = cnt_bycat.get("产品问题", 0)
        L.append("- 噪音 %d 条（声行未运行误报、外部限流）→ 可直接销单，不占人工。" % noise_n)
        L.append("- 验证脚本自身问题 %d 条 → 要改的是验证脚本的接口路径/参数，不是产品功能。" % script_n)
        L.append("- 文档措辞 %d 条 → 申报材料里的绝对化表述（国内首创/完整无障碍/完全自主），需人工改写。" % doc_n)
        L.append("- 产品问题 %d 条 → 需人工确认后决定是否修复，冻结期不自动改源码。" % prod_n)
        rest = total - noise_n - script_n - doc_n - prod_n
        if rest > 0:
            L.append("- 其余 %d 条待人工判定。" % rest)
        L.append("")
        L.append("## 催办")
        L.append("")
        for b in boxes:
            if b["count"] > 0:
                L.append("- @%s：积压 %d 条，请在下一轮前处理或销单。" % (b["role"], b["count"]))
    L.append("")
    L.append("_本报告每轮覆盖生成，仅供分诊与催办；经理无权自动改代码或重打包。_")
    return "\n".join(L), total, len(clusters), cnt_bycat


def main():
    print("=" * 56)
    print("声行 AgentTeam 经理看板  %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    print("=" * 56)
    print("后端: %s" % backend())
    print("巡警: %s" % patrol())
    print("Patch 队列: %d 项待应用" % queue_count())

    boxes = scan_inbox()
    clusters = triage(boxes)
    digest, total, ncluster, cnt_bycat = render_digest(boxes, clusters)

    print("\n--- 派单分诊 ---")
    print("积压 %d 条 / 去重 %d 类" % (total, ncluster))
    for cat in ("噪音", "验证脚本自身问题", "文档措辞需人工改", "产品问题", "待人工判定"):
        if cnt_bycat.get(cat):
            print("  %s: %d 条" % (cat, cnt_bycat[cat]))
    top = sorted(clusters, key=lambda x: x["n"], reverse=True)[:5]
    for c in top:
        print("  [%dx] %s | %s" % (c["n"], c["cat"], c["sample"][:60]))

    print("\n--- 绑定验证 ---")
    try:
        r = subprocess.run([sys.executable, VERIFY], capture_output=True, text=True, timeout=30)
        last = [l for l in r.stdout.splitlines() if "结果:" in l or "失败" in l]
        print("  " + (" / ".join(last) if last else "exit=%s" % r.returncode))
    except Exception as e:
        print("  验证异常: %s" % e)

    os.makedirs(APPDATA, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# 团队状态 %s\n\n" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
        f.write("- 后端: %s\n" % backend())
        f.write("- 巡警: %s\n" % patrol())
        f.write("- Patch 队列: %d 项\n" % queue_count())
        f.write("- 收件箱积压: %d 条（去重 %d 类）\n" % (total, ncluster))
        f.write("- 分诊明细见 team_manager_digest.md\n")
    with open(DIGEST, "w", encoding="utf-8") as f:
        f.write(digest + "\n")

    print("\n看板已写入 %s" % OUT)
    print("经理分诊: 积压 %d 条 / 去重 %d 类 / 噪音 %d / 脚本 %d / 文档 %d / 产品 %d" % (
        total, ncluster, cnt_bycat.get("噪音", 0),
        cnt_bycat.get("验证脚本自身问题", 0), cnt_bycat.get("文档措辞需人工改", 0),
        cnt_bycat.get("产品问题", 0)))


if __name__ == "__main__":
    main()
