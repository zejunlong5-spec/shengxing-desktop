---
name: shengxing-python-sync
description: 将开发目录的 Python 源码同步到声行安装目录。当用户说同步 Python、py 改了要同步、代码同步、复制到 ShengXing 时触发。不做重启和冒烟测试，用于快速把改动落到生产目录。
---

# Python 源码快速同步

声行 Electron 的 Python 后端在 `ShengXing/resources/calendar_backend/` 独立目录（**不在 asar 里**），改开发目录 `calendar_backend/` 的 `.py` 文件后必须同步过去才会生效。本 Skill 做这件事，不重启后端。

## 路径

| 开发 | 生产 |
|------|------|
| `D:\timeplay\TimePlay\calendar_backend\agent\*.py` | `D:\timeplay\ShengXing\resources\calendar_backend\agent\` |
| `D:\timeplay\TimePlay\calendar_backend\routes\*.py` | `D:\timeplay\ShengXing\resources\calendar_backend\routes\` |
| `D:\timeplay\TimePlay\calendar_backend\*.py`（根目录） | `D:\timeplay\ShengXing\resources\calendar_backend\` |

## 一键同步（推荐）

直接跑脚本，自动扫描差异、只同步改过的：

```bash
cd "D:/timeplay/TimePlay/calendar_backend" && source .venv/Scripts/activate
python3 "<SKILL_DIR>/scripts/auto_sync.py"
```

先 dry-run 看哪些文件要同步：

```bash
python3 "<SKILL_DIR>/scripts/auto_sync.py" --dry-run
```

脚本会自动：
1. md5 对比 agent/、routes/、根目录的全部 .py
2. 只复制不同步的（新增的 + 改过的）
3. 复制后验证 md5 一致
4. 最后提醒用户是否需要重启

## 手动同步（脚本不方便时）

```bash
cp "D:/timeplay/TimePlay/calendar_backend/agent/*.py" \
   "D:/timeplay/ShengXing/resources/calendar_backend/agent/"
cp "D:/timeplay/TimePlay/calendar_backend/routes/*.py" \
   "D:/timeplay/ShengXing/resources/calendar_backend/routes/"
cp "D:/timeplay/TimePlay/calendar_backend/*.py" \
   "D:/timeplay/ShengXing/resources/calendar_backend/"
```

## 陷阱

| 情况 | 处理 |
|------|------|
| 用户只想同步不想重启 | 只做 cp，明确告知需重启才生效 |
| 生产目录不存在 | auto_sync.py 会自动 mkdir |
| 前端改了要部署 | 前端走 vite build → 打 asar，不走这个 Skill |
| 不知道哪些文件改过 | 直接跑 auto_sync.py，它会自己扫差异 |

## 配套 Skill

- 运行前可以先跑 `shengxing-runtime-check` 看 Python 同步状态
- 需要重启 + 冒烟时跑 `shengxing-rebuild-smoke-test`
