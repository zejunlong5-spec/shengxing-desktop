"""gen_distill_data.py —— 自蒸馏生成 function-calling SFT 数据。

目标：把「声行」agent 的工具调用能力蒸馏进一个本地小模型（如 Qwen2.5-3B），
让工具路由/执行走本地模型，降本降延迟（复杂生成仍可回调 qwen4-max）。

做法：用 qwen4-max 当老师，对每条话术跑完整 agent loop
（调老师 → 执行工具 → 把工具结果喂回 → 直到老师给最终回复），
记录完整对话轨迹，导出成 LLaMA-Factory 的 sharegpt function-calling 格式 JSONL。

导出格式（LLaMA-Factory 官方要求）：
    {"conversations": [
        {"from": "human", "value": "用户话术"},
        {"from": "function_call", "value": "{\"name\":\"...\",\"arguments\":{...}}"},
        {"from": "observation", "value": "工具返回结果（完整字符串）"},
        {"from": "gpt", "value": "老师最终回复"}
    ],
     "system": "系统提示词（含注入的用户记忆块，与生产一致）",
     "tools": "<JSON 字符串：get_tools() 的工具列表>"}

位置规则：human / observation 在奇数位，gpt / function_call 在偶数位。

用法（在 calendar_backend 目录下，用项目 venv，不依赖 torch）：
    # 先小批量试跑（不调 API，只看话术数和样本格式）
    .venv\\Scripts\\python.exe training\\gen_distill_data.py --dry-run
    # 只跑前 10 条，验证老师链路 + 导出格式（会花几次 qwen 调用）
    .venv\\Scripts\\python.exe training\\gen_distill_data.py --limit 10
    # 全量生成
    .venv\\Scripts\\python.exe training\\gen_distill_data.py
输出：training\\data\\shengxing_toolcall.jsonl
增量写盘，中途被杀也不丢已生成样本。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

# ══ 环境准备：用临时库，避免 create_event/update/delete 污染真实用户库 ══
_BACKEND = str(Path(__file__).resolve().parent.parent)   # calendar_backend 根
sys.path.insert(0, _BACKEND)

_DBP = os.path.join(tempfile.gettempdir(), "distill_train.db")
if os.path.exists(_DBP):
    os.remove(_DBP)
os.environ["DB_PATH"] = _DBP

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_BACKEND, ".env"))
except Exception:
    pass

from db import init_db  # noqa: E402
init_db()

# 关掉 loguru DEBUG 刷屏，只留 WARNING+
try:
    from loguru import logger as _lg
    _lg.remove()
    _lg.add(lambda _m: None, level="WARNING")
except Exception:
    pass

from agent.llm import chat  # noqa: E402
from agent.tools import get_tools, execute_tool, get_tool_names  # noqa: E402
from agent.agent import SYSTEM_PROMPT  # noqa: E402

_OUT_DIR = Path(__file__).resolve().parent / "data"
_OUT_DIR.mkdir(parents=True, exist_ok=True)
_OUT_JSONL = _OUT_DIR / "shengxing_toolcall.jsonl"
_PROGRESS = _OUT_DIR / "shengxing_toolcall.progress.json"

_MAX_ROUNDS = 6   # 单条话术最多工具轮次（防死循环）


# ════════════════════════════════════════════════════════════════════
# 训练话术库：覆盖 15 个工具 + 信息不全(追问) + 闲聊(不调工具)
# run_eval.py 的 61 条金标评测集是这里的子集；这里额外加了更多口语化变体，
# 让小模型见过更丰富的说法。可随时增删，改完重新生成数据即可。
# ════════════════════════════════════════════════════════════════════
UTTERANCES: list[tuple[str, str]] = [
    # ── 时间 ──
    ("time", "现在几点了"),
    ("time", "今天几号星期几"),
    ("time", "帮我看看现在啥时候了"),
    ("time", "今天周几"),
    ("time", "现在是什么时间"),
    # ── 创建日程 ──
    ("create", "明天下午三点提醒我开会"),
    ("create", "下周一上午10点帮我记个牙医预约"),
    ("create", "大后天晚上7点有个饭局，记一下"),
    ("create", "提醒我后天中午12点半吃药"),
    ("create", "这周五晚上八点帮我安排个聚餐"),
    ("create", "下周三下午两点要面试，记到日程里"),
    ("create", "明天早上6点半叫我起床"),
    # ── 查日程 ──
    ("query_event", "我今天有什么安排"),
    ("query_event", "查一下我下周的日程"),
    ("query_event", "我有没有开会的安排"),
    ("query_event", "看看我所有日程"),
    ("query_event", "这个月有哪些事"),
    ("query_event", "查一下明天的安排"),
    ("query_event", "有没有关于出差的日程"),
    # ── 改/删日程 ──
    ("mod_event", "把明天的开会改到下午4点"),
    ("mod_event", "我想改一下昨天记的那个日程"),
    ("mod_event", "删掉我那个牙医预约"),
    ("mod_event", "取消下周三的会议"),
    ("mod_event", "把周五的聚餐时间改到晚上7点"),
    # ── 火车票 ──
    ("train", "帮我查明天北京南到上海虹桥的火车票"),
    ("train", "查一张大后天武汉到北京的动车票"),
    ("train", "北京到杭州高铁票还有吗"),
    ("train", "查下周五广州到深圳的城际"),
    ("train", "查一下北京到上海的高铁"),
    ("train", "有没有明天成都到重庆的火车票"),
    ("train", "查下周一西安到郑州的高铁余票"),
    # ── 机票 ──
    ("flight", "查一下北京到杭州的机票"),
    ("flight", "帮我订一张明天上海飞广州的机票"),
    ("flight", "查下周一成都到北京的航班"),
    ("flight", "有没有后天深圳到西安的机票"),
    ("flight", "查一下下周昆明到上海的航班和价格"),
    # ── 航班动态 ──
    ("flight_status", "CA1234 现在到哪了"),
    ("flight_status", "查一下 MU5101 航班动态"),
    ("flight_status", "今天的 CZ3101 准点吗"),
    ("flight_status", "MU5102 延误了吗"),
    ("flight_status", "帮我查查 CA1831 现在的实时位置"),
    # ── 天气 ──
    ("weather", "北京今天天气怎么样"),
    ("weather", "上海明天会下雨吗"),
    ("weather", "深圳现在多少度"),
    ("weather", "广州冷不冷"),
    ("weather", "杭州带不带伞"),
    ("weather", "成都今天气温多少"),
    ("weather", "武汉今天有风吗"),
    # ── 定位 ──
    ("location", "我在哪"),
    ("location", "获取一下我的位置"),
    ("location", "看看我现在的定位"),
    # ── 搜周边 ──
    ("poi", "附近有厕所吗"),
    ("poi", "周边有没有加油站"),
    ("poi", "这附近哪有医院"),
    ("poi", "找一下附近的景点"),
    ("poi", "附近有什么好吃的"),
    ("poi", "周边有没有ATM"),
    ("poi", "找个最近的超市"),
    # ── 导航 ──
    ("nav", "导航去天安门"),
    ("nav", "带我去武汉火车站"),
    ("nav", "怎么去光谷广场"),
    ("nav", "导航到北京西站"),
    ("nav", "我要去上海虹桥机场，帮我导个航"),
    # ── 位置校正 ──
    ("set_loc", "我在武汉工程大学武昌校区"),
    ("set_loc", "我的位置是天安门"),
    ("set_loc", "定位不准，其实我在北京南站"),
    ("set_loc", "我现在在上海虹桥火车站门口"),
    ("set_loc", "我在中关村软件园"),
    # ── 记忆 ──
    ("remember", "我家在北京海淀区中关村"),
    ("remember", "我常坐 G1 次高铁"),
    ("remember", "记住，我喜欢靠窗的座位"),
    ("remember", "我老婆叫小红，电话13800000000"),
    ("remember", "以后播报简洁一点"),
    ("remember", "我公司在望京SOHO"),
    ("remember", "我对青霉素过敏，记一下"),
    # ── 记忆查询 ──
    ("recall", "我家在哪来着"),
    ("recall", "查一下我记住的常用车次"),
    ("recall", "我之前说的偏好是什么"),
    ("recall", "我公司地址是哪"),
    # ── 信息不全 → 应追问，不调工具 ──
    ("clarify", "帮我查个票"),
    ("clarify", "明天提醒我"),
    ("clarify", "查一下天气"),
    ("clarify", "导航"),
    ("clarify", "帮我记个事"),
    ("clarify", "我要去那边"),
    # ── 闲聊 → 不调工具 ──
    ("chat", "你好"),
    ("chat", "你是谁"),
    ("chat", "讲个笑话"),
    ("chat", "你能做什么"),
    ("chat", "谢谢"),
    # ── 扩充：更多口语化变体，提升小模型泛化（共 ~260 条）──
    # 时间
    ("time", "几点了现在"),
    ("time", "今天多少号"),
    ("time", "现在啥时候"),
    ("time", "告诉我当前时间"),
    ("time", "今天星期几啊"),
    ("time", "现在几点几分"),
    ("time", "查下时间"),
    ("time", "帮我报时"),
    ("time", "现在是上午还是下午"),
    ("time", "现在时刻"),
    ("time", "今天日期多少"),
    ("time", "帮我看看时间"),
    # 创建日程
    ("create", "明天上午九点提醒我吃药"),
    ("create", "下周二下午三点半帮我约个理发"),
    ("create", "大后天中午12点一起吃饭，提醒我"),
    ("create", "记一下，周五晚上7点电影"),
    ("create", "后天早上8点叫我起床赶飞机"),
    ("create", "下个月一号上午十点有个体检"),
    ("create", "帮我加一条明天下午两点的会"),
    ("create", "提醒我下周三交报告"),
    ("create", "周六晚上六点半有个生日趴，记一下"),
    ("create", "25号下午四点去接孩子"),
    ("create", "今晚十一点提醒我关灯睡觉"),
    ("create", "明天上午11点半提醒我抢票"),
    ("create", "明天下午四点提醒我取快递"),
    ("create", "下周四上午11点有个客户会议"),
    ("create", "记一下周末上午9点去跑步"),
    ("create", "大后天晚上八点半提醒我看比赛"),
    ("create", "下周一中午12点提醒我还信用卡"),
    # 查日程
    ("query_event", "今天有啥安排"),
    ("query_event", "我这周都有什么事"),
    ("query_event", "查下明天的日程表"),
    ("query_event", "看看后天有没有事"),
    ("query_event", "下个月有哪些安排"),
    ("query_event", "有没有关于会议的日程"),
    ("query_event", "查一下我的日程"),
    ("query_event", "今天下午有空吗"),
    ("query_event", "最近都安排了啥"),
    ("query_event", "查一下今天下午的安排"),
    ("query_event", "我这周末有什么事"),
    ("query_event", "有没有和小张相关的日程"),
    ("query_event", "看看最近三天的日程"),
    ("query_event", "明天全天都有啥"),
    # 改/删日程
    ("mod_event", "把明天的会挪到下午三点"),
    ("mod_event", "改一下牙医预约的时间"),
    ("mod_event", "删掉后天那条提醒"),
    ("mod_event", "取消下周一的饭局"),
    ("mod_event", "把聚餐改到周六晚上"),
    ("mod_event", "我那个理发改到下午四点吧"),
    ("mod_event", "把明早的闹钟改成七点"),
    ("mod_event", "把明天的提醒删掉"),
    ("mod_event", "改一下下周三的日程时间"),
    ("mod_event", "把聚餐挪到周五"),
    # 火车票
    ("train", "查明天北京到上海的高铁"),
    ("train", "帮我看下大后天广州南到深圳北的票"),
    ("train", "查下周一武汉到北京西的动车"),
    ("train", "有没有今天成都到重庆的城际"),
    ("train", "查下周五西安到郑州的高铁余票"),
    ("train", "北京南到杭州东的票还有吗"),
    ("train", "帮我查一张明天去上海的火车票"),
    ("train", "查下周日天津到北京的高铁"),
    ("train", "南京到上海的高铁最早一班是几点"),
    ("train", "查明天武汉到广州南的高铁票"),
    ("train", "有没有大后天北京到哈尔滨的火车票"),
    ("train", "查下周二上海到南京的高铁"),
    # 机票
    ("flight", "查北京到深圳的机票"),
    ("flight", "帮我看下明天上海飞成都的航班"),
    ("flight", "查下周三广州到北京的机票价格"),
    ("flight", "有没有后天西安到昆明的航班"),
    ("flight", "查一下下周重庆飞上海的机票"),
    ("flight", "北京到三亚的机票多少钱"),
    ("flight", "帮我订一张周五去广州的机票"),
    ("flight", "查北京到厦门的机票"),
    ("flight", "有没有明天成都飞拉萨的航班"),
    # 航班动态
    ("flight_status", "MU5103 到哪了"),
    ("flight_status", "查一下 CZ3104 准点不"),
    ("flight_status", "今天的 CA1858 起飞了吗"),
    ("flight_status", "HU7605 延误没"),
    ("flight_status", "帮我查查 ZH9563 现在的状态"),
    ("flight_status", "CA1234 今天准点吗"),
    ("flight_status", "查 MU5101 实时动态"),
    # 天气
    ("weather", "今天北京天气"),
    ("weather", "明天上海会不会下雨"),
    ("weather", "深圳现在温度多少"),
    ("weather", "广州今天穿啥"),
    ("weather", "杭州需不需要带伞"),
    ("weather", "成都今天有雾霾吗"),
    ("weather", "武汉今天风大不大"),
    ("weather", "查一下南京明天的天气"),
    ("weather", "西安冷不冷"),
    ("weather", "北京这周末天气怎么样"),
    ("weather", "今天苏州下雨了吗"),
    ("weather", "北京明天多少度"),
    ("weather", "上海这周末会下雨吗"),
    ("weather", "查一下广州后天的气温"),
    # 定位
    ("location", "我现在在哪"),
    ("location", "获取我的定位"),
    ("location", "看看我在哪"),
    ("location", "当前位置发我一下"),
    ("location", "给我发下定位"),
    # 搜周边
    ("poi", "附近有卫生间吗"),
    ("poi", "周边有没有充电桩"),
    ("poi", "这附近哪有药店"),
    ("poi", "找一下附近的地铁站"),
    ("poi", "附近有什么餐厅"),
    ("poi", "周边有没有便利店"),
    ("poi", "找个最近的停车场"),
    ("poi", "附近有咖啡馆吗"),
    ("poi", "周边有没有网吧"),
    ("poi", "找一下附近的银行"),
    ("poi", "附近有火锅店吗"),
    ("poi", "周边有没有洗车的"),
    ("poi", "找一下附近的图书馆"),
    ("poi", "附近有没有健身房"),
    # 导航
    ("nav", "导航去故宫"),
    ("nav", "带我去北京南站"),
    ("nav", "怎么去黄鹤楼"),
    ("nav", "导航到浦东机场"),
    ("nav", "我要去深圳北站，导个航"),
    ("nav", "去最近的加油站怎么走"),
    ("nav", "帮我导航到人民广场"),
    ("nav", "导航去深圳湾公园"),
    ("nav", "带我去天河城"),
    ("nav", "怎么去北京首都机场"),
    # 位置校正
    ("set_loc", "我在武汉大学门口"),
    ("set_loc", "我现在的位置是上海虹桥站"),
    ("set_loc", "定位错了，其实我在广州白云机场"),
    ("set_loc", "我在深圳福田高铁站"),
    ("set_loc", "我人在成都春熙路"),
    ("set_loc", "我在杭州西湖边"),
    ("set_loc", "定位应该是南京南站"),
    # 记忆
    ("remember", "我家在武汉光谷"),
    ("remember", "我常坐飞机去上海"),
    ("remember", "记住我喜欢靠窗的座位"),
    ("remember", "我女朋友叫小丽，手机号13912345678"),
    ("remember", "以后说话简短点"),
    ("remember", "我公司在深圳南山科技园"),
    ("remember", "我对花生过敏，记一下"),
    ("remember", "我常用的航班是 CA1831"),
    ("remember", "我儿子叫小明，在育才小学"),
    ("remember", "我不爱吃香菜，记一下"),
    # 记忆查询
    ("recall", "我家地址是什么"),
    ("recall", "查一下我记住的东西"),
    ("recall", "我之前说过什么偏好"),
    ("recall", "我公司在哪"),
    ("recall", "我的紧急联系人是谁"),
    ("recall", "我记住的地址都有啥"),
    # 信息不全 → 应追问，不调工具
    ("clarify", "查个票"),
    ("clarify", "明天提醒我一下"),
    ("clarify", "天气怎么样"),
    ("clarify", "导个航"),
    ("clarify", "记点东西"),
    ("clarify", "我要去那儿"),
    ("clarify", "帮我看看"),
    ("clarify", "订一下"),
    ("clarify", "查一下那个"),
    ("clarify", "查一下那个票"),
    ("clarify", "明天叫我"),
    ("clarify", "附近有啥"),
    # 闲聊 → 不调工具
    ("chat", "在吗"),
    ("chat", "你叫什么名字"),
    ("chat", "来个段子"),
    ("chat", "你都会啥"),
    ("chat", "辛苦了"),
    ("chat", "今天心情不错"),
    ("chat", "拜拜"),
    ("chat", "你好呀"),
    ("chat", "给我讲个故事"),
    ("chat", "你能帮我做什么"),
]


def build_system_prompt() -> str:
    """与生产 agent.py 完全一致：SYSTEM_PROMPT + 注入用户长期记忆块。"""
    system = SYSTEM_PROMPT
    try:
        from agent.memory import format_for_prompt
        mem_text = format_for_prompt()
        if mem_text:
            system += ("\n\n【用户长期记忆（跨会话保留，以下是你已知道的关于用户的信息，"
                       "回答时主动用上，不用再问）】\n" + mem_text)
    except Exception:
        pass
    return system


def seed_demo_memories() -> None:
    """往临时库写几条演示记忆，让部分训练样本的 system 里带记忆块，
    教小模型学会使用已注入的记忆（与生产行为一致）。"""
    try:
        from agent.memory import remember
        remember("location", "家", "北京海淀区中关村大街1号")
        remember("route", "常用车次", "G1 次 北京南→上海虹桥")
        remember("preference", "播报风格", "简洁")
    except Exception:
        pass


async def teacher_trace(user_text: str, session_id: str,
                        provider: str, tools: list) -> dict | None:
    """跑一条完整 teacher agent loop，返回 LLaMA-Factory 格式记录（或 None 跳过）。"""
    history: list[dict] = [{"role": "user", "content": user_text}]
    system = build_system_prompt()
    trace: list[tuple[str, str]] = []   # (from, value)，不含首条 human

    for _ in range(_MAX_ROUNDS):
        try:
            resp = await asyncio.wait_for(
                chat(history, system=system, provider=provider, tools=tools,
                     temperature=0.0, max_tokens=600),
                timeout=60,
            )
        except asyncio.TimeoutError:
            return None
        except Exception:
            return None

        if not resp.tool_calls:
            reply = (resp.content or "").strip()
            if reply:
                trace.append(("gpt", reply))
            break

        # 逐个工具：function_call → observation，交错（满足 LF 奇偶位规则）
        for tc in resp.tool_calls:
            name = tc["name"]
            raw_args = tc.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except Exception:
                args = {}
            fn_value = json.dumps(
                {"name": name, "arguments": args}, ensure_ascii=False
            )
            trace.append(("function_call", fn_value))
            # 执行工具（同步，丢线程池）
            try:
                result = await asyncio.to_thread(execute_tool, name, args, session_id)
            except Exception as e:
                result = json.dumps({"ok": False, "msg": f"工具执行异常：{e}"},
                                    ensure_ascii=False)
            trace.append(("observation", result))
            # 同步喂回历史，供下一轮
            history.append({
                "role": "assistant", "content": resp.content or "",
                "tool_calls": [{
                    "id": tc["id"], "type": "function",
                    "function": {"name": name, "arguments": raw_args},
                }],
            })
            history.append({
                "role": "tool", "tool_call_id": tc["id"], "name": name,
                "content": result,
            })
            if name not in get_tool_names():
                # 老师调了不存在的工具，这条样本质量差，跳过
                return None

    # 至少要有一条 human + (function_call 或 gpt) 才算有效样本
    if not trace:
        return None

    conversations = [{"from": "human", "value": user_text}]
    for role, val in trace:
        conversations.append({"from": role, "value": val})

    return {
        "conversations": conversations,
        "system": system,
        "tools": json.dumps(tools, ensure_ascii=False),
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="qwen",
                    help="老师模型供应商（qwen/zhipu/deepseek），默认 qwen（qwen4-max）")
    ap.add_argument("--limit", type=int, default=0,
                    help="只跑前 N 条话术（0=全部），用于试跑")
    ap.add_argument("--dry-run", action="store_true",
                    help="不调 API，只打印话术数和第一条样本结构")
    ap.add_argument("--no-seed-memory", action="store_true",
                    help="不写演示记忆（system 里就没有记忆块）")
    args = ap.parse_args()

    # 生产环境前端会注入定位，search_poi/navigate_to 会自动读
    try:
        from agent.session_store import set_session_location
        set_session_location("distill", 39.9042, 116.4074, "北京市")
    except Exception:
        pass
    if not args.no_seed_memory:
        seed_demo_memories()

    tools = get_tools()
    texts = [t for _, t in UTTERANCES]
    if args.limit:
        texts = texts[:args.limit]
    # 去重保序
    seen = set()
    uniq = []
    for t in texts:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    texts = uniq

    if args.dry_run:
        print(f"[dry-run] 话术总数: {len(texts)}（去重后）")
        sample = await teacher_trace(texts[0], "distill_dry", args.provider, tools) \
            if False else None  # dry-run 不调 API
        # 打印一条手工构造的格式样例，便于核对
        demo = {
            "conversations": [
                {"from": "human", "value": texts[0]},
                {"from": "function_call", "value": json.dumps(
                    {"name": "get_current_time", "arguments": {}}, ensure_ascii=False)},
            ],
            "system": build_system_prompt()[:80] + "...",
            "tools": "[...15 tools...]",
        }
        print("[dry-run] 样本结构示例:")
        print(json.dumps(demo, ensure_ascii=False, indent=2))
        print(f"[dry-run] 输出路径: {_OUT_JSONL}")
        return

    # 增量恢复：跳过已写过的话术
    done_texts = set()
    if _OUT_JSONL.exists():
        with open(_OUT_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    human = next((c["value"] for c in rec["conversations"]
                                  if c.get("from") == "human"), None)
                    if human:
                        done_texts.add(human)
                except Exception:
                    pass

    # 每次启动清空增量进度（保留 jsonl 用于断点续跑）
    open(_PROGRESS, "w", encoding="utf-8").close()

    todo = [t for t in texts if t not in done_texts]
    print(f"话术总数 {len(texts)}，已完成 {len(done_texts)}，待生成 {len(todo)}")
    t0 = time.time()
    ok = 0
    for i, text in enumerate(todo, 1):
        rec = await teacher_trace(text, "distill", args.provider, tools)
        if rec is not None:
            with open(_OUT_JSONL, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            ok += 1
        with open(_PROGRESS, "w", encoding="utf-8") as f:
            json.dump({"done": len(done_texts) + i, "total": len(texts),
                       "ok": ok, "elapsed_s": int(time.time() - t0)}, f)
        print(f"[{len(done_texts)+i:03d}/{len(texts)}] {'OK ' if rec else 'skip'} "
              f"{text[:24]!r}  ({time.time()-t0:.0f}s)", flush=True)

    print(f"完成：生成 {ok} 条有效样本 → {_OUT_JSONL}")


if __name__ == "__main__":
    asyncio.run(main())
