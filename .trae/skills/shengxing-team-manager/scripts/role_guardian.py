#!/usr/bin/env python3
"""团队经理·角色守护：实时观察各角色分工，必要时更新 Skill 绑定与知识库
用法: python3 role_guardian.py [--fix]
默认只读；--fix 执行安全更新（补知识库入口、刷新知识库快照、刷新历史摘要）
"""
import os, re, sys, glob, json, datetime, subprocess

TRAE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AGENT_TEAM = os.path.join(TRAE, "agent-team")
SKILLS_DIR = os.path.join(TRAE, "skills")
ROLES_DIR = os.path.join(AGENT_TEAM, "roles")
KB = os.path.join(AGENT_TEAM, "team_knowledge_base.md")
COORD = os.path.join(AGENT_TEAM, "COORDINATOR.md")
APPDATA = os.path.expandvars(r"%APPDATA%\声行")
OUT = os.path.join(APPDATA, "role_guardian_report.md")
LOG = os.path.join(APPDATA, "role_guardian.log")

REF_RE = re.compile(r"(?<![/\w-])(shengxing-[a-z0-9-]+|integrate-api-key)")

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def log(msg):
    os.makedirs(APPDATA, exist_ok=True)
    line = f"[{now()}] {msg}"
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def parse_frontmatter(path):
    try:
        text = open(path, "r", encoding="utf-8").read()
    except Exception:
        return None, ""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return None, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text

def main():
    fix = "--fix" in sys.argv
    issues = []
    fixed = []

    # 1. 清点 Skill
    skills = {}
    for d in sorted(os.listdir(SKILLS_DIR)):
        sp = os.path.join(SKILLS_DIR, d, "SKILL.md")
        if not os.path.isdir(os.path.join(SKILLS_DIR, d)):
            continue
        if not os.path.exists(sp):
            issues.append(f"Skill {d} 缺少 SKILL.md")
            continue
        fm, _ = parse_frontmatter(sp)
        if not fm or not fm.get("name") or not fm.get("description"):
            issues.append(f"Skill {d} frontmatter 不完整")
            continue
        if fm["name"] != d:
            issues.append(f"Skill {d} frontmatter name 不一致")
            continue
        skills[d] = fm

    # 2. 清点角色
    role_files = sorted(glob.glob(os.path.join(ROLES_DIR, "*.md")))
    role_refs = {}
    for rf in role_files:
        role = os.path.basename(rf)[:-3]
        fm, text = parse_frontmatter(rf)
        if not fm:
            issues.append(f"角色 {role}.md 缺少 frontmatter")
        refs = set(REF_RE.findall(text))
        role_refs[role] = refs
        for r in refs:
            if r not in skills and not os.path.isdir(os.path.join(SKILLS_DIR, r)):
                issues.append(f"角色 {role}.md 引用了不存在的 Skill: {r}")
        if "知识库" not in text:
            msg = f"角色 {role}.md 缺少知识库入口"
            if fix:
                with open(rf, "a", encoding="utf-8") as f:
                    f.write("\n## 知识库入口（角色守护自动补充）\n\n"
                            "- 共享 `team_knowledge_base.md`\n"
                            "- 历史情报 `%APPDATA%\\声行\\team_history_digest.md`\n"
                            "- 上岗前先跑 `team_history_digest.py` 看历史\n")
                fixed.append(f"已为 {role}.md 补充知识库入口")
            else:
                issues.append(msg)

    # 3. 每个 shengxing Skill 是否有人负责
    bound = set().union(*role_refs.values()) if role_refs else set()
    for s in skills:
        if s.startswith("shengxing-") and s not in bound:
            issues.append(f"Skill {s} 未绑定任何角色")

    # 4. 脚本语法
    for pyf in glob.glob(os.path.join(SKILLS_DIR, "*", "scripts", "*.py")) + \
               glob.glob(os.path.join(AGENT_TEAM, "scripts", "*.py")):
        try:
            compile(open(pyf, "r", encoding="utf-8").read(), pyf, "exec")
        except Exception as e:
            issues.append(f"脚本语法错误 {os.path.basename(pyf)}: {e}")

    # 5. 刷新历史摘要 + 知识库快照
    if fix:
        digest = os.path.join(AGENT_TEAM, "scripts", "team_history_digest.py")
        if os.path.exists(digest):
            try:
                subprocess.run([sys.executable, digest], capture_output=True, timeout=30)
                fixed.append("已刷新 team_history_digest.md")
            except Exception as e:
                issues.append(f"刷新历史摘要失败: {e}")
        # 知识库快照（标记区间内更新）
        snap = (
            "<!-- ROLE_GUARDIAN:BEGIN -->\n"
            f"## 角色守护快照（{now()}）\n\n"
            f"- 角色数: {len(role_files)}，Skill 数: {len(skills)}\n"
            f"- 发现问题: {len(issues)} 项\n"
            + ("".join(f"  - {i}\n" for i in issues[:10]) if issues else "- 全部正常\n")
            + "<!-- ROLE_GUARDIAN:END -->\n"
        )
        try:
            kb_text = open(KB, "r", encoding="utf-8").read()
            if "<!-- ROLE_GUARDIAN:BEGIN -->" in kb_text:
                kb_text = re.sub(r"<!-- ROLE_GUARDIAN:BEGIN -->.*?<!-- ROLE_GUARDIAN:END -->\n?",
                                 snap, kb_text, flags=re.S)
            else:
                kb_text += "\n" + snap
            with open(KB, "w", encoding="utf-8") as f:
                f.write(kb_text)
            fixed.append("已更新 team_knowledge_base.md 角色守护快照")
        except Exception as e:
            issues.append(f"更新知识库失败: {e}")

    # 6. 报告
    lines = [f"# 角色守护报告 {now()}", "",
             f"- 角色数: {len(role_files)}", f"- Skill 数: {len(skills)}",
             f"- 问题: {len(issues)} 项", f"- 本次修复: {len(fixed)} 项", ""]
    lines += ["## 问题"] + ([f"- {i}" for i in issues] or ["- 无"])
    lines += ["", "## 修复"] + ([f"- {i}" for i in fixed] or ["- 无"])
    report = "\n".join(lines) + "\n"
    os.makedirs(APPDATA, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    log(f"角色守护完成: 角色 {len(role_files)} / Skill {len(skills)} / 问题 {len(issues)} / 修复 {len(fixed)}")

if __name__ == "__main__":
    main()
