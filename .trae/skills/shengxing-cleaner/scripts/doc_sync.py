#!/usr/bin/env python3
"""声行文档实时同步（doc-sync）

把 AgentTeam 最新事实（角色数 / Skill 数 / 守护周期 / 最近同步时间）
同步到项目 README.md 与作品介绍页 ProjectIntro.vue 的标记块内。

- 幂等：内容无变化时不写文件
- 只改 AGENT_TEAM 标记块，不触碰其他内容
- 用法: python doc_sync.py [--check]
"""
import os, re, sys, json, glob, datetime

WORKSPACE = r"E:\OneDrive\文档\Trae-CN\default"
AGENT_TEAM = os.path.join(WORKSPACE, ".trae", "agent-team")
SKILLS = os.path.join(WORKSPACE, ".trae", "skills")
PROJECT = r"D:\timeplay\TimePlay"
README = os.path.join(PROJECT, "README.md")
INTRO = os.path.join(PROJECT, "frontend", "src", "components", "ProjectIntro.vue")
STATE = os.path.expandvars(r"%APPDATA%\声行\team_live_status.json")
LOG = os.path.expandvars(r"%APPDATA%\声行\docs_sync.log")

README_BEGIN = "<!-- AGENT_TEAM:BEGIN"
README_END = "<!-- AGENT_TEAM:END -->"
INTRO_BEGIN = "// AGENT_TEAM:BEGIN"
INTRO_END = "// AGENT_TEAM:END"


def _log(msg):
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    print(line)


def collect_facts():
    """从实际目录与守护状态读取最新事实"""
    roles = len(glob.glob(os.path.join(AGENT_TEAM, "roles", "*.md")))
    skills = len([d for d in glob.glob(os.path.join(SKILLS, "*"))
                  if os.path.isdir(d)])
    interval = 60
    try:
        daemon_src = open(os.path.join(AGENT_TEAM, "scripts", "team_daemon.py"),
                          encoding="utf-8", errors="ignore").read()
        m = re.search(r"ROUND_INTERVAL\s*=\s*(\d+)", daemon_src)
        if m:
            interval = int(m.group(1))
    except Exception:
        pass
    round_no = 0
    state_updated = ""
    try:
        st = json.load(open(STATE, encoding="utf-8"))
        round_no = int(st.get("round", 0) or 0)
        state_updated = st.get("updated", "") or ""
    except Exception:
        pass
    return {
        "roles": roles,
        "skills": skills,
        "interval": interval,
        "round": round_no,
        "state_updated": state_updated,
        "synced_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


ROLE_DETAIL_TABLE = """| 经理 team_daemon | 调度总控 | 每 60s 一轮，按周期派单、写状态到 team_live_status.md / json |
| 清理师 | 整理与推送 | `--clean` 清白名单缓存 / `--organize --apply` 带 `[tag]_YYYYMMDD_` 归档 / `--doc-sync` 同步 README 与介绍页 / `--push` 双端 `git add -A → commit → push` |
| 巡警 watchdog | 只读巡检 | 每 5min 巡检后端健康 / Python 同步 / DB / crash，异常写告警日志，只读不杀进程 |
| 后端工程师 | 探测与修复 | 每 10min `backend_probe.py` 9/9 通过性探测（健康 + 4 工具 + 车站 + LLM + DB 完整性 + user_memory） |
| 前端工程师 | 静态探测 + 自动修复 | 每 30min `frontend_probe.py` 检查 dist / main-*.js / pet-*.js / electron main+preload 语法；`frontend_auto.py` 读收件箱自动修 ENCODED_APP_LAUNCH 托盘态、写 PowerShell 知识库 |
| QA 回归 | 端到端回归 | 每 30min `qa_probe.py` 6/6 通过性回归（健康 + 工具注册 + 事件 CRUD，自动删除测试事件） |
| 功能验证师 | 电脑控制 E2E | 每 30min `check_all.cjs --dry-run` 7 项轻量验证（音量/媒体/截图，不弹窗）；`--force` 手动全量 13 项（真开 6 应用） |
| 语音体验官 | 语音体检 | 每 60min 检查 ASR/TTS 成功率与延迟、音频设备错误、唤醒词日志 |
| 安全审计师 | 密钥与隐私 | 每 60min 扫描 API key 泄漏、敏感文件、Git 历史、个人记忆数据边界 |
| 发布管理员 | Patch 队列 | 每 60min 检查 patch_queue（清理师只清不改；改进先进队列，声行重启后生效）；`patch_queue.py` 自动管理 |
| 文档管理员 | 文档同步 | 每 60min 扫描 README / 介绍页与当前能力一致性；角色/Skill 事实由 doc_sync 自动同步 |
| AI 训练师 | 离线蒸馏 | 不在生产进程内训练；离线蒸馏用 shengxing-distill-route，收集对话与工具调用数据生成训练集 |
| 记忆训练师 | 记忆质量 | 每 60min 审计 user_memory 质量、挖掘新记忆候选、评估 recall 命中率 |
| 优化师 | 侦察与巡检 | 每 60min `optimizer_probe.py` 3/3 巡检（patch_queue / Git remote / training）；每 6h 加 GitHub 侦察 |
| 角色守护 | 自动修复 | 每 15min `role_guardian.py --fix` 补知识库入口、刷新快照 |
| architect 架构师 | 闭环设计 + 自动修复 | `architect_auto.py` 读收件箱自动写 DEV_COOKBOOK.md + DAEMON_SPEC.md；维护 daemon 三 auto 闭环（frontend_auto/architect_auto/func_check_auto）、pythonw.exe 无窗口、HKCU Run 开机自启规范 |"""

SCHEDULE_TABLE = """| 每 1 轮（60s） | 经理刷新 team_live_status.md / json |
| 每 5 轮（5min） | 巡警 patrol.py 只读巡检 + daemon_guard.py 自愈 |
| 每 10 轮（10min） | 清理师 `--clean` 安全清理 + backend_probe.py 后端探测 |
| 每 15 轮（15min） | role_guardian.py --fix 自动修复 |
| 每 30 轮（30min） | 清理师 `--organize --apply` + `--doc-sync` + `--push` 双端；frontend_probe.py + qa_probe.py 前端/QA 回归；**check_all.cjs --dry-run 功能验证（7 项不弹窗）；frontend_auto/architect_auto/func_check_auto 三 auto 自动处理派单** |
| 每 60 轮（60min） | 语音/安全/发布/文档/AI训练/记忆训练/优化师全量巡检 |
| 每 360 轮（6h） | github_scout.py GitHub 项目侦察 |
| 每 720 轮（12h） | query_trains / query_flights / memory_test_safe.py 火车/机票/记忆端到端检查 |"""

def build_readme_block(f):
    return (
        f"{README_BEGIN}（由 cleaner.py --doc-sync 自动维护，勿手改） -->\n"
        f"## AgentTeam 协作开发体系\n\n"
        f"声行的开发与运维由一套 **{f['roles']} 角色 × {f['skills']} Skill** 的 AgentTeam 实时协同体系承担，不靠人工逐项触发：\n\n"
        f"### 能力概览\n\n"
        f"| 能力 | 说明 |\n"
        f"|------|------|\n"
        f"| {f['roles']} 个角色 | 经理 / 清理师 / 巡警 / 后端 / 前端 / QA / 功能验证 / 语音 / 安全 / 发布 / 文档 / AI 训练 / 记忆训练 / 优化师 / 角色守护 / architect |\n"
        f"| 实时守护 | `team_daemon.py` 每 {f['interval']}s 一轮，**pythonw.exe 零窗口**，HKCU Run 开机自启 |\n"
        f"| 三 auto 闭环 | daemon 每 30 轮调 `frontend_auto.py` / `architect_auto.py` / `func_check_auto.py` 读 `role_inbox/*.jsonl` 自动修复 + 写知识库 + 清派单 |\n"
        f"| 无弹窗保障 | 功能验证师 `check_all.cjs --dry-run` 默认跳过 open_app（7 项轻量），手动 `--force` 才真开应用 |\n"
        f"| 共享知识库 | `team_knowledge_base.md` 统一事实与铁律；`role_inbox/` 异常派单（role_bus.py 多进程安全追加），`team_events.jsonl` 事件流 |\n"
        f"| 安全边界 | 后台巡检只读、不杀进程；改进先入 `patch_queue`，声行软件重启后生效；清理师只清白名单缓存 |\n"
        f"| 双端同步 | 每 30min 自动 `git add -A → commit → push` 到 GitHub 与 Gitee |\n"
        f"| 文档同步 | 每 30min 自动把角色/Skill 数、守护轮次同步到本 README 与作品介绍页（最近同步 {f['synced_at']}，守护第 {f['round']} 轮） |\n\n"
        f"### {f['roles']} 角色分工明细\n\n"
        f"| 角色 | 定位 | 具体职责 / 产出 |\n"
        f"|------|------|----------------|\n"
        f"{ROLE_DETAIL_TABLE}\n\n"
        f"### 守护调度周期\n\n"
        f"| 触发 | 任务 |\n"
        f"|------|------|\n"
        f"{SCHEDULE_TABLE}\n\n"
        f"AgentTeam 编排文件位于工作区 `.trae/agent-team/`（`COORDINATOR.md` / `roles/` / `scripts/`），各角色专属 Skill 在 `.trae/skills/`。\n"
        f"{README_END}"
    )


def build_intro_block(f):
    return (
        f"{INTRO_BEGIN}（由 cleaner.py --doc-sync 自动维护，勿手改）\n"
        f"const agentTeam = {{ roles: {f['roles']}, skills: {f['skills']}, "
        f"intervalSec: {f['interval']}, round: {f['round']}, "
        f"updatedAt: '{f['synced_at']}' }}\n"
        f"{INTRO_END}"
    )


def _replace_block(text, begin, end, new_block):
    """用 new_block 替换 begin...end 标记块；找不到标记返回 None"""
    b = text.find(begin)
    if b < 0:
        return None
    e = text.find(end, b)
    if e < 0:
        return None
    e += len(end)
    return text[:b] + new_block + text[e:]


def _apply_issue_flags(block_text, issues, file_target):
    """在标记块里把可疑关键词换成 关键词⚠️待核对。
    issues: [{"file": "README.md", "keyword": "国内首创"}, ...]
    注意：不会把已标记的再标一次（幂等）。
    """
    if not issues:
        return block_text
    for iss in issues:
        if iss.get("file") != file_target:
            continue
        kw = iss.get("keyword", "").strip()
        if not kw:
            continue
        # 避免重复标记：已经有 ⚠️ 的跳过
        if f"{kw}⚠️" in block_text or f"{kw} ⚠️" in block_text:
            continue
        # 只标记 block 里出现的实例（不跨标记块）
        block_text = block_text.replace(kw, f"{kw}⚠️待核对")
    return block_text


def sync_docs(apply=True, inbox_issues=None):
    """同步 README 与 ProjectIntro 的 AgentTeam 标记块。
    inbox_issues: 可选 list，来自角色收件箱的文档问题，用于给可疑词加 ⚠️。
    返回 (changed_files, facts)。
    """
    inbox_issues = inbox_issues or []
    f = collect_facts()
    changed = []

    # 1) README.md
    if os.path.isfile(README):
        text = open(README, encoding="utf-8").read()
        new_block = build_readme_block(f)
        new_block = _apply_issue_flags(new_block, inbox_issues, "README.md")
        updated = _replace_block(text, README_BEGIN, README_END, new_block)
        if updated is None:
            _log("README.md 缺少 AGENT_TEAM 标记块，跳过")
        elif updated != text:
            changed.append("README.md")
            if apply:
                open(README, "w", encoding="utf-8").write(updated)
                _log("README.md AgentTeam 区块已更新" +
                     (" (含⚠️可疑词标记)" if any(i.get("file") == "README.md" for i in inbox_issues) else ""))
        else:
            _log("README.md 已是最新")
    else:
        _log(f"README 不存在: {README}")

    # 2) ProjectIntro.vue
    if os.path.isfile(INTRO):
        text = open(INTRO, encoding="utf-8").read()
        new_block = build_intro_block(f)
        new_block = _apply_issue_flags(new_block, inbox_issues, "ProjectIntro.vue")
        updated = _replace_block(text, INTRO_BEGIN, INTRO_END, new_block)
        if updated is None:
            _log("ProjectIntro.vue 缺少 AGENT_TEAM 标记块，跳过")
        elif updated != text:
            changed.append("ProjectIntro.vue")
            if apply:
                open(INTRO, "w", encoding="utf-8").write(updated)
                _log("ProjectIntro.vue AgentTeam 区块已更新" +
                     (" (含⚠️可疑词标记)" if any(i.get("file") == "ProjectIntro.vue" for i in inbox_issues) else ""))
        else:
            _log("ProjectIntro.vue 已是最新")
    else:
        _log(f"ProjectIntro.vue 不存在: {INTRO}")

    _log(f"doc-sync 完成：变更 {len(changed)} 个文件 {changed} | "
         f"角色 {f['roles']} / Skill {f['skills']} / 周期 {f['interval']}s / 第 {f['round']} 轮")
    return changed, f


if __name__ == "__main__":
    check_only = "--check" in sys.argv
    sync_docs(apply=not check_only)
