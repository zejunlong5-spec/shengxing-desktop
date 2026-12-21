# confirm_layer_design — 声行对话式确认层设计

## 整体架构

声行的确认层**不是** Electron 弹窗，而是**对话式拦截**：

```
用户 → LLM → tool_calls → 拦截？→ 用户看到"请确认是否 XXX？" → 用户答"好的" → 放行执行
```

核心文件：`calendar_backend/agent/agent.py`

## 关键数据结构

| 结构 | 类型 | 作用 |
|---|---|---|
| `_DESTRUCTIVE_TOOLS` | Tuple[str] | 需要拦截的工具白名单 |
| `_event_confirm_pending` | Dict[session_id, Dict] | 会话级待确认状态 |
| `_event_confirm_epoch` | Dict[session_id, int] | 代次计数器（用户发新消息→+1） |
| `_EVENT_CONFIRM_TTL` | float | 令牌有效期 300 秒 |
| `_event_confirm_lock` | asyncio.Lock | 并发保护 |

## pending 令牌字段

```python
pending = {
    "tool": "navigate_to",
    "fingerprint": "sha256(json.dumps({tool, args}))",
    "created_at": 1734789645.123,
    "epoch": 2,
    "blocked_turn_id": "turn-abc-123",
    "force_required": False,
    "confirmation_prompt": "请确认是否开始驾车导航去「东湖」？",
}
```

## 校验链（放行前的所有检查）

`_event_confirm_allows()` 返回 True 必须全部满足：

1. `tool_name in _DESTRUCTIVE_TOOLS` — 工具在白名单
2. `pending is not None` — 有待确认状态
3. `now - created_at < TTL` — 未过期
4. `pending.epoch == current_epoch` — 代次一致（用户没发新消息）
5. `pending.blocked_turn_id != turn_id` — 不是同一轮 LLM 直接重试
6. `fingerprint 匹配` — args 完全一致（防 LLM 改参数绕过）
7. `_affirmative_only(user_text)` — 用户回复是确认词
8. `_confirmation_question_matches(prior_asst, tool_name)` — 上一轮助手是确认问句

## 为什么用对话式而不是 UI 弹窗

| 维度 | 对话式（声行方案） | UI 弹窗（Electron） |
|---|---|---|
| 实现复杂度 | ✅ 低（纯后端逻辑） | ❌ 高（跨进程 IPC + 窗口管理） |
| 跨平台 | ✅ 纯 Python | ❌ Electron 特有 |
| LLM 协同 | ✅ LLM 看到确认上下文 | ❌ 弹窗是旁路 |
| 状态管理 | ✅ session 级令牌 | ❌ 弹窗 + 后端双状态 |
| 防绕过 | ✅ fingerprint + epoch 强校验 | ❌ 弹窗可以被忽略 |
| 视障友好 | ✅ 走 TTS 朗读 | ⚠️ 弹窗需要额外无障碍适配 |

## 为什么 remember 不拦截

`remember` 是轻量写操作——工具结果里已经回复"已记住 XXX"，不会有破坏性后果。真正危险的是：
- `navigate_to` — 可能启动外部导航 App
- `set_location` — 篡改定位数据，影响后续导航/天气
- `create/delete/update_event` — 日历数据破坏

## 常见问题

| 问题 | 原因 | 修复 |
|---|---|---|
| LLM 调危险工具直接执行了 | `_DESTRUCTIVE_TOOLS` 没包含它 | 在元组里加工具名 + 写 prompt 分支 |
| 用户说"好的"但没放行 | epoch 已变（用户发了多条消息） | 设计行为——让 LLM 重新问一次 |
| 300 秒后还能确认吗 | 不能，TTL 过期自动失效 | 重新发起指令 |
| 同轮多个危险工具怎么办 | `mixed_write_turn_locked` 整批拒绝 | 一次一个 |
