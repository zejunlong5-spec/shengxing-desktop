"""端到端自测：验证 agent loop 能正确调用工具（不启动 HTTP 服务，直接调 run_agent）。

用法：在 calendar_backend 目录执行
    .venv\\Scripts\\python.exe -m agent.selftest
"""
import asyncio

from agent.agent import run_agent

CASES = [
    "现在几点了？",
    "我今天有什么安排？",
    "帮我查一下明天北京到上海的火车票。",
]


async def main() -> None:
    for i, text in enumerate(CASES, 1):
        print(f"\n{'=' * 64}")
        print(f"[Case {i}] 用户：{text}")
        print("=" * 64)
        result = await run_agent(text, session_id=f"selftest_{i}")
        print("[工具链]")
        if not result["steps"]:
            print("  （未调用任何工具）")
        for s in result["steps"]:
            print(f"  - {s['tool']}({s['args']}) -> ok={s['ok']}")
            print(f"    预览: {s['result_preview'][:140]}")
        print(f"[回复] {result['reply']}")
        print(f"[usage] {result['usage']}")


if __name__ == "__main__":
    asyncio.run(main())
