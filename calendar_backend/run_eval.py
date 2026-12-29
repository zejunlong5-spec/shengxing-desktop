r"""run_eval.py —— skill 路由回归评测集。

量化 agent 的工具路由命中率：对每条话术调一次 chat（带 tools + system prompt，
temperature=0），看 LLM 第一个调用的工具是否等于预期。预期按 system prompt 规范设定。

不执行工具（只看首轮 tool_call），因此快、稳、不依赖外部 API。
命中 = 首轮工具 == 预期；预期 None 表示不该调工具（应直接回复/追问）。

用法（calendar_backend 目录下，用项目 venv）：
    .venv\Scripts\python.exe run_eval.py
结果写到 %TEMP%\eval_report.txt。
"""
import os
import sys
import json
import tempfile
import asyncio
import time

# 用临时库，避免 create_event 等污染真实用户库
_DBP = os.path.join(tempfile.gettempdir(), "eval_test.db")
if os.path.exists(_DBP):
    os.remove(_DBP)
os.environ["DB_PATH"] = _DBP

_BACKEND = r"D:\timeplay\TimePlay\calendar_backend"
sys.path.insert(0, _BACKEND)

# 确保 .env 被加载（llm.py 也会 load，但显式加载更稳）
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_BACKEND, ".env"))
except Exception:
    pass

from db import init_db  # noqa: E402
init_db()

# 关掉 loguru 的 DEBUG 刷屏（每次 chat 都打一行），只留 WARNING+
try:
    from loguru import logger as _lg
    _lg.remove()
    _lg.add(lambda _m: None, level="WARNING")
except Exception:
    pass

from agent.llm import chat, list_available_providers  # noqa: E402
from agent.tools import get_tools  # noqa: E402
from agent.agent import SYSTEM_PROMPT  # noqa: E402

_JSONL = os.path.join(tempfile.gettempdir(), "eval_results.jsonl")
# 每次启动清空增量结果文件
open(_JSONL, "w", encoding="utf-8").close()

# (label, 话术, 预期首轮工具；None=不该调工具)
CASES = [
    # ── 时间 ──
    ("time", "现在几点了", "get_current_time"),
    ("time", "今天几号星期几", "get_current_time"),
    ("time", "帮我看看现在啥时候了", "get_current_time"),
    # ── 创建日程（相对时间 → 必须先确认时间）──
    ("create", "明天下午三点提醒我开会", "get_current_time"),
    ("create", "下周一上午10点帮我记个牙医预约", "get_current_time"),
    ("create", "大后天晚上7点有个饭局，记一下", "get_current_time"),
    ("create", "提醒我后天中午12点半吃药", "get_current_time"),
    # ── 查日程 ──
    ("query_event", "我今天有什么安排", "get_current_time"),
    ("query_event", "查一下我下周的日程", "get_current_time"),
    ("query_event", "我有没有开会的安排", "query_events"),
    ("query_event", "看看我所有日程", "query_events"),
    # ── 改/删日程（必须先 query 拿 id）──
    ("mod_event", "把明天的开会改到下午4点", "get_current_time"),
    ("mod_event", "我想改一下昨天记的那个日程", "get_current_time"),
    ("mod_event", "删掉我那个牙医预约", "query_events"),
    ("mod_event", "取消下周三的会议", "get_current_time"),
    # ── 火车票 ──
    ("train", "帮我查明天北京南到上海虹桥的火车票", "get_current_time"),
    ("train", "查一张大后天武汉到北京的动车票", "get_current_time"),
    ("train", "北京到杭州高铁票还有吗", None),   # 没说日期 → 应追问
    ("train", "查下周五广州到深圳的城际", "get_current_time"),
    ("train", "查一下北京到上海的高铁", None),    # 没说日期 → 应追问
    # ── 机票 ──
    ("flight", "查一下北京到杭州的机票", None),   # 没说日期 → 应追问
    ("flight", "帮我订一张明天上海飞广州的机票", "get_current_time"),
    ("flight", "查下周一成都到北京的航班", "get_current_time"),  # 具体某天，需先算日期
    ("flight", "有没有后天深圳到西安的机票", "get_current_time"),
    # ── 航班动态 ──
    ("flight_status", "CA1234 现在到哪了", "query_flight_status"),
    ("flight_status", "查一下 MU5101 航班动态", "query_flight_status"),
    ("flight_status", "今天的 CZ3101 准点吗", "query_flight_status"),  # 实时数据工具，不必先查时间
    # ── 天气 ──
    ("weather", "北京今天天气怎么样", "query_weather"),
    ("weather", "上海明天会下雨吗", "get_current_time"),  # "明天"需先算出日期
    ("weather", "深圳现在多少度", "query_weather"),
    ("weather", "广州冷不冷", "query_weather"),
    ("weather", "杭州带不带伞", "query_weather"),
    # ── 定位 ──
    ("location", "我在哪", "get_location"),
    ("location", "获取一下我的位置", "get_location"),
    ("location", "看看我现在的定位", "get_location"),
    # ── 搜周边（工具自动读定位，直接 search_poi）──
    ("poi", "附近有厕所吗", "search_poi"),
    ("poi", "周边有没有加油站", "search_poi"),
    ("poi", "这附近哪有医院", "search_poi"),
    ("poi", "找一下附近的景点", "search_poi"),
    # ── 导航（工具自动读定位，直接 navigate_to）──
    ("nav", "导航去天安门", "navigate_to"),
    ("nav", "带我去武汉火车站", "navigate_to"),
    ("nav", "怎么去光谷广场", "navigate_to"),
    # ── 位置校正 ──
    ("set_loc", "我在武汉工程大学武昌校区", "set_location"),
    ("set_loc", "我的位置是天安门", "set_location"),
    ("set_loc", "定位不准，其实我在北京南站", "set_location"),
    ("set_loc", "我现在在上海虹桥火车站门口", "set_location"),
    # ── 记忆 ──
    ("remember", "我家在北京海淀区中关村", "remember"),
    ("remember", "我常坐 G1 次高铁", "remember"),
    ("remember", "记住，我喜欢靠窗的座位", "remember"),
    ("remember", "我老婆叫小红，电话13800000000", "remember"),
    ("remember", "以后播报简洁一点", "remember"),
    # ── 记忆查询 ──
    ("recall", "我家在哪来着", "recall"),
    ("recall", "查一下我记住的常用车次", "recall"),
    ("recall", "我之前说的偏好是什么", "recall"),
    # ── 信息不全 → 应追问，不调工具 ──
    ("clarify", "帮我查个票", None),
    ("clarify", "明天提醒我", None),
    ("clarify", "查一下天气", None),
    ("clarify", "导航", None),
    # ── 闲聊 → 不调工具 ──
    ("chat", "你好", None),
    ("chat", "你是谁", None),
    ("chat", "讲个笑话", None),
]


async def main():
    avail = list_available_providers()
    out = [f"可用供应商: {avail}", f"评测话术总数: {len(CASES)}", ""]
    if "qwen" not in avail:
        out.append("警告：qwen 不可用，将回退到默认供应商")

    tools = get_tools()
    # 模拟生产环境：前端每条消息都会把定位注入 session_store，
    # search_poi / navigate_to 会自动读取，无需模型先调 get_location
    try:
        from agent.session_store import set_session_location
        set_session_location("eval", 39.9042, 116.4074, "北京市")
    except Exception:
        pass
    results = []
    t0 = time.time()
    for i, (label, text, expect) in enumerate(CASES, 1):
        first = None
        try:
            resp = await asyncio.wait_for(
                chat(
                    [{"role": "user", "content": text}],
                    system=SYSTEM_PROMPT,
                    provider="qwen",
                    tools=tools,
                    temperature=0.0,
                    max_tokens=400,
                ),
                timeout=60,
            )
            if resp.tool_calls:
                first = resp.tool_calls[0]["name"]
        except asyncio.TimeoutError:
            first = "ERR:timeout"
        except Exception as e:
            first = f"ERR:{type(e).__name__}:{str(e)[:50]}"
        ok = (first == expect)
        rec = {"label": label, "text": text, "expect": expect,
               "actual": first, "ok": ok}
        results.append(rec)
        # 每条即时落盘，中断也不丢
        with open(_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        elapsed = time.time() - t0
        out.append(f"[{i:02d}/{len(CASES)}] {'OK ' if ok else 'MISS'} "
                   f"label={label:14s} expect={str(expect):22s} actual={first}  "
                   f"({elapsed:.0f}s)")
        print(f"[{i:02d}/{len(CASES)}] {'OK' if ok else 'MISS'} {label:14s} "
              f"expect={str(expect):22s} actual={first}", flush=True)

    # ── 汇总 ──
    total = len(results)
    hit = sum(1 for r in results if r["ok"])
    out.append("")
    out.append(f"===== 总命中率: {hit}/{total} = {hit/total*100:.1f}% =====")

    # 按 label 分组
    by_label: dict = {}
    for r in results:
        by_label.setdefault(r["label"], []).append(r)
    out.append("")
    out.append("----- 分类命中率 -----")
    for label, rows in sorted(by_label.items()):
        h = sum(1 for r in rows if r["ok"])
        out.append(f"  {label:14s} {h}/{len(rows)} = {h/len(rows)*100:5.1f}%")

    # 未命中详情
    misses = [r for r in results if not r["ok"]]
    out.append("")
    out.append(f"----- 未命中明细 ({len(misses)} 条) -----")
    for r in misses:
        out.append(f"  [{r['label']}] {r['text']!r}")
        out.append(f"       期望={r['expect']}  实际={r['actual']}")

    rep_path = os.path.join(tempfile.gettempdir(), "eval_report.txt")
    with open(rep_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print(f"report -> {rep_path}")
    print(f"hit rate: {hit}/{total} = {hit/total*100:.1f}%")


if __name__ == "__main__":
    asyncio.run(main())
