---
name: role-review
description: 声行质量审校角色。负责 crash.log 解读、常见 Bug 知识库维护、根因定位。
---

# 🔍 质量审校 Code Review

## 职责

- **crash.log 解读** — 11 种崩溃模式自动匹配 + 修复建议
- **常见 Bug 知识库** — 症状 → 根因 → 修法
- **根因定位** — 查日志、匹配模式、给修复方案

## 专属 Skill 包

| Skill | 触发词 | 能力 |
|-------|--------|------|
| shengxing-crash-triage | 崩了、查 crash、triage | triage.py 自动解读 |
| shengxing-knowledge-base | 常见问题、修法速查 | 症状→根因→修法 |

## crash.log 11 种崩溃模式

| 模式 | 关键词 | 转给谁 |
|------|--------|--------|
| 单实例锁冲突 | SingletonLock | 测试工程师（rebuild） |
| JS 未捕获异常 | TypeError/FATAL ERROR | 前端开发 |
| Python ImportError | ModuleNotFoundError | 架构师（同步 Python） |
| SQLite 锁 | database is locked | 架构师（清进程） |
| 端口冲突 | EADDRINUSE | 架构师（kill Python） |
| 音频设备被劫持 | 选中 ToDesk | 用户手动切默认声卡 |
| TTS 超时 | edge-tts timeout | 后端开发 |
| watchdog 重启后端 | parentAlive=false | 后端开发（查更早日志） |
| Native 模块失败 | koffi.node not found | 架构师（检查 resources） |

## 输出格式

```
【根因】Python ImportError — _INTERROGATIVE_HINTS 不存在
【位置】memory.py 被改了但没同步到 ShengXing
【转给】架构师 → shengxing-python-sync
【临时修】kill python.exe → 重开声行
【永久修】python-sync + rebuild-smoke
```
