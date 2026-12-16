import json

from agent.agent import _sanitize_raw_dump
from agent.stream_content import strip_stream_control_json


REAL_TOOL_CHUNK = {
    "index": 0,
    "finish_reason": "tool_calls",
    "delta": {
        "role": "assistant",
        "content": None,
        "reasoning_content": None,
        "reasoning": None,
        "audio": None,
        "tool_calls": [{
            "id": "call_202612141237470120271b9ff64133_0",
            "index": 0,
            "type": "function",
            "function": {
                "name": "read_webpage",
                "arguments": '{"url": "https://www.qq.com"}',
                "outputs": None,
            },
            "search_result": None,
        }],
        "tool_call_id": None,
        "attachments": None,
        "metadata": None,
    },
}


def test_keeps_normal_prefix_and_removes_real_control_chunk():
    raw = "好的，我来打开北京QQ的页面。请稍等。" + json.dumps(REAL_TOOL_CHUNK, ensure_ascii=False)
    assert strip_stream_control_json(raw) == "好的，我来打开北京QQ的页面。请稍等。"
    assert _sanitize_raw_dump(raw) == "好的，我来打开北京QQ的页面。请稍等。"


def test_control_only_chunk_gets_human_fallback():
    raw = json.dumps(REAL_TOOL_CHUNK, ensure_ascii=False)
    cleaned = _sanitize_raw_dump(raw)
    assert "finish_reason" not in cleaned
    assert "tool_calls" not in cleaned
    assert "相关链接" in cleaned


def test_openai_choices_chunk_is_removed():
    raw = json.dumps({
        "id": "chatcmpl-x", "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": {"content": None, "tool_calls": []}, "finish_reason": "tool_calls"}],
    })
    assert strip_stream_control_json(raw) == ""


def test_normal_text_and_business_json_are_not_deleted():
    normal = "北京到贵阳的高铁票已经查到，G81 次二等座有票。"
    assert strip_stream_control_json(normal) == normal
    business = '工具返回 {"ok": true, "data": {"search_result": "正常业务结果"}}'
    assert strip_stream_control_json(business) == business
    example = '请解释这段 JSON：{"finish_reason": "字段含义是结束原因"}'
    # 这是普通讲解对象，不含 delta/choices 协议结构，不能误删。
    assert strip_stream_control_json(example) == example


def test_multiple_control_blocks_and_surrounding_text():
    block = json.dumps(REAL_TOOL_CHUNK, ensure_ascii=False)
    raw = "前一句。" + block + "中间一句。" + block + "后一句。"
    assert strip_stream_control_json(raw) == "前一句。中间一句。后一句。"


def test_history_hides_tool_call_intermediate_but_keeps_context():
    from agent import chat_store
    from db import init_db

    init_db()
    sid = "history-tool-control"
    chat_store.append_message(sid, {"role": "user", "content": "打开QQ"})
    chat_store.append_message(sid, {
        "role": "assistant",
        "content": "好的，我来打开。" + json.dumps(REAL_TOOL_CHUNK, ensure_ascii=False),
        "tool_calls": [{"id": "call-1", "type": "function", "function": {"name": "read_webpage", "arguments": "{}"}}],
    })
    chat_store.append_message(sid, {"role": "tool", "tool_call_id": "call-1", "content": "{}"})
    chat_store.append_message(sid, {"role": "assistant", "content": "已经打开QQ。"})

    visible = chat_store.get_messages(sid)
    assert [m["text"] for m in visible] == ["打开QQ", "已经打开QQ。"]
    history = chat_store.load_history(sid)
    assert any(m.get("tool_calls") for m in history)
    assert any(m["role"] == "tool" for m in history)
