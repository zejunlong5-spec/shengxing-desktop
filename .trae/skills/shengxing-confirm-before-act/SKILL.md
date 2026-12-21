---
name: shengxing-confirm-before-act
description: 声行对话式确认层（Phase 2）。LLM 触发危险工具调用时，后端拦截并返回固定确认问句，用户明确确认后才放行。当用户说先问后做、确认层、弹窗确认、confirm、危险操作拦截时触发。
---

# 对话式确认层

## 设计理念

**不是 UI 弹窗**（Electron 全局弹窗），而是**对话式确认**：
LLM 想调危险工具 → 后端拦截 → 助手消息变成"请确认是否 XXX？" → 用户答"好的/确认" → 放行执行。

对标 FreeHand 的 ask-before-act，但用 LLM 对话通道而非原生 UI。

## 已覆盖工具

| 工具 | 类型 | 拦截提示词示例 |
|---|---|---|
| `create_event` | 日程写 | "请确认是否新增日程「XXX」，时间为 2026-12-21 15:00？" |
| `delete_event` | 日程写 | "请确认是否删除这条日程？" |
| `update_event` | 日程写 | "请确认是否修改这条日程？" |
| `navigate_to` | **执行型** | "请确认是否开始驾车导航去「东湖」？" |
| `set_location` | **定位写** | "请确认是否把当前位置校正为「武汉」？" |

**只读工具永不拦截**：`query_events`, `query_trains`, `query_flights`, `query_weather`, `get_location`, `search_poi`, `recall`, `read_webpage`, `get_current_time`

**轻量写操作（不拦截）**：`remember` — 已在工具结果里回复"已记住 XXX"，不算危险

## 核心机制

```
LLM 返回 tool_calls=[{name: "navigate_to", args: {...}}]
  ↓
_DESTRUCTIVE_TOOLS 命中？
  ├─ 是 → _remember_event_confirmation() 拦截
  │       → 返回 tool 结果 = "请确认是否开始驾车导航去「东湖」？"
  │       → LLM 把这句话当助手消息发给用户
  └─ 否 → 直接 execute_tool()
用户回复"好的"
  ↓
LLM 返回新的 tool_calls=[{name: "navigate_to", args: {...}}]
  ↓
_event_confirm_allows() 校验：
  ✓ 令牌未过期（TTL 300s）
  ✓ epoch 代次一致（用户没发过别的消息）
  ✓ fingerprint 匹配（args 完全一致）
  ✓ 用户回复是确认词
  ↓
  放行 → execute_tool()
```

## 安全令牌（为什么能防止 LLM 绕过）

拦截时生成一个 session 级令牌：
- **工具名** + **完整 args JSON 哈希**（fingerprint）
- **epoch 代次**（每次用户发新消息递增）
- **TTL 300 秒**（超时自动作废）
- **blocked_turn_id**（同一轮 LLM 不能直接重试）

消费一次后立即删除。LLM 不能"自问自答"通过确认。

## 确认词

```python
_CONFIRM_WORDS = ("确定", "确认", "好的", "好", "对", "是的", "是", "删", "改",
                  "行", "嗯", "可以", "没错", "就这个", "就它", "行吧", "可以的")
```

## 扩展新工具

**3 步**：

1. `agent.py` 的 `_DESTRUCTIVE_TOOLS` 元组里加新工具名
2. `_event_confirmation_prompt()` 加一个 `if tool_name == "xxx"` 分支生成具体提示词
3. 确保 `_confirmation_question_matches()` 和 `_confirmation_reply_matches()` 对新工具也返回 True（通用逻辑自动覆盖）

不需要改：`_event_confirm_allows`、`_remember_event_confirmation`、令牌/epoch/TTL/锁。
