#!/usr/bin/env python3
"""依赖体检：后端真正 import 的第三方模块，在打包运行时 / 部署运行时里到底有没有。

为什么要有这个（2026-12-29 实测踩到的两类坑）：
  1. read_file 读 PDF/Word 要的 pypdf / python-docx，开发环境和打包运行时里有，
     部署运行时里没有 → 用户听到的是「组件没装好」，功能等于当摆设；
  2. uiautomation 装在打包运行时里，全仓库没有任何一行 import → 纯占体积。
这两类问题人眼很难发现，交给常驻巡检定期查。

只读：不改任何文件、不启动应用、不碰数据库。

用法：
  python dep_audit.py            # 打印报告；有阻断项时 exit 1
  python dep_audit.py --json     # 额外把完整结果写到 %APPDATA%\\声行\\dep_audit.json

环境变量（可覆盖默认路径）：
  SHENGXING_PKG_RUNTIME     打包运行时解释器
  SHENGXING_DEPLOY_RUNTIME  部署运行时解释器
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(r"D:\timeplay\TimePlay")
BACKEND = REPO / "calendar_backend"
REQUIREMENTS = BACKEND / "requirements.txt"
PKG_RUNTIME = os.environ.get(
    "SHENGXING_PKG_RUNTIME", r"D:\timeplay\build\package-python-runtime\python.exe")
DEPLOY_RUNTIME = os.environ.get(
    "SHENGXING_DEPLOY_RUNTIME",
    r"D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\pythonw.exe")
REPORT = Path(os.path.expandvars(r"%APPDATA%\声行")) / "dep_audit.json"

SKIP_DIRS = {".venv", "venv", "tests", "test", "__pycache__", "training",
             "node_modules", "dist", "dist-electron", ".git", "build"}
CREATE_NO_WINDOW = 0x08000000

# 在目标运行时里跑的探针：只用标准库，回答「这些模块在不在、属于哪个包、
# 装了什么、哪些包没人要」
PROBE = r'''
import importlib.util, json, re, sys
mods = json.loads(sys.argv[1])
declared = set(json.loads(sys.argv[2]))
out = {"modules": {}, "installed": [], "closure": [], "extras": [], "error": None}
try:
    import importlib.metadata as md
except Exception as e:
    out["error"] = "importlib.metadata 不可用: %s" % e
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0)

def norm(n):
    return (n or "").strip().lower().replace("_", "-").replace(".", "-")

by_name = {}
for d in md.distributions():
    try:
        n = norm(d.metadata["Name"])
    except Exception:
        continue
    if n:
        by_name[n] = d
out["installed"] = sorted(by_name)

# 有多少包连 METADATA 都没有（打包时被精简过）——有的话依赖图分析只能当参考
no_meta = 0
for d in md.distributions():
    try:
        if not (d.metadata.get("Version") if d.metadata else None):
            no_meta += 1
    except Exception:
        no_meta += 1
out["no_metadata"] = no_meta

# packages_distributions() 的键是「顶层模块名」，值是「提供它的发行包名列表」
try:
    pkg_to_dists = md.packages_distributions() or {}
except Exception:
    pkg_to_dists = {}

for m in mods:
    present = False
    ns_only = False
    try:
        spec = importlib.util.find_spec(m)
        if spec is not None:
            if spec.origin is None and spec.submodule_search_locations is not None:
                # 命名空间包：目录在、但没有 __init__.py —— 常见于「只拷了空目录」。
                # 2026-12-29 实测：打包运行时的 docx / pymupdf 就是空目录，
                # find_spec 判「在」、import 也能过（命名空间包），但功能全是空的。
                ns_only = True
            else:
                present = True
    except Exception:
        present = False
    dists = sorted({norm(d) for d in (pkg_to_dists.get(m) or [])})
    out["modules"][m] = {"present": present, "namespace_only": ns_only, "dist": dists[:3]}

# 声明依赖的闭包（传递依赖也算「有人要」）
seen = set()
stack = [d for d in declared]
while stack:
    n = stack.pop()
    if n in seen:
        continue
    seen.add(n)
    d = by_name.get(n)
    if d is None:
        continue
    for req in (d.requires or []):
        r = req.split(";")[0].split("[")[0].strip()
        r = re.split(r"[<>=!~ ]", r)[0].strip()
        r = norm(r)
        if r and r not in seen:
            stack.append(r)
out["closure"] = sorted(seen)
out["extras"] = sorted(set(by_name) - seen)
print(json.dumps(out, ensure_ascii=False))
'''


# ── 源码扫描 ──────────────────────────────────────────────────────────────
def _local_modules() -> set:
    """calendar_backend 下的本地模块名（import 时不带包前缀的那种）。"""
    names = set()
    if not BACKEND.is_dir():
        return names
    for p in BACKEND.iterdir():
        if p.is_dir() and p.name not in SKIP_DIRS and not p.name.startswith("."):
            names.add(p.name)
        elif p.suffix == ".py":
            names.add(p.stem)
    return names


def scan_imports():
    """扫后端源码里 import 的顶层模块名。

    返回 {module: {"hard": bool, "files": [相对路径]}}
      hard=True  → 模块顶层直接 import（不在 try / 不在函数里），运行时缺了就是故障
      hard=False → 在 try/except 或函数内部按需 import，缺了只是降级
    """
    local = _local_modules()
    stdlib = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
    found: dict = {}

    for path in BACKEND.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        rel = str(path.relative_to(REPO)).replace("\\", "/")

        # 逐节点带上下文遍历：记录是否在 try / 函数 / TYPE_CHECKING 里
        def walk(node, in_try=False, in_func=False, in_tc=False):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.Try):
                    walk(child, True, in_func, in_tc)
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    walk(child, in_try, True, in_tc)
                elif isinstance(child, ast.If):
                    tc = in_tc or _is_type_checking(child.test)
                    walk(child, in_try, in_func, tc)
                elif isinstance(child, ast.Import):
                    for a in child.names:
                        _record(a.name.split(".")[0], not (in_try or in_func or in_tc), rel)
                elif isinstance(child, ast.ImportFrom):
                    if child.level == 0 and child.module:
                        _record(child.module.split(".")[0],
                                not (in_try or in_func or in_tc), rel)
                else:
                    walk(child, in_try, in_func, in_tc)

        def _record(mod: str, hard: bool, rel_path: str):
            if not mod or mod in stdlib or mod in local or mod.startswith("_"):
                return
            rec = found.setdefault(mod, {"hard": False, "files": []})
            rec["hard"] = rec["hard"] or hard
            if len(rec["files"]) < 3 and rel_path not in rec["files"]:
                rec["files"].append(rel_path)

        walk(tree)
    return found


def _is_type_checking(test) -> bool:
    try:
        src = ast.dump(test)
    except Exception:
        return False
    return "TYPE_CHECKING" in src


def parse_requirements() -> set:
    """requirements.txt 里声明的包名（归一化）。"""
    out = set()
    if not REQUIREMENTS.is_file():
        return out
    for line in REQUIREMENTS.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#")[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[<>=!~\[; ]", line)[0].strip()
        if name:
            out.add(name.lower().replace("_", "-").replace(".", "-"))
    return out


# 模块名 → 发行包名（模块缺失时拿不到元数据，只能查这张表判断「我们本来打算装它吗」）
MODULE_TO_DIST = {
    "docx": "python-docx", "fitz": "pymupdf", "pymupdf": "pymupdf",
    "cv2": "opencv-contrib-python", "PIL": "pillow", "yaml": "pyyaml",
    "dotenv": "python-dotenv", "dateutil": "python-dateutil",
    "sklearn": "scikit-learn", "bs4": "beautifulsoup4",
    "multipart": "python-multipart", "sse_starlette": "sse-starlette",
    "zxingcpp": "zxing-cpp", "rapidocr_onnxruntime": "rapidocr-onnxruntime",
    "faster_whisper": "faster-whisper", "imageio_ffmpeg": "imageio-ffmpeg",
    "chinese_calendar": "chinese-calendar", "pywebrtc_audio": "pywebrtc-audio",
    "edge_tts": "edge-tts", "pypdf": "pypdf", "pywinauto": "pywinauto",
}


def _declared_module(mod: str, declared: set) -> bool:
    """这个模块是不是 requirements.txt 里声明要装的。"""
    name = MODULE_TO_DIST.get(mod, mod).lower().replace("_", "-").replace(".", "-")
    return name in declared


def scan_syntax_warnings():
    """找出「现在只是告警、将来会变成语法错误」的问题（如非法转义 \\S）。"""
    import warnings

    out = []
    for path in BACKEND.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        src = path.read_text(encoding="utf-8", errors="replace")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                ast.parse(src, filename=str(path))
            except SyntaxError as e:
                out.append((str(path.relative_to(REPO)).replace("\\", "/"),
                            f"SyntaxError: {e}"))
                continue
            for item in caught:
                if issubclass(item.category, SyntaxWarning):
                    out.append((str(path.relative_to(REPO)).replace("\\", "/"),
                                f"{item.category.__name__} 第 {item.lineno} 行: {item.message}"))
    return out


# ── 探针调用 ──────────────────────────────────────────────────────────────
def probe(runtime: str, mods: list, declared: set):
    if not runtime or not os.path.exists(runtime):
        return None, f"运行时不存在: {runtime}"
    try:
        r = subprocess.run(
            [runtime, "-c", PROBE, json.dumps(mods), json.dumps(sorted(declared))],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=180, creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    except Exception as e:
        return None, f"调用失败: {type(e).__name__}: {e}"
    out = (r.stdout or "").strip()
    if not out:
        return None, f"探针无输出（exit={r.returncode}）: {(r.stderr or '')[:160]}"
    try:
        return json.loads(out.splitlines()[-1]), None
    except Exception as e:
        return None, f"探针输出解析失败: {e} / {out[:160]}"


def audit():
    imports = scan_imports()
    declared = parse_requirements()
    mods = sorted(imports)

    result = {
        "modules_scanned": len(mods),
        "hard_modules": sorted(m for m in mods if imports[m]["hard"]),
        "declared": sorted(declared),
        "runtimes": {},
        "blockers": [],
        "warnings": [],
        "infos": [],
    }

    for label, runtime in (("package", PKG_RUNTIME), ("deploy", DEPLOY_RUNTIME)):
        data, err = probe(runtime, mods, declared)
        if data is None:
            result["runtimes"][label] = {"ok": False, "error": err, "path": runtime}
            msg = f"{label} 运行时体检没跑成：{err}"
            (result["warnings"] if label == "deploy" else result["blockers"]).append(msg)
            continue

        missing_hard, missing_declared_soft, missing_optional = [], [], []
        for m in mods:
            info = (data.get("modules") or {}).get(m) or {}
            if info.get("present"):
                continue
            if imports[m]["hard"]:
                missing_hard.append(m)
            elif _declared_module(m, declared):
                # 按需 import，但 requirements.txt 明确声明要装 → 属于「打算装却没装进去」
                missing_declared_soft.append(m)
            else:
                missing_optional.append(m)

        ns_only = sorted(
            m for m in mods
            if ((data.get("modules") or {}).get(m) or {}).get("namespace_only"))

        undeclared = sorted({
            d for m in mods
            for d in ((data.get("modules") or {}).get(m) or {}).get("dist", [])
            if d and d not in declared
        })
        extras = data.get("extras") or []
        no_meta = data.get("no_metadata") or 0

        result["runtimes"][label] = {
            "ok": True, "path": runtime,
            "missing_hard": missing_hard,
            "missing_declared": missing_declared_soft,
            "missing_optional": missing_optional,
            "namespace_only": ns_only,
            "undeclared": undeclared, "extras": extras[:40],
            "installed_count": len(data.get("installed") or []),
            "no_metadata": no_meta,
        }

        sink = result["blockers"] if label == "package" else result["warnings"]
        # 空目录（命名空间包）比「干脆没装」更隐蔽：import 能过、代码以为装好了。
        # 只对「硬依赖 / 已声明」的升级为阻断或警告；可选能力缺了只降级，记 INFO。
        ns_hard = [m for m in ns_only if imports[m]["hard"] or _declared_module(m, declared)]
        ns_soft = [m for m in ns_only if m not in ns_hard]
        if ns_hard:
            sink.append(
                f"{label} 运行时里有 {len(ns_hard)} 个模块只是空目录（命名空间包，import 能过但功能是空的）："
                f"{', '.join(ns_hard[:8])}")
        if ns_soft:
            result["infos"].append(
                f"{label} 运行时里有 {len(ns_soft)} 个模块只是空目录（可选能力，缺了只降级）："
                f"{', '.join(ns_soft[:8])}")
        if missing_hard:
            sink.append(
                f"{label} 运行时缺 {len(missing_hard)} 个必需模块：{', '.join(missing_hard[:8])}"
                f"（例：{imports[missing_hard[0]]['files'][0]}）")
        if missing_declared_soft:
            sink.append(
                f"{label} 运行时缺 {len(missing_declared_soft)} 个「已声明但没装进去」的模块："
                f"{', '.join(missing_declared_soft[:8])}（功能会退化成「组件没装好」）")
        if missing_optional:
            result["infos"].append(
                f"{label} 运行时缺 {len(missing_optional)} 个可选模块（没声明，缺了只降级）："
                f"{', '.join(missing_optional[:8])}")
        if no_meta:
            result["infos"].append(
                f"{label} 运行时有 {no_meta} 个包缺依赖元数据（打包时 METADATA 被精简），"
                f"所以下面「未声明 / 冗余」两项只能当参考，不能当结论")
        if undeclared:
            result["infos"].append(
                f"{label} 运行时里有 {len(undeclared)} 个包没写进 requirements.txt："
                f"{', '.join(undeclared[:8])}")
        if extras:
            result["infos"].append(
                f"{label} 运行时里有 {len(extras)} 个包既没声明也没人 import（占体积）："
                f"{', '.join(extras[:8])}")

    # 语法告警：现在只是 warning，将来会变成 SyntaxError
    syntax = scan_syntax_warnings()
    result["syntax"] = [{"file": f, "problem": p} for f, p in syntax]
    for f, p in syntax[:8]:
        result["warnings"].append(f"源码语法告警 {f}: {p}")

    return result


def main():
    res = audit()
    print("=== 依赖体检 ===")
    print(f"  扫描后端源码：{res['modules_scanned']} 个第三方模块"
          f"（其中 {len(res['hard_modules'])} 个是顶层硬依赖）")
    for label in ("package", "deploy"):
        rt = res["runtimes"].get(label) or {}
        if not rt.get("ok"):
            print(f"  [{label}] 没跑成：{rt.get('error')}")
            continue
        print(f"  [{label}] 已装 {rt['installed_count']} 个包 | 缺硬依赖 {len(rt['missing_hard'])}"
              f" | 缺已声明 {len(rt['missing_declared'])} | 缺可选 {len(rt['missing_optional'])}"
              f" | 未声明 {len(rt['undeclared'])} | 冗余 {len(rt['extras'])}"
              f" | 缺元数据 {rt['no_metadata']}")
    for b in res["blockers"]:
        print(f"  FAIL {b}")
    for w in res["warnings"]:
        print(f"  WARN {w}")
    for i in res["infos"]:
        print(f"  INFO {i}")

    if "--json" in sys.argv:
        try:
            REPORT.parent.mkdir(parents=True, exist_ok=True)
            REPORT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  报告已写入 {REPORT}")
        except Exception as e:
            print(f"  报告写入失败: {e}")

    tail = f"依赖体检: 阻断 {len(res['blockers'])} | 警告 {len(res['warnings'])}"
    print(tail)
    sys.exit(1 if res["blockers"] else 0)


if __name__ == "__main__":
    main()
