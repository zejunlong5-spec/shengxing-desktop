---
name: shengxing-runtime-verify
description: 生产 python-runtime 完整性校验。对比 D:/timeplay/build/package-python-runtime（构建源）与 D:/timeplay/ShengXing（生产安装）的 site-packages 关键包 MD5，防止安装后被外部 pip install 错误覆盖。当用户说校验 runtime、检查依赖漂移、验 python-runtime、比对 build 和 ShengXing 的 site-packages 时触发。
---

# 生产 Runtime 完整性校验

## 背景

声行的生产 Python runtime 在安装后偶尔被外部 pip install 错误覆盖（如 pydantic_core 从 2.33.2 升级到 2.50.5，.pyd 缺失 `validate_core_schema` 符号导致后端完全无法启动）。本 Skill 在每次构建/安装后一键对比构建源与生产目录，快速检测漂移。

## 核心路径

| 路径 | 说明 |
|------|------|
| **构建源** | `D:/timeplay/build/package-python-runtime/` （electron-builder extraResources 复制的源） |
| **生产安装** | `D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/` |
| **后端源码** | `D:/timeplay/TimePlay/calendar_backend/` |
| **生产后端** | `D:/timeplay/ShengXing/resources/calendar_backend/` |
| **requirements.txt** | `D:/timeplay/TimePlay/calendar_backend/requirements.txt` （pinned 版本基准） |

## 执行步骤

### Step 1 — 对比 site-packages 关键包 MD5

在 Git Bash 中：
```bash
SRC="D:/timeplay/build/package-python-runtime/Lib/site-packages"
DST="D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/Lib/site-packages"

for pkg in pydantic pydantic_core fastapi uvicorn sse-starlette python-multipart; do
  echo "=== $pkg ==="
  # Python 包目录
  if [ -d "$SRC/$pkg" ]; then
    SRC_MD5=$(find "$SRC/$pkg" -type f -exec md5sum {} + 2>/dev/null | md5sum | awk '{print $1}')
    DST_MD5=$(find "$DST/$pkg" -type f -exec md5sum {} + 2>/dev/null | md5sum | awk '{print $1}')
    if [ "$SRC_MD5" = "$DST_MD5" ]; then
      echo "  ✅ $pkg 一致"
    else
      echo "  ❌ $pkg 漂移！"
      echo "     source: $SRC_MD5"
      echo "     prod:   $DST_MD5"
      # 对比具体哪个文件
      diff -rq "$SRC/$pkg" "$DST/$pkg" 2>/dev/null | head -10
    fi
  fi
done
```

### Step 2 — 版本号对比

```bash
echo "=== pydantic 版本 ==="
D:/timeplay/build/package-python-runtime/python.exe -c "import pydantic; print('SOURCE:', pydantic.VERSION)" 2>&1
"D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/python.exe" -c "import pydantic; print('PROD:', pydantic.VERSION)" 2>&1

echo "=== pydantic_core 版本 ==="
D:/timeplay/build/package-python-runtime/python.exe -c "import pydantic_core; print('SOURCE:', pydantic_core.__version__)" 2>&1
"D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/python.exe" -c "import pydantic_core; print('PROD:', pydantic_core.__version__)" 2>&1
```

### Step 3 — 导入测试

```bash
"D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/python.exe" -c "
import fastapi; print('fastapi:', fastapi.__version__)
import pydantic; print('pydantic:', pydantic.VERSION)
import pydantic_core; print('pydantic_core:', pydantic_core.__version__)
import sqlite_vec; print('sqlite-vec:', 'OK')
print('ALL IMPORTS OK')
" 2>&1
```

### Step 4 — 后端 health 验证（可选，需先启动）

```bash
# 先确保没有残留进程
tasklist 2>/dev/null | grep -i "pythonw.*ShengXing" && echo "警告：有残留进程占用"

# 拉起后端
cd "D:/timeplay/ShengXing/resources/calendar_backend" && ./python-runtime/pythonw.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 &
sleep 5

# 验证四个接口
echo "=== health ==="
curl -s http://127.0.0.1:8000/api/health
echo
echo "=== memory ==="
curl -s http://127.0.0.1:8000/api/memory/status
echo
echo "=== sign ==="
curl -s http://127.0.0.1:8000/api/sign/status
echo
echo "=== workflow ==="
curl -s http://127.0.0.1:8000/api/workflow/list
echo
```

## 漂移修复流程

**如果发现漂移**（Step 1 的 ❌ 项）：

```bash
# 1. 杀掉占用进程
powershell -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object {\$_.Path -like '*ShengXing*'} | Stop-Process -Force; Start-Sleep -Milliseconds 500" 2>&1

# 2. 用 build 源覆盖漂移的包
cp -r "D:/timeplay/build/package-python-runtime/Lib/site-packages/pydantic_core" \
      "D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/Lib/site-packages/"

# 3. 清旧 dist-info，拷新的
rm -rf "D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/Lib/site-packages/pydantic_core-*.dist-info" 2>/dev/null
cp -r "D:/timeplay/build/package-python-runtime/Lib/site-packages/pydantic_core-2.33.2.dist-info" \
      "D:/timeplay/ShengXing/resources/calendar_backend/python-runtime/Lib/site-packages/"

# 4. 重新验证 Step 2 + Step 3
```

## 已知漂移类型

| 漂移类型 | 症状 | 根因 | 修法 |
|---------|------|------|------|
| pydantic_core 升级 | ImportError: validate_core_schema 缺失 | 外部 pip install 升级到 2.50.5+ | 覆盖回 2.33.2 |
| pydantic 升级 | 同上 + VERSION 不一致 | 同上 | 覆盖回 2.11.7 |
| mediapipe/matplotlib 多版本 | Unable to import Axes3D 警告 | 系统 Python 与 runtime 冲突 | 可忽略（不影响核心链路） |
| .py 源码漂移 | `runtime-check` Skill 检测 | 代码改了没同步生产 | 用 `shengxing-python-sync` |

## 铁律

1. **生产 python-runtime 内的 pip 已被打包删掉**（electron-builder.yml filter 排除），如果发现 pip 命令存在，说明有人手动装了。
2. **requirements.txt 里 pinned 的版本就是真理**，任何外部 upgrade 都是错误。
3. **发现漂移后立即修复**，不要等到用户启动声行才爆雷。
