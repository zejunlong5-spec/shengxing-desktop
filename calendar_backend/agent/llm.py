"""
Agent LLM 调用层
================
支持多供应商切换（智谱 GLM / DeepSeek / 任意 OpenAI 兼容端点）。

设计原则：
- 供应商差异只体现在 base_url / api_key / model，不写死厂商分支；
  新增供应商只需在 _PROVIDERS 里加一条记录。
- 对外统一 chat()（非流式，支持 tools）与 chat_stream()（流式，主输出 content）。
- 凭据全部来自环境变量，缺失时抛可读错误，绝不硬编码回退到真实 key。

环境变量：
    LLM_PROVIDER     默认供应商，可选 zhipu / deepseek，默认 zhipu
    ZHIPU_API_KEY    智谱 key（必填，若用 zhipu）
    ZHIPU_MODEL      智谱模型，默认 glm-4-plus（可改 glm-4-flash 走免费额度）
    DEEPSEEK_API_KEY DeepSeek key（必填，若用 deepseek）
    DEEPSEEK_MODEL   DeepSeek 模型，默认 deepseek-v4-flash（可改 deepseek-v4-pro）
"""
from __future__ import annotations

import asyncio
import json
import os
import threading

# 让直接 `python -m agent.llm` 自测时也能读到 .env；
# 生产环境 main.py 已加载 .env，这里重复调用无害。
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional

from loguru import logger
from openai import AsyncOpenAI

# ──────────────────────────────────────────────────────────────
# 供应商注册表：每家 = base_url + api_key 环境变量名 + 默认 model
# 新增供应商只改这里，不动调用逻辑。
# ──────────────────────────────────────────────────────────────
_PROVIDERS: dict[str, dict[str, str]] = {
    "zhipu": {
        # 智谱 OpenAI Chat Completion 兼容端点（普通 API Key 用此地址）。
        # 若你买的是 GLM Coding Plan，端点改为 https://open.bigmodel.cn/api/coding/paas/v4
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "api_key_env": "ZHIPU_API_KEY",
        "default_model": "glm-4-plus",
        "model_env": "ZHIPU_MODEL",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com",
        "api_key_env": "DEEPSEEK_API_KEY",
        # deepseek-chat / deepseek-reasoner 已于 2026-07-24 弃用，用 v4 系列。
        "default_model": "deepseek-v4-flash",
        "model_env": "DEEPSEEK_MODEL",
    },
    "qwen": {
        # 阿里云百炼千问：OpenAI 兼容 + 原生 function calling，中文工具调用稳、成本低、有免费额度。
        # 主 key 用 QWEN_API_KEY（绑定业务空间专属新域名，性能更稳，qwen4-max 等新模型在此）；
        # 未设 QWEN_API_KEY 时回退 DASHSCOPE_API_KEY（旧公共端点，与 TTS 共用）。
        # base_url 默认公共端点；设 QWEN_BASE_URL 可切到业务空间新域名：
        #   https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "base_url_env": "QWEN_BASE_URL",
        "api_key_env": "QWEN_API_KEY",
        "api_key_fallback_env": "DASHSCOPE_API_KEY",
        # 旧 qwen-plus 全系列已「即将下线」。默认用旗舰 qwen4-max：
        # 能力最强、Agent/工具调用基准领先，单任务成本比上代降约 60%，有 100 万免费额度。
        # 要更省可在 .env 设 QWEN_MODEL=qwen3.8-flash 或 qwen3.7-plus。
        "default_model": "qwen4-max",
        "model_env": "QWEN_MODEL",
    },
}


@dataclass
class Provider:
    """解析后的供应商配置。"""

    name: str
    base_url: str
    api_key: str
    model: str


@dataclass
class LLMResponse:
    """非流式调用的统一返回结构。"""

    content: str
    tool_calls: list[dict] = field(default_factory=list)  # [{id, name, arguments}]
    usage: dict = field(default_factory=dict)
    finish_reason: str = ""
    raw: Any = None


# 按 (base_url, api_key) 缓存 AsyncOpenAI 客户端，避免重复建连
_clients: dict[tuple[str, str], AsyncOpenAI] = {}
# 保护 _clients 的 check-then-act：并发首次访问同一 provider 时只建一个客户端
_clients_lock = threading.Lock()

# 运行时覆盖：前端可在不重启后端的情况下切换供应商（存内存，重启后恢复 .env 默认）
_runtime_provider: Optional[str] = None


def set_runtime_provider(name: Optional[str]) -> None:
    """设置运行时供应商（None 表示清除覆盖，恢复 .env 默认）。"""
    global _runtime_provider
    if name:
        name = name.strip().lower()
        if name not in _PROVIDERS:
            raise ValueError(f"未知供应商: {name!r}，可选: {list(_PROVIDERS)}")
    _runtime_provider = name or None


def get_runtime_provider() -> Optional[str]:
    return _runtime_provider


def list_available_providers() -> list[str]:
    """返回已配置 API Key 的供应商列表（前端切换时只展示可用的）。"""
    out = []
    for name, cfg in _PROVIDERS.items():
        has_key = bool(os.getenv(cfg["api_key_env"], "").strip())
        if not has_key and cfg.get("api_key_fallback_env"):
            has_key = bool(os.getenv(cfg["api_key_fallback_env"], "").strip())
        if has_key:
            out.append(name)
    return out


def get_provider(name: Optional[str] = None) -> Provider:
    """
    解析供应商配置。优先级：传入的 name > 运行时覆盖 > 环境变量 LLM_PROVIDER > 默认 zhipu。
    缺失 API Key 时抛 RuntimeError（带明确的环境变量名提示）。
    """
    name = (name or _runtime_provider or os.getenv("LLM_PROVIDER", "zhipu")).strip().lower()
    if name not in _PROVIDERS:
        raise ValueError(
            f"未知 LLM 供应商: {name!r}，可选: {list(_PROVIDERS)}"
        )
    cfg = _PROVIDERS[name]
    api_key = os.getenv(cfg["api_key_env"], "").strip()
    if not api_key and cfg.get("api_key_fallback_env"):
        api_key = os.getenv(cfg["api_key_fallback_env"], "").strip()
    if not api_key:
        raise RuntimeError(
            f"供应商 {name} 未配置 API Key，请在 .env 中设置 {cfg['api_key_env']}"
        )
    model = os.getenv(cfg["model_env"], "").strip() or cfg["default_model"]
    # base_url 可由环境变量覆盖（如千问切到带 WorkspaceId 的地域新域名），未设则用表内默认
    base_url = os.getenv(cfg.get("base_url_env", ""), "").strip() or cfg["base_url"]
    return Provider(
        name=name,
        base_url=base_url,
        api_key=api_key,
        model=model,
    )


def _build_client(provider: Provider) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=provider.api_key,
        base_url=provider.base_url,
        timeout=60.0,
        max_retries=2,
    )


def _get_client(provider: Provider, *, fresh: bool = False) -> AsyncOpenAI:
    """按 base_url+api_key 取/建 AsyncOpenAI 客户端。

    fresh=True 时返回独立客户端、不写入全局缓存（同步 chat_sync 专用：
    避免与异步路径共享客户端，导致跨事件循环复用而进程崩溃），由调用方负责 close。
    """
    if fresh:
        return _build_client(provider)
    key = (provider.base_url, provider.api_key)
    with _clients_lock:
        if key not in _clients:
            _clients[key] = _build_client(provider)
        return _clients[key]


def _normalize_tool_calls(message: Any) -> list[dict]:
    """把 openai SDK 的 tool_calls 对象转成普通 dict 列表。"""
    out: list[dict] = []
    for tc in message.tool_calls or []:
        fn = tc.function
        out.append(
            {
                "id": tc.id,
                "name": fn.name,
                "arguments": fn.arguments,  # 字符串 JSON，由调用方按需 json.loads
            }
        )
    return out


async def chat(
    messages: list[dict],
    *,
    system: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    tools: Optional[list[dict]] = None,
    timeout: Optional[float] = None,
    max_retries: Optional[int] = None,
    _fresh_client: bool = False,
) -> LLMResponse:
    """
    非流式对话（agent loop 主用此接口，支持 function calling）。
    _fresh_client=True 时用一次性客户端并在结束时 close（同步路径专用）。

    参数：
        messages: 对话历史，[{"role":"user"/"assistant"/"tool", "content":...}, ...]
                  注意：带 name 的 tool 结果消息 role 须为 "tool" 且带 tool_call_id。
        system:   系统提示词，会插到 messages 最前面。
        provider: 覆盖默认供应商（zhipu/deepseek），None 则读 LLM_PROVIDER。
        model:    覆盖该供应商默认模型。
        tools:    OpenAI 格式工具列表，None 表示纯对话。
    """
    prov = get_provider(provider)
    client = _get_client(prov, fresh=_fresh_client)

    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.extend(messages)

    kwargs: dict[str, Any] = dict(
        model=model or prov.model,
        messages=msgs,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    if tools:
        kwargs["tools"] = tools

    logger.debug(
        "LLM chat -> provider={} model={} msgs={} tools={}",
        prov.name, kwargs["model"], len(msgs), len(tools) if tools else 0,
    )
    try:
        # 可选 per-request 覆盖（如日程简报要求短超时、不重试）；
        # None 时沿用客户端默认（60s / 2 次重试），不影响 agent 主链路。
        req_client = client
        if timeout is not None or max_retries is not None:
            opts: dict[str, Any] = {}
            if timeout is not None:
                opts["timeout"] = timeout
            if max_retries is not None:
                opts["max_retries"] = max_retries
            req_client = client.with_options(**opts)
        resp = await req_client.chat.completions.create(**kwargs)
    finally:
        if _fresh_client:
            await client.close()
    choice = resp.choices[0]
    return LLMResponse(
        content=choice.message.content or "",
        tool_calls=_normalize_tool_calls(choice.message),
        usage=resp.usage.model_dump() if resp.usage else {},
        finish_reason=choice.finish_reason or "",
        raw=resp,
    )


async def chat_json(
    messages: list[dict],
    *,
    system: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
) -> dict:
    """
    强制 JSON 输出的对话（nlp_parser 结构化解析用）。
    返回解析后的 dict；模型输出不是合法 JSON 时抛 ValueError。
    用当前运行时供应商（智谱/DeepSeek 均可），不再依赖 Anthropic。
    """
    prov = get_provider(provider)
    client = _get_client(prov)
    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.extend(messages)
    resp = await client.chat.completions.create(
        model=model or prov.model,
        messages=msgs,
        temperature=temperature,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
    )
    raw = (resp.choices[0].message.content or "").strip()
    if not raw:
        raise ValueError("LLM 未返回内容")
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip())


def run_async(coro):
    """在同步上下文里等待一个协程完成。

    兼容两种环境：
    - 无运行中事件循环（FastAPI 同步 def 路由，在线程池执行）→ 直接 asyncio.run；
    - 已有运行中事件循环 → 开新线程跑独立 loop，避免 "cannot be called from a running event loop"。
    """
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is not None:
        box: dict = {}

        def _worker():
            try:
                box["result"] = asyncio.run(coro)
            except BaseException as e:  # noqa: BLE001 — 透传给调用方
                box["error"] = e

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join()
        if "error" in box:
            raise box["error"]
        return box["result"]
    return asyncio.run(coro)


def chat_sync(
    messages: list[dict],
    *,
    system: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    timeout: Optional[float] = None,
    max_retries: Optional[int] = None,
) -> LLMResponse:
    """chat() 的同步版本：provider 不传则跟随运行时切换（UI 切哪家就用哪家）。
    用一次性独立客户端，与异步路径的事件循环隔离，避免跨 loop 复用崩溃。
    timeout/max_retries 可选覆盖默认值（简报等可降级场景用短超时 + 不重试）。"""
    return run_async(
        chat(
            messages,
            system=system,
            provider=provider,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            max_retries=max_retries,
            _fresh_client=True,
        )
    )


async def chat_stream(
    messages: list[dict],
    *,
    system: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    tools: Optional[list[dict]] = None,
) -> AsyncIterator[dict]:
    """
    流式对话（前端打字机效果用）。逐个产出 delta 片段：
        {"type": "content", "content": "..."}   # 文本增量
        {"type": "done", "finish_reason": "..."} # 结束

    说明：带 tools 的复杂调度建议用非流式 chat()（tool_calls 在流式下是分块累积的，
    本接口对 content 流式做了完整支持；tool_call 增量会以 type=tool_call_delta 透传，
    上层如需使用请自行按 index 累积）。
    """
    prov = get_provider(provider)
    client = _get_client(prov)

    msgs: list[dict] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.extend(messages)

    kwargs: dict[str, Any] = dict(
        model=model or prov.model,
        messages=msgs,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )
    if tools:
        kwargs["tools"] = tools

    stream = await client.chat.completions.create(**kwargs)
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.content:
            yield {"type": "content", "content": delta.content}
        if delta.tool_calls:
            # 透传原始增量，上层按需累积
            yield {
                "type": "tool_call_delta",
                "tool_calls": [
                    {
                        "index": tc.index,
                        "id": tc.id,
                        "name": tc.function.name if tc.function else None,
                        "arguments": tc.function.arguments if tc.function else None,
                    }
                    for tc in delta.tool_calls
                ],
            }
        finish = chunk.choices[0].finish_reason
        if finish:
            yield {"type": "done", "finish_reason": finish}


# ──────────────────────────────────────────────────────────────
# 多模态：把一张图发给视觉模型，返回文本（屏幕截图读取用）
# ──────────────────────────────────────────────────────────────
# 各供应商默认视觉模型，可用环境变量 <PROVIDER>_VISION_MODEL 覆盖（如 ZHIPU_VISION_MODEL）
_VISION_DEFAULTS: dict[str, str] = {
    "zhipu": "glm-4v-plus",
    "qwen": "qwen-vl-max",
}


async def chat_with_image(
    image_b64: str,
    prompt: str,
    *,
    provider: str = "zhipu",
    model: Optional[str] = None,
    max_tokens: int = 512,
    temperature: float = 0.3,
) -> str:
    """多模态调用：一张图（base64）+ 提示词 → 文本。

    image_b64 可带或不带 data: 前缀。provider 默认 zhipu（用 ZHIPU_API_KEY）。
    模型优先级：传入 model > <PROVIDER>_VISION_MODEL 环境变量 > _VISION_DEFAULTS。
    """
    prov = get_provider(provider)
    client = _get_client(prov)
    if not model:
        model = (
            os.getenv(f"{provider.upper()}_VISION_MODEL", "").strip()
            or _VISION_DEFAULTS.get(provider)
        )
    if not model:
        raise RuntimeError(f"供应商 {provider} 暂不支持视觉模型，可选: {list(_VISION_DEFAULTS)}")
    src = image_b64.strip()
    if not src.startswith("data:"):
        src = f"data:image/jpeg;base64,{src}"
    msgs = [{
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": src}},
        ],
    }]
    logger.info("LLM vision -> provider={} model={}", prov.name, model)
    resp = await client.chat.completions.create(
        model=model, messages=msgs,
        temperature=temperature, max_tokens=max_tokens,
    )
    return (resp.choices[0].message.content or "").strip()


# ──────────────────────────────────────────────────────────────
# 连通性自测：填好 key 后在 calendar_backend 目录执行
#     python -m agent.llm
# 即可验证当前默认供应商是否可用。
# ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import asyncio

    async def _selftest() -> None:
        try:
            prov = get_provider()
            print(f"[provider] {prov.name}  model={prov.model}  base_url={prov.base_url}")
            r = await chat(
                [{"role": "user", "content": "你好，请用一句话介绍你自己。"}],
                system="你是一个简洁的助手。",
            )
            print(f"[content] {r.content}")
            print(f"[usage]   {r.usage}")
            print(f"[finish]  {r.finish_reason}")
            print("[OK] 调用成功，LLM 层可用。")
        except Exception as e:  # noqa: BLE001
            print(f"[ERROR] {type(e).__name__}: {e}")

    asyncio.run(_selftest())
