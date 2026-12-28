#!/usr/bin/env python3
"""声行文档与知识库审计（只读）
发现问题时通过 role_bus 派单给清理师 / 文档管理员。
"""
import os, glob, datetime, re, sys

WORKSPACE = r"E:\OneDrive\文档\Trae-CN\default"
PROJECT = r"D:\timeplay\TimePlay"
OUT = os.path.expandvars(r"%APPDATA%\声行\docs_report.md")

# 尝试加载公共派单总线
_ROLE_BUS = None
def _load_role_bus():
    global _ROLE_BUS
    if _ROLE_BUS is not None:
        return _ROLE_BUS
    try:
        bus_path = os.path.join(WORKSPACE, ".trae", "agent-team", "scripts", "role_bus.py")
        if os.path.exists(bus_path):
            import importlib.util
            spec = importlib.util.spec_from_file_location("role_bus", bus_path)
            _ROLE_BUS = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(_ROLE_BUS)
            return _ROLE_BUS
    except Exception as e:
        print(f"  [docs_audit] role_bus 加载失败: {e}", file=sys.stderr)
    return None

def dispatch(target, severity, msg, payload=None):
    bus = _load_role_bus()
    if bus:
        return bus.dispatch(target, severity, msg, payload=payload)
    return None

SUSPICIOUS = ["本地微调", "国内首创", "完整无障碍", "完全自主", "全球领先"]
DOC_EXTS = (".md", ".docx", ".txt")
# 2026-12-29：两类不再报——
# 1) docs/参赛/ 下的申报材料：用户明确"不管申报表"，措辞本人定稿，不自动派单
# 2) docs-curator 的 SKILL.md：它本身是"反面例子清单"，举例不该算违规
SKIP_PATH_PARTS = ("参赛", "docs-curator")
# 否定式克制表述（"不是完整无障碍读屏器"/"没有本地微调模型"）本身就是正确写法
NEGATIONS = ("不是", "没有", "并非", "不宣称", "不做", "未做", "不含")


def _is_negated(text, w):
    """关键词前面 15 字内含否定词 → 属于克制表述，不算问题。"""
    idx = text.find(w)
    while idx >= 0:
        if any(n in text[max(0, idx - 15):idx] for n in NEGATIONS):
            return True
        idx = text.find(w, idx + len(w))
    return False

def list_docs(root):
    docs = []
    for pat in ("*.md", "*.docx", "*.txt"):
        docs.extend(glob.glob(os.path.join(root, pat)))
    docs.extend(glob.glob(os.path.join(root, "**", "*.md"), recursive=True))
    return sorted(set(docs))

def _in_agentteam_block(text):
    """返回 (in_block: bool, is_readme: bool, is_intro: bool, block_start, block_end)
    标记块:
      README:  <!-- AGENT_TEAM:BEGIN ... <!-- AGENT_TEAM:END -->
      Intro:   // AGENT_TEAM:BEGIN ... // AGENT_TEAM:END
    """
    patterns = [
        ("<!-- AGENT_TEAM:BEGIN", "<!-- AGENT_TEAM:END -->", "README"),
        ("// AGENT_TEAM:BEGIN", "// AGENT_TEAM:END", "ProjectIntro"),
    ]
    for begin, end, kind in patterns:
        b = text.find(begin)
        if b < 0:
            continue
        e = text.find(end, b)
        if e < 0:
            continue
        return True, kind == "README", kind == "ProjectIntro", b, e + len(end)
    return False, False, False, 0, 0


def main():
    print("=" * 50)
    print("声行文档审计")
    print("=" * 50)
    docs = []
    for root in (PROJECT,):
        if os.path.isdir(root):
            docs.extend(list_docs(root))
    print(f"\n文档数量: {len(docs)}")
    # hits: [(path, keyword, in_block: bool)]
    hits = []
    for p in docs[:80]:
        if not p.lower().endswith((".md", ".txt")):
            continue
        if any(part in p for part in SKIP_PATH_PARTS):
            continue
        try:
            if os.path.getsize(p) > 2 * 1024 * 1024:
                continue
            text = open(p, "r", encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        in_block_flag, is_readme, is_intro, block_start, block_end = _in_agentteam_block(text)
        for w in SUSPICIOUS:
            if w not in text:
                continue
            if _is_negated(text, w):
                continue   # 克制表述，不报
            # 判断该关键词是出现在标记块内还是标记块外
            # 策略：统计关键词所有出现位置，只要有至少一个落在标记块内，就给清理师也派一条
            keyword_in_block = False
            idx = 0
            while True:
                pos = text.find(w, idx)
                if pos < 0:
                    break
                if in_block_flag and block_start <= pos < block_end:
                    keyword_in_block = True
                    break
                idx = pos + len(w)
            hits.append((p, w, keyword_in_block))
            scope = "🧱标记块内" if keyword_in_block else "📄标记块外"
            print(f"  ⚠ {os.path.basename(p)} {scope} 含「{w}」")

    print(f"\n可疑用语命中: {len(hits)}")

    # ── 派单：只有关键词落在 AgentTeam 标记块内才派给清理师；标记块外一律派给文档管理员 ──
    # 这样避免循环：清理师只改自己维护的标记块内容，标记块外的措辞由文档管理员报告
    bus = _load_role_bus()
    if bus:
        existing = bus.inbox_read("清理师") + bus.inbox_read("文档管理员")
        recent_keys = {f"{r.get('target')}|{r.get('payload', {}).get('file')}|{r.get('payload', {}).get('keyword')}"
                       for r in existing if isinstance(r.get("payload"), dict)}
        dispatched = {"清理师": 0, "文档管理员": 0, "跳过": 0}
        for p, w, in_block in hits:
            basename = os.path.basename(p)
            if in_block:
                target = "清理师"
                hint = "清理师 doc-sync 时在标记块内给「关键词」加 ⚠️待核对（幂等，已加不会重复）"
            else:
                target = "文档管理员"
                hint = "标记块外措辞，非清理师管辖；文档管理员报告后人工核对"

            key = f"{target}|{basename}|{w}"
            if key in recent_keys:
                dispatched["跳过"] += 1
                continue
            dispatch(target, "warn" if in_block else "info",
                     f"文档审计：{basename}「{w}」{'🧱标记块内（清理师可自动加⚠️）' if in_block else '📄标记块外（需人工核对）'}",
                     payload={"file": basename, "keyword": w, "abs_path": p,
                              "scope": "in_block" if in_block else "out_block",
                              "hint": hint})
            dispatched[target] += 1
        print(f"  📮 派单：清理师 {dispatched['清理师']} 条 / 文档管理员 {dispatched['文档管理员']} 条 / 跳过（24h 已派）{dispatched['跳过']} 条")
    else:
        print("  ℹ role_bus 未加载，跳过派单（脚本可独立运行）")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# 文档审计报告 {datetime.datetime.now():%Y-%m-%d %H:%M}\n\n")
        f.write(f"- 文档数量: {len(docs)}\n- 可疑用语: {len(hits)}\n")
        for p, w, in_block in hits:
            scope = "🧱标记块内" if in_block else "📄标记块外"
            f.write(f"  - {os.path.basename(p)}: {w} {scope}\n")
    print(f"报告已写入 {OUT}")

if __name__ == "__main__":
    main()
