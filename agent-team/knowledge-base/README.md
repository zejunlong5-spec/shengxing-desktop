# 声行知识库（AgentTeam 共享）

所有角色上岗前先读这里。每条结论都对应仓库里的真实代码或可复现命令。

| 文档 | 内容 | 什么时候读 |
|------|------|-----------|
| [01-architecture.md](01-architecture.md) | 进程结构、端口、数据目录、关键模块 | 接手任何任务前 |
| [02-recent-changes.md](02-recent-changes.md) | 2026-12 近期改动：做了什么、改了哪些文件 | 想知道"最近改了什么" |
| [03-bugs-and-fixes.md](03-bugs-and-fixes.md) | 踩坑记录：症状 → 根因 → 修法 → 验证 | 遇到报错、异常行为 |
| [04-testing-and-ops.md](04-testing-and-ops.md) | 测试命令、构建安装、弹窗治理、发布流程 | 要验证/打包/发布 |
| [05-limits-and-roadmap.md](05-limits-and-roadmap.md) | 诚实的能力边界与后续方向 | 写文档、答辩、对外介绍 |

## 使用约定

- 新增 bug 修复后，质量审校在 `03-bugs-and-fixes.md` 追加一条（症状 / 根因 / 修法 / 验证命令 / 涉及文件）。
- 新增功能后，后端或前端在 `02-recent-changes.md` 对应日期下追加条目。
- 能力边界变化时（例如手语从"测试中"变为"可用"），必须同步更新 `05-limits-and-roadmap.md` 与 `ProjectIntro.vue`。
- 本目录只写结论和可复现步骤，不写密钥、不写用户隐私数据、不写本机 token。
