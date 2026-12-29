"""声行 Agent 工具 MCP stdio server。

把 tools.py 里的工具包装成 MCP 2.x MCPServer，
这样任何 MCP client（Trae、Claude Desktop、AgentScope 2.0）都能直接调声行工具。

启动方式：
    cd calendar_backend
    .venv/Scripts/python.exe -m agent.mcp_server

测试（Trae 里配置 MCP server）：
    {"command": "D:/timeplay/TimePlay/calendar_backend/.venv/Scripts/python.exe",
     "args": ["-m", "agent.mcp_server"]}

依赖：pip install "mcp>=2.0.0"

注意（2026-12-29）：这是**可选的开发者能力**，mcp 包不进安装包（安装包只装
requirements.txt 里声明的东西）。所以这里的 import 是 guarded 的：没装 mcp 时
给出能看懂的一句话，而不是一个 ImportError 堆栈；主程序也不会 import 本模块。
"""
from __future__ import annotations

import asyncio
import sys
from typing import Any

# MCP 2.x API：FastMCP → MCPServer（可选依赖，缺失时不影响主程序）
try:
    from mcp.server.mcpserver import MCPServer
except Exception as _mcp_err:  # pragma: no cover - 只在没装 mcp 的机器上走到
    MCPServer = None  # type: ignore
    _MCP_IMPORT_ERROR = _mcp_err
else:
    _MCP_IMPORT_ERROR = None

from loguru import logger

# 复用现有工具——零修改业务代码
from agent.tools import execute_tool, get_tool_names, get_tools

# ── MCP server 实例 ──
server = MCPServer("shengxing-tools", version="2.0") if MCPServer is not None else None


def _wrap_tool(func_block: dict):
    """把 OpenAI function-calling schema 转成 MCP tool 并注册。"""
    name = func_block["function"]["name"]
    desc = func_block["function"].get("description", "")

    @server.tool(name=name, description=desc)
    async def tool_fn(**kwargs: Any) -> str:
        try:
            return execute_tool(name, kwargs)
        except Exception as e:
            logger.error(f"MCP tool {name} 执行失败: {e}")
            return f"错误: {e}"


def _register_all():
    """扫描 get_tools()，逐个注册到 MCP server。

    get_tools() 返回 OpenAI 标准格式：
        [{"type": "function", "function": {"name": ..., "description": ..., "parameters": ...}}, ...]
    """
    if server is None:
        raise RuntimeError(f"没装 mcp 包（{_MCP_IMPORT_ERROR}），不能注册工具")
    n = 0
    for schema in get_tools():
        if schema.get("type") == "function" and "function" in schema:
            _wrap_tool(schema)
            n += 1
    logger.info(f"MCP server 注册完成，共 {n} 个工具")


def _no_mcp_message() -> str:
    return (f"没装 mcp 包（{_MCP_IMPORT_ERROR}），MCP server 起不来。"
            f"这是可选的开发者能力，先执行：pip install \"mcp>=2.0.0\"")


async def main():
    if server is None:
        logger.error(_no_mcp_message())
        print(_no_mcp_message(), file=sys.stderr)
        return
    _register_all()
    logger.info("声行 MCP stdio server 启动")
    # server.run() 内部用 anyio，anyio.run 会检查是否已有 asyncio loop
    # 在已有 event loop 线程里需要手动调 run_stdio_async
    import asyncio as _asyncio
    try:
        await server.run_stdio_async()
    except RuntimeError:
        # 新线程场景——用 server.run()
        server.run()


if __name__ == "__main__":
    # stdio 模式：MCP client 通过 stdin/stdout 通信
    if server is None:
        print(_no_mcp_message(), file=sys.stderr)
        sys.exit(1)
    asyncio.run(main())
