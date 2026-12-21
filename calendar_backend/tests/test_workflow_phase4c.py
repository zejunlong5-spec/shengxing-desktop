"""Phase 4c: 端到端测试 — 混合 click_control + tool_call 两种 action。"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

_tmpdir = tempfile.mkdtemp()
os.environ["WORKFLOW_DB_PATH"] = os.path.join(_tmpdir, "wf_test.db")

from workflow import recorder, storage  # noqa: E402
import workflow.replayer as replayer  # noqa: E402

# 1. 纯 recorder 序列：混 3 个 click + 2 个 tool_call
recorder.start_recording("混合录制", capture_tool_calls=True)
recorder.record_step("click_control", {"name_contains": "保存"}, window_title="记事本")
# 模拟 agent hook 捕获的 tool_call
recorder.record_tool_call("get_current_time", {}, tool_ok=True)
recorder.record_step("click_control", {"control_id": 3})
recorder.record_tool_call("query_weather", {"city": "武汉"}, tool_ok=True)
recorder.record_step("click_control", {"automation_id": "OkButton"})

result = recorder.stop_recording()
assert result["ok"], result
assert result["steps"] == 5, result
wid = result["workflow_id"]

# 2. 读 DB 确认 action 类型都对
wf = storage.get_workflow(wid)
steps = wf["steps"]
actions = [s["action"] for s in steps]
print("action 序列:", actions)
assert actions == ["click_control", "tool_call", "click_control", "tool_call", "click_control"]

# 3. tool_call params 存的是 tool_name/tool_args
tc = [s for s in steps if s["action"] == "tool_call"]
assert tc[0]["params"]["tool_name"] == "get_current_time"
assert tc[1]["params"]["tool_args"]["city"] == "武汉"
print(f"tool_call 步数: {len(tc)}")

# 4. 回放前 1 步 tool_call（get_current_time — 无副作用、零联网）
partial = storage.create_workflow("partial", "测试工具回放")
for idx, step in enumerate(steps[1:2]):  # 只录 tool_call 那一步
    storage.add_step(partial, idx, step["action"], step["params"], step["delay_ms"], step["window_title"])

play = replayer.play_workflow(partial, speed=2.0)
print(f"回放 1 步 tool_call: total={play['total']} ok={play['succeeded']} fail={play['failed']}")
assert play["total"] == 1

# 5. capture_tool_calls=False 时 record_tool_call 应被忽略
recorder.start_recording("关闭捕获", capture_tool_calls=False)
recorder.record_step("click_control", {"name_contains": "X"})
idx = recorder.record_tool_call("get_current_time", {}, tool_ok=True)
assert idx is None, f"capture_tool_calls=False 应不记录，实际 step_index={idx}"
r2 = recorder.stop_recording()
assert r2["steps"] == 1, r2

# 6. 导出/导入
j = storage.export_json(wid)
imp = storage.import_json(j)
assert imp
wf2 = storage.get_workflow(imp)
assert len(wf2["steps"]) == 5
assert wf2["steps"][1]["action"] == "tool_call"

# 清理
storage.delete_workflow(wid)
storage.delete_workflow(partial)
storage.delete_workflow(imp)
storage.delete_workflow(r2["workflow_id"])
shutil.rmtree(_tmpdir, ignore_errors=True)
print("=== PHASE4C E2E OK ===")
