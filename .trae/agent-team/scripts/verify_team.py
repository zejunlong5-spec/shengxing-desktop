#!/usr/bin/env python3
"""
声行 AgentTeam 绑定验证
检查：
1. 所有 Skill 目录有合法 SKILL.md（frontmatter name == 目录名）
2. 角色文件引用的 Skill 全部存在
3. 所有 shengxing-* Skill 至少绑定到一个角色
4. 调度中心引用存在、共享知识库存在、脚本语法可编译
"""
import os, re, sys, py_compile, glob

AGENT_TEAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRAE_DIR = os.path.dirname(AGENT_TEAM)
SKILLS_DIR = os.path.join(TRAE_DIR, "skills")
ROLES_DIR = os.path.join(AGENT_TEAM, "roles")

PASS = FAIL = 0

def ok(msg):
    global PASS; PASS += 1; print(f"  [OK]   {msg}")

def bad(msg):
    global FAIL; FAIL += 1; print(f"  [FAIL] {msg}")

def parse_frontmatter(path):
    try:
        text = open(path, "r", encoding="utf-8").read()
    except Exception:
        return None
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return None
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm

def main():
    print("=" * 56)
    print("声行 AgentTeam Skill 绑定验证")
    print("=" * 56)

    # 1. Skill 合法性
    print("\n【1. Skill 目录与 frontmatter】")
    skills = {}
    for name in sorted(os.listdir(SKILLS_DIR)):
        d = os.path.join(SKILLS_DIR, name)
        if not os.path.isdir(d):
            continue
        sp = os.path.join(d, "SKILL.md")
        if not os.path.exists(sp):
            # 旧 skill 可能没有 SKILL.md（如 shengxing-cn-path-deploy）
            bad(f"{name}: 缺少 SKILL.md")
            continue
        fm = parse_frontmatter(sp)
        if not fm or not fm.get("name") or not fm.get("description"):
            bad(f"{name}: frontmatter 不完整")
            continue
        if fm["name"] != name:
            bad(f"{name}: frontmatter name={fm['name']} 与目录名不一致")
            continue
        skills[name] = fm
        ok(f"{name}")

    # 2. 角色引用校验
    print("\n【2. 角色文件引用的 Skill 是否存在】")
    # 排除仓库路径（如 /shengxing-desktop）被误当成 Skill 名
    ref_re = re.compile(r"(?<![/\w-])(shengxing-[a-z0-9-]+|integrate-api-key|desktop-shortcut-icon-fix)")
    role_refs = {}
    for rf in sorted(glob.glob(os.path.join(ROLES_DIR, "*.md"))):
        role = os.path.basename(rf)[:-3]
        text = open(rf, "r", encoding="utf-8").read()
        refs = set(ref_re.findall(text))
        role_refs[role] = refs
        missing = [r for r in refs if r not in skills and not os.path.isdir(os.path.join(SKILLS_DIR, r))]
        if missing:
            bad(f"{role}.md 引用了不存在的 Skill: {missing}")
        else:
            ok(f"{role}.md 引用 {len(refs)} 个 Skill 全部存在")

    # 3. 覆盖检查：每个 shengxing-* 至少绑定一个角色
    print("\n【3. Skill 覆盖检查（shengxing-* 是否都有角色）】")
    bound = set()
    for refs in role_refs.values():
        bound |= refs
    shengxing_skills = [s for s in skills if s.startswith("shengxing-")]
    for s in shengxing_skills:
        if s in bound:
            ok(f"{s} 已绑定")
        else:
            bad(f"{s} 未绑定任何角色")

    # 4. 调度中心 + 共享知识库 + 脚本语法
    print("\n【4. 调度中心 / 知识库 / 脚本】")
    coord = os.path.join(AGENT_TEAM, "COORDINATOR.md")
    if os.path.exists(coord):
        ok("COORDINATOR.md 存在")
        ctext = open(coord, "r", encoding="utf-8").read()
        cref = set(ref_re.findall(ctext))
        cmiss = [r for r in cref if r not in skills and not os.path.isdir(os.path.join(SKILLS_DIR, r))]
        if cmiss:
            bad(f"COORDINATOR.md 引用不存在: {cmiss}")
        else:
            ok(f"COORDINATOR.md 引用 {len(cref)} 个 Skill 全部存在")
    else:
        bad("COORDINATOR.md 不存在")

    kb = os.path.join(AGENT_TEAM, "team_knowledge_base.md")
    if os.path.exists(kb):
        ok("team_knowledge_base.md 存在")
    else:
        bad("team_knowledge_base.md 不存在")

    for pyf in sorted(glob.glob(os.path.join(AGENT_TEAM, "scripts", "*.py"))):
        try:
            py_compile.compile(pyf, doraise=True)
            ok(f"{os.path.basename(pyf)} 语法可编译")
        except Exception as e:
            bad(f"{os.path.basename(pyf)} 语法错误: {e}")

    # 5. 未绑定的非 shengxing Skill 说明
    print("\n【5. 其他 Skill（非声行团队）】")
    for s in sorted(skills):
        if not s.startswith("shengxing-") and s not in bound:
            print(f"  [INFO] {s} 未绑定声行角色（系统工具类，按需使用）")

    print("\n" + "=" * 56)
    print(f"结果: {PASS} 通过, {FAIL} 失败")
    if FAIL == 0:
        print("全部绑定验证通过")
    else:
        print("存在失败项，请修复")
    print("=" * 56)
    sys.exit(0 if FAIL == 0 else 1)

if __name__ == "__main__":
    main()
