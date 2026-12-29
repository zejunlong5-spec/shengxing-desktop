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
from typing import Any, AsyncIterator, Callable, Optional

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
    "ollama": {
        # 本地 Ollama：零成本、离线可用、100% 隐私。
        # 前置：装 Ollama（https://ollama.com/download）+ ollama pull qwen2.5:7b
        # 设 OLLAMA_API_KEY=local 即可激活（Ollama 实际不需要 key）。
        # 也兼容 vLLM / LM Studio / 任何 OpenAI 兼容本地端点——改 OLLAMA_BASE_URL 就行。
        "base_url": "http://localhost:11434/v1",
        "base_url_env": "OLLAMA_BASE_URL",
        "api_key_env": "OLLAMA_API_KEY",
        "default_model": "qwen2.5:7b",
        "model_env": "OLLAMA_MODEL",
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


# ── 模型级切换（供应商下的具体模型，如 zhipu 的 flash / flashx）─────────
# 白名单：每家可选模型；空列表 = 不限（如 ollama 本地模型名不定）。
_MODELS: dict[str, list[str]] = {
    "zhipu": ["glm-5.3-flash", "glm-5.3-flashx"],
    "deepseek": ["deepseek-v4-flash", "deepseek-v4-pro"],
    "qwen": ["qwen4-max", "qwen3.8-flash"],
    "ollama": [],
}

# 运行时模型覆盖（provider -> model），重启后恢复 .env 默认
_runtime_model: dict[str, str] = {}


def set_runtime_model(provider: str, model: Optional[str]) -> None:
    """设置某供应商的运行时模型；model 传 None/空 = 清除覆盖（回落 .env 默认）。"""
    provider = (provider or "").strip().lower()
    if provider not in _PROVIDERS:
        raise ValueError(f"未知供应商: {provider!r}，可选: {list(_PROVIDERS)}")
    model = (model or "").strip()
    if not model:
        _runtime_model.pop(provider, None)
        return
    allowed = _MODELS.get(provider) or []
    if allowed and model not in allowed:
        raise ValueError(f"供应商 {provider} 不支持模型 {model!r}，可选: {allowed}")
    _runtime_model[provider] = model


def get_runtime_model(provider: Optional[str] = None) -> Optional[str]:
    """读某供应商的运行时模型覆盖（None = 无覆盖，走 .env 默认）。"""
    name = (provider or _runtime_provider or os.getenv("LLM_PROVIDER", "zhipu")).strip().lower()
    return _runtime_model.get(name)


def list_provider_models(provider: str) -> list[str]:
    """某供应商的可选模型白名单（空列表 = 不限）。"""
    return list(_MODELS.get((provider or "").strip().lower()) or [])


def _resolve_model(name: str, cfg: dict) -> str:
    """模型解析优先级：运行时覆盖 > .env > 注册表默认。"""
    return _runtime_model.get(name) or os.getenv(cfg["model_env"], "").strip() or cfg["default_model"]


def provider_has_api_key(name: str) -> bool:
    """只检查凭据是否存在，不构建客户端、不发起网络请求。"""
    cfg = _PROVIDERS[name]
    if os.getenv(cfg["api_key_env"], "").strip():
        return True
    fallback = cfg.get("api_key_fallback_env")
    return bool(fallback and os.getenv(fallback, "").strip())


def list_available_providers() -> list[str]:
    """返回已配置 API Key 的供应商列表（前端切换时只展示可用的）。"""
    return [name for name in _PROVIDERS if provider_has_api_key(name)]


def get_status_provider(name: Optional[str] = None) -> Provider:
    """解析用于展示的供应商配置，不因缺少 API Key 让状态接口失败。

    真正的 LLM 调用仍必须走 get_provider() 并校验 Key；这里仅把空 Key
    用于模型名、运行时覆盖和配置状态展示。
    """
    name = (name or _runtime_provider or os.getenv("LLM_PROVIDER", "zhipu")).strip().lower()
    if name not in _PROVIDERS:
        raise ValueError(f"未知 LLM 供应商: {name!r}，可选: {list(_PROVIDERS)}")
    cfg = _PROVIDERS[name]
    model = _resolve_model(name, cfg)
    base_url = os.getenv(cfg.get("base_url_env", ""), "").strip() or cfg["base_url"]
    return Provider(name=name, base_url=base_url, api_key="", model=model)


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
    model = _resolve_model(name, cfg)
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
    thinking: bool = False,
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
    # ── 推理模型 thinking 参数处理 ──
    # glm-5.3-flash/plus、qwen4-max/mini 等都是"始终思考"的推理模型，
    # 不能关闭 thinking，需要指定 effort 级别 low/high/max
    # deepseek-chat 是普通 chat 模型，不需要 thinking 参数
    _needs_effort = prov.name in ("zhipu", "qwen")
    if _needs_effort:
        effort = "high" if thinking else "low"
        # 不同 provider 参数格式不同
        if prov.name == "zhipu":
            kwargs["extra_body"] = {"thinking": {"type": "enabled", "effort": effort}}
        else:  # qwen
            kwargs["thinking"] = {"type": "enabled", "effort": effort}
        kwargs.pop("max_tokens", None)  # thinking 模式下 max_tokens 被忽略

    logger.debug(
        "LLM chat -> provider={} model={} msgs={} tools={}",
        prov.name, kwargs["model"], len(msgs), len(tools) if tools else 0,
    )
    try:
        # 可选 per-request 覆盖（如日程简报要求短超时、不重试）
        req_client = client
        if timeout is not None or max_retries is not None:
            opts: dict[str, Any] = {}
            if timeout is not None:
                opts["timeout"] = timeout
            if max_retries is not None:
                opts["max_retries"] = max_retries
            req_client = client.with_options(**opts)
        resp = await req_client.chat.completions.create(**kwargs)
    except Exception as e:
        # 自动重试：某些模型（如旧版 glm-4-flash）可能不接受 effort 格式
        # 第一次 400 code=1210 时去掉 thinking 参数重试
        err_msg = str(e)
        if "1210" in err_msg or "thinking" in err_msg.lower():
            logger.warning(f"thinking 参数被拒，尝试不带 thinking 重试: {err_msg[:120]}")
            kwargs.pop("thinking", None)
            if "extra_body" in kwargs:
                kwargs["extra_body"].pop("thinking", None)
                if not kwargs["extra_body"]:
                    kwargs.pop("extra_body", None)
            resp = await client.chat.completions.create(**kwargs)
        else:
            raise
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
        # OpenAI 兼容协议通常在最后一个空 choices chunk 返回用量。
        # 不支持该参数的供应商在真正产出文本前会返回 400，下面做一次降级。
        stream_options={"include_usage": True},
    )
    if tools:
        kwargs["tools"] = tools

    try:
        stream = await client.chat.completions.create(**kwargs)
    except Exception as exc:
        message = str(exc).lower()
        unsupported_option = (
            getattr(exc, "status_code", None) == 400
            and ("stream_options" in message or "include_usage" in message)
            and any(word in message for word in (
                "unknown", "unsupported", "unrecognized", "not support",
                "invalid", "extra_forbidden", "unknown field",
            ))
        )
        if not unsupported_option:
            raise
        kwargs.pop("stream_options", None)
        stream = await client.chat.completions.create(**kwargs)
    async for chunk in stream:
        usage = getattr(chunk, "usage", None)
        if usage is not None:
            yield {
                "type": "usage",
                "usage": usage.model_dump() if hasattr(usage, "model_dump") else dict(usage),
            }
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


async def chat_stream_accumulate(
    messages: list[dict],
    *,
    system: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    tools: Optional[list[dict]] = None,
    on_delta: Optional[Callable[[str], None]] = None,
) -> LLMResponse:
    """流式调用并累积成完整 LLMResponse（结构与 chat() 一致，可直接替换）。

    content 增量通过 on_delta 回调实时推送（供 SSE 打字机）；tool_calls 按 index
    累积还原。on_delta 为 None 时仍可用，但无增量推送（等价一次性拿结果）。

    流式 usage 由 chat_stream 请求 include_usage 并从末尾 chunk 提取；
    不支持该选项的供应商可能仍返回空 usage，不能据此推断未发生模型调用。
    """
    content_parts: list[str] = []
    tool_calls_acc: dict[int, dict] = {}
    usage: dict = {}
    finish = ""
    async for ev in chat_stream(
        messages, system=system, provider=provider, model=model,
        temperature=temperature, max_tokens=max_tokens, tools=tools,
    ):
        etype = ev.get("type")
        if etype == "content":
            piece = ev.get("content") or ""
            if piece:
                content_parts.append(piece)
                if on_delta is not None:
                    try:
                        on_delta(piece)
                    except Exception:   # noqa: BLE001 — 推送失败不能中断生成
                        pass
        elif etype == "tool_call_delta":
            for tc in ev.get("tool_calls") or []:
                idx = tc.get("index")
                if idx is None:
                    continue
                slot = tool_calls_acc.setdefault(
                    idx, {"id": "", "name": "", "arguments": []}
                )
                if tc.get("id"):
                    slot["id"] = tc["id"]
                if tc.get("name"):
                    slot["name"] = tc["name"]
                if tc.get("arguments"):
                    slot["arguments"].append(tc["arguments"])
        elif etype == "usage":
            usage = ev.get("usage") or {}
        elif etype == "done":
            finish = ev.get("finish_reason") or ""
    tool_calls = []
    for idx in sorted(tool_calls_acc):
        s = tool_calls_acc[idx]
        tool_calls.append({
            "id": s["id"],
            "name": s["name"],
            "arguments": "".join(s["arguments"]),
        })
    return LLMResponse(
        content="".join(content_parts),
        tool_calls=tool_calls,
        usage=usage,
        finish_reason=finish,
    )


# ──────────────────────────────────────────────────────────────
# 多模态：把一张图发给视觉模型，返回文本（屏幕截图读取用）
# ──────────────────────────────────────────────────────────────
# 各供应商默认视觉模型，可用环境变量 <PROVIDER>_VISION_MODEL 覆盖（如 ZHIPU_VISION_MODEL）
_VISION_DEFAULTS: dict[str, str] = {
    # 2026-12-29：实测用户智谱 key 调 glm-4v-plus 返回 429「余额不足或无可用资源包」，
    # 而 glm-4v-flash 免费额度可用（识物/读屏实际出字）。默认改 flash，付费账号可设
    # ZHIPU_VISION_MODEL=glm-4v-plus 覆盖。
    "zhipu": "glm-4v-flash",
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
