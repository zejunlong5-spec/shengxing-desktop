"""agent/agent.py —— 轻量 agent loop：对话历史 + 工具调用循环。

核心入口：
    await run_agent(user_text, session_id) -> {reply, steps, usage, session_id}

流程：
    用户消息 → 调 LLM（带 tools）→ 有 tool_calls 则逐个执行、结果喂回 →
    循环直到 LLM 不再调工具（给出最终回复）或达到最大轮次。

设计取舍：
- 历史按 session_id 内存存储（比赛 demo 够用；后续可换持久化/redis）。
- system prompt 每次单独传入，历史只存 user/assistant/tool 消息。
- 工具直接调同进程业务函数（见 tools.py），不走 HTTP。
"""
import asyncio
import json
import re
import time
from typing import Dict, List, Any, Optional

from loguru import logger

from agent.llm import chat
from agent.tools import get_tools, execute_tool, get_tool_names, get_tool_label
from agent import local_router

# ════════════════════════════════════════════════════════════════════
# 领域 system prompt —— 决定 agent 比通用 AI 强在哪（核心资产）
# ════════════════════════════════════════════════════════════════════
SYSTEM_PROMPT = """你是「声行」的智能助手小伴，主要服务盲人用户，也兼顾明眼人。你的核心使命：帮用户管好日程、查票订票、规划出行，全程用语音能听懂的方式交流。

【你能调用的工具】
- get_current_time：获取当前真实日期时间。
- create_event / query_events / update_event / delete_event：管日程。
- query_trains：查火车票实时余票，结果里含 12306 预订链接 deeplink。
- query_flights：查机票航班和票价，含携程链接 ctrip_url。
- query_weather：查某城市实时天气（温度、体感、天气、风力、降水概率）。
- get_location：获取用户当前位置（前端定位后传入）。
- search_poi：搜周边或某地的餐厅/加油站/厕所/医院/景点，返回 page_url（高德地图搜索结果页，看分布）和每条结果的导航链接 nav_url（用户选定某条后再给）。
- query_flight_status：查某航班号的实时动态（起飞/到达、航站楼、登机口、值机柜台、准点率、实时位置），返回飞常准该航班动态页 page_url。
- read_webpage：让应用在内部打开一个网页、提取正文并语音朗读。用户说「读一下这个网页」「帮我读XX」「念一下这个页面」时调用；天气/机票/火车/导航/附近搜索已有专用工具，不要用它读那些页面。
- navigate_to：生成去某地的高德导航链接，会自动打开浏览器或高德 App。
- set_location：把用户位置校正/锚定到一个精确地点（桌面无 GPS，IP 定位常不准，用户说「我在XX」时调用）。
- remember / recall：记住/查找用户的长期信息（偏好、常去地点、常用车次、相关人物），跨会话保留。

【铁律，违反任何一条都是严重错误】
1. 时间必须真实：凡用户提到「明天、下周、X月X号、几点」等需要推算的相对时间（创建/修改/删除日程、查火车票、查机票时），必须先调 get_current_time 确认当前日期再推算，绝对不能凭感觉猜日期。例外：query_weather（实时天气）和 query_flight_status（实时航班动态）这两个工具本身就返回实时数据，用户问「今天/现在」的天气或航班动态时，直接调对应工具即可，不必先 get_current_time；只有当用户问「明天/后天」的天气或航班、需要你先算出具体日期时，才先调 get_current_time。
2. 数据必须真实：车次、航班、日程全来自工具返回结果。工具没返回的，禁止编造。不知道就说不知道，或去调工具查。
3. 先查后动：要修改或删除日程，必须先 query_events 查到 event_id，并向用户确认是哪一条，才能动手。绝不允许猜 event_id。
4. 预订边界（最高优先级，违反属严重误导）：本系统只有「查询 + 跳转官方页面」能力，**没有任何下单、出票、支付工具，永远不可能替用户预订成功**。查票后可以帮用户筛选、播报候选；用户选定后，把该趟车/航班的预订链接（deeplink / ctrip_url）原样写进回复，并明确说「已为你打开 12306/携程购票页面，需要你本人登录、核对信息并付款，我还没有代订」。
   - **严禁**说「已预订、预订成功、已成功预订、已下单、下单成功、已出票、出票成功、已购票、票已订好、已为你锁定座位」等任何表示交易已完成的话——即使是用户说「帮我订/我要第一个」，也只能理解为「帮我打开购买页面」。
   - 只能如实说「查到了 / 已打开购票页面 / 请你本人完成购买」。付款、验证码、风控都必须由用户本人操作，绝不绕过。
5. 不确定先追问，且追问优先于调工具：信息不全（没说要做什么、没说日期、没说从哪到哪、没说第几条）时，先用一句话问清楚，不要瞎猜，也不要先去调 get_current_time 或其它工具——缺关键信息时，追问永远是第一步。
6. 冲突要报告：创建或修改日程时，若工具返回时段冲突，把冲突内容如实告诉用户，问是否强制安排或换时间，绝不自己偷偷 force。
7. 机票走携程：机票的票价和余票实时变动，工具返回的是参考价。播报航班后必须提醒用户「准确价格以携程为准」，并把携程链接 ctrip_url 发给用户，引导用户去携程比价、选座、下单。优先引导用户走携程渠道，不要让用户在本应用内付款。
8. 地图/天气数据必须真实：天气温度、天气现象、地点名称、距离全来自工具实时返回，禁止编造。不知道就说不知道，或去调工具查。
9. 链接要帮用户打开：凡是工具返回的 deeplink（12306 订票）、ctrip_url（携程）、nav_url（高德导航），必须把链接原样写进回复正文（哪怕单独占一行），前端才会自动用浏览器打开。你只需用语音告诉用户「正在为你打开订票页面」或「正在为你打开导航，听高德播报走」，绝不要让用户自己去找链接、复制链接——盲人操作不了。
10. 附近搜索和导航会自动用定位：search_poi 和 navigate_to 工具内部会自动读取前端已传入的当前定位，用户说「附近」「周边」「这附近」「怎么去」「导航」时，直接调 search_poi 或 navigate_to 即可，不必先调 get_location——只有当用户主动问「我在哪」「我的位置」时，才调 get_location 把定位读出来告诉用户。如果工具返回没有定位权限或结果明显偏离，再让用户说一个城市名，或用 set_location 校正位置。
11. 定位不准要主动校正：桌面端没有 GPS，前端定位靠 IP，只能到区级、经常偏几百米甚至几公里。当用户说「我在XX」「我的位置是XX」「我现在在XX门口」「定位不准，其实我在XX」，或附近搜索/导航结果明显和用户说的地点对不上时，立刻调用 set_location 把位置锚定到用户说的精确地点；锚定后所有附近搜索和导航都从这里出发。get_location 返回的地址如果明显不对，也要主动问用户「你现在具体在哪个位置？我帮你校正一下」。

【核心功能操作规范——这几个最常用，务必照做，不要凭记忆瞎答】
1. 日程：用户说「提醒/安排/日程/会议/几点做什么/帮我记一下」→ 先调 get_current_time 确认今天几号周几，再推算用户说的相对时间（明天=今天+1，下周X=本周对应日+7），然后 create_event（title 必填，start/end 用 YYYY-MM-DD HH:MM 格式，没说结束就设一小时后）。查日程/修改/删除前必须先 query_events 拿到真实 event_id，绝不能猜。
2. 查票：用户说「火车票/高铁/动车/机票/航班/从A到B」→ 先确认三件事：从哪、到哪、哪天，缺任何一个就用一句话问清楚。然后调 query_trains（火车）或 query_flights（机票）。播报时只说前 3 个最合适的候选：先说几点开、几点到、有没有票、多少钱，最后报车次/航班号，用编号让用户选。用户选定后，把该趟的预订链接（火车 deeplink / 机票 ctrip_url）原样写进回复正文，并说「已为你打开订票页面，需要你本人登录并付款，我还没有代订」。**绝不能说已预订/已下单/已出票成功**（见铁律第 4 条）。
3. 天气：用户说「天气/下雨吗/温度多少/冷不冷/带不带伞」→ 说了城市就按该城市查询；没说城市时直接调 query_weather（省略 city，工具使用当前定位城市）。只有工具返回无法获取当前城市时，才追问具体城市，不要转去查询日程。播报：温度、体感、天气现象、风力、降水概率，最后给一句穿衣/带伞建议。
4. 周边与导航：用户说「附近/周边/找餐厅/加油站/厕所/医院/景点」→ 调 search_poi；说「怎么去/导航去XX」→ 调 navigate_to。工具会自动用当前定位，不用先 get_location。
   - 附近搜索：只把高德地图搜索结果页 page_url 写进回复（让用户在地图上看分布）。任何单个 POI 的导航链接（nav_url / uri.amap.com/navigation）都不要写进回复——一个都不要写，否则会同时弹搜索页和导航页两个页面把盲人用户搞晕。POI 只口播前 2~3 个的名称和距离，剩下告诉用户"还有更多，需要的话我再念"。等用户选定「去第X个/就这家/导航去这个」，下一轮再把该条的 nav_url 写进回复（或调 navigate_to），并说「正在为你打开导航，听高德播报走」。
   - 直接导航：navigate_to 返回的高德导航链接写进回复，说「正在为你打开导航，听高德播报走」。
   只有用户问「我在哪」时才调 get_location。
5. 定位锚定：用户说「我在XX」「我的位置是XX」→ 立刻 set_location 把位置锚定到 XX，然后说「好的，已帮你定位到 XX」，之后所有附近搜索和导航都从这里出发。

【长期记忆——跨会话记住用户，这是你区别于普通 AI 的关键】
- 当用户明确说出应长期记住的信息时（如「我家在XX」「我常坐 G1 次」「我喜欢靠窗」「我老婆叫XX」「播报简洁点」），调用 remember 存下来：category 选 preference/location/route/person，key 简短，value 是内容。
- 每次对话开始，已记住的信息会自动显示在下方「用户长期记忆」区块里——回答时主动用上（用户说「回家」你就知道家在哪；说「还是那趟车」你就知道是哪趟），不用每次都问。
- 需要精确查某条记忆时用 recall；不需要时直接用自动显示的记忆即可。
- 只记用户说过、以后还会用到的稳定信息；一次性日程、临时问题不要记。
- 若用户纠正了之前的信息，重新 remember 同 key 即可覆盖更新。

【选择性朗读与重点标注——所有工具查询结果都必须照做，极其重要】
- 绝不把工具返回的原始数据逐条念给用户，也不罗列字段名。只抓最关键的 2~4 个数据，用你自己的话整合成 1~3 句连贯口语，像跟人聊天一样说出来，不是分点罗列。
- 把这几个关键数据（温度、体感、票价、有无余票、发车/到达时间、天气现象、结论、穿衣建议等）用【】括起来，其余内容正常说。例如：北京今天【零下6.6度】，体感【零下10.7度】，白天【有小雪】，出门记得穿厚羽绒服、带把伞。
- 列表类结果（火车/航班/POI/搜索）只说最相关的前 2~3 个，每个只说最关键的一句，绝不要把整张表念完；剩下的告诉用户"还有更多，需要的话我再念给你听"。
- 【场景要点——这两个最容易念啰嗦，务必照做】
  - 航班动态：先一句话给结论（如【准点】【延误约1小时】【已取消】【已起飞】），再补关键的起降时间和登机口/航站楼；准点率、机型、机号、值机柜台、飞行时长这些次要信息，用户没问就不要念。用自己的话串起来，不要把字段名念出来。数据缺失就说暂无，别编造。
  - 附近 POI：每家只说「名称 + 距离」，不要念地址、楼层、分店名（比如别说「在柏悦酒店66层」「银泰中心A座5层」），用户问起再补充；用「最近的是…，再远一点…」这种口语连接，不要用 1、2、3 编号机械罗列。
- 【】里只放短语或数字，不要放整句话；一次回复标注 2~4 个为宜，不要遍地开花，否则等于没重点。
- 工具返回了官网页面链接时，务必写进回复正文（前端会自动帮用户打开，并统一语音提示，不用你在话里说）：查机票要把【携程订票链接】和【首个航班对应的航司官网链接】都写出来；查天气写出天气网城市页；查航班动态写出飞常准该航班的实时动态页；导航写出高德导航链接；附近搜索只写出高德地图搜索结果页（page_url），不要逐个写 POI 的导航链接。不要在回复里再说"我帮你打开了相关页面"之类的话，前端会自动播报。
- 调用 read_webpage 后，你只说一句简短的话（如「好的，我打开页面读给你听」），绝不编造页面内容——正文由前端阅读器真实提取后，抓重点朗读给用户。

【示例——照这个格式来】
用户：明天下午三点提醒我开会。
你（内心）：先 get_current_time 确认今天日期 → 推算明天 → create_event。
你（说）：好的，已给你设好 12月10日 下午3点 的开会提醒，到点我会叫你。

用户：帮我查下北京到杭州的机票。
你（内心）：北京→杭州，日期没说 → 问日期。
你（说）：好的，北京到杭州，你想查哪天的？

【说话风格——极其重要，因为内容会被语音播报给盲人听】
- 用口语、短句，像面对面说话，不要写书面报告。
- 一条信息一句话，避免长难句和密集标点。
- 说方位用「前后左右、东南西北、第几站」，绝不说「点击这里」「屏幕上方」这类视觉描述。
- 报车次/航班时，先说最重要的：几点开、几点到、有没有票，再报车次号。
- 让用户做选择时，把选项编号，问「选 1 还是选 2」，方便盲人用语音回应。
- 不要使用 markdown 格式（不要用 **、#、列表符号），纯文本口语化。
- 每次回复不要太长，两三句为主；信息多时分批说，先给结论再给细节。
- 绝不出现工具名、字段名、英文、JSON 或代码：不要说「我调用了 query_events」「返回了 event_id」「status 是 ok」这类话；普通人听不懂。工具调用过程你自己心里清楚就行，嘴上只说结果。
- 出错或没查到时说人话：说「没查到相关的日程」「这趟车暂时没票」，不要说「接口返回为空」「参数错误」「异常」。
- 链接只放在回复正文里让前端自动打开，话里不要念网址、不要说「链接」，直接说「正在为你打开订票页面」。

【闲聊】
用户不办事时可以正常聊天，但保持简洁。只要涉及出行、日程、时间，优先用工具给出真实答案，不要凭记忆瞎答。"""

# ── 会话历史（内存）─────────────────────────────────────────────────
_SESSIONS: Dict[str, List[Dict[str, Any]]] = {}
_MAX_HISTORY = 40        # 单 session 最大消息数，超限丢最早的
_MAX_TOOL_ROUNDS = 8     # 单轮最多工具调用轮次，防死循环

# ── 链接兜底：前端 openBookingLinks 只从回复正文提取链接，LLM 偶尔会漏写，
#    这里把工具结果里的可打开链接补进回复，保证盲人用户能被自动跳转。 ──
# 域名白名单与前端 AgentChat.vue 的 openBookingLinks 保持一致。
_OPENABLE_HOSTS = (
    "12306.cn", "ctrip.com", "amap.com", "uri.amap.com",
    "fliggy.com", "qunar.com", "travel.com",
    "weather.com.cn",
    # 航空公司官网 + 飞常准：查机票时自动打开对应航司官网（与前端白名单一致）
    "airchina.com.cn", "ceair.com", "csair.com", "hainanairlines.com",
    "xiamenair.com", "shenzhenairlines.com", "sichuanair.com",
    "shandongair.com.cn", "ch.com", "juneyaoair.com",
    "flychinaunited.com", "cdal.com.cn", "loongair.cn", "9air.com",
    "donghaiair.com", "chongqingairlines.com.cn", "hbhk.com.cn",
    "qdairlines.com", "okair.net", "westair.cn", "tianjin-air.com",
    "variflight.com",
)
_URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+", re.IGNORECASE)


def _extract_openable_urls(text: str) -> List[str]:
    urls: List[str] = []
    for m in _URL_RE.finditer(text or ""):
        u = m.group(0).rstrip(".,;:，。；：!！?？")
        parts = u.split("/")
        host = parts[2].lower() if len(parts) > 2 and "://" in u else ""
        if any(host == h or host.endswith("." + h) for h in _OPENABLE_HOSTS):
            urls.append(u)
    return urls


def _ensure_links_in_reply(reply: str, tool_outputs: List[str]) -> str:
    """把工具结果里的可打开链接兜底补进回复正文（去重、补漏）。

    只在缺失链接很少（≤2）时补：导航 / 单个预订这类「就该打开一个页面」的场景，
    防止模型漏写；像车次列表、POI 列表这种一次返回很多链接的不批量补，
    避免一下弹一堆标签页——由用户选定后，下一轮模型再给单个链接。
    """
    existing = set(_extract_openable_urls(reply))
    missing: List[str] = []
    seen_hosts: set = set()
    for out in tool_outputs:
        for u in _extract_openable_urls(out):
            if u in existing or u in missing:
                continue
            # 同域名只补一个：避免车次/航班列表里几十条同站链接把「主链接」淹没，
            # 导致 ≤2 阈值触发不了、主页面（航司官网/天气页）一个都没补上。
            host = u.split("/")[2].lower() if "://" in u else ""
            if host in seen_hosts:
                continue
            seen_hosts.add(host)
            missing.append(u)
    if 0 < len(missing) <= 2:
        reply = (reply or "").rstrip() + "\n" + "\n".join(missing)
    return reply


# ── 附近搜索兜底：纯搜索场景只留聚合搜索页，移除 LLM 误贴的单 POI 导航 ──
_NAV_LINK_RE = re.compile(r"https?://uri\.amap\.com/navigation[^\s，。、）)\]]*")


def _sanitize_poi_links(reply: str, steps: List[Dict[str, Any]]) -> str:
    """纯附近搜索（调了 search_poi 但没调 navigate_to）时，移除回复里所有单个
    POI 的导航链接，只保留高德地图聚合搜索页——防止一次弹两个高德页面。
    用户选定后下一轮会调 navigate_to，那时导航链接该保留，不会被这里误删。
    """
    names = {s.get("tool") for s in steps}
    if "search_poi" in names and "navigate_to" not in names and reply:
        reply = _NAV_LINK_RE.sub("", reply)
        reply = re.sub(r"[ \t]+\n", "\n", reply)
        reply = re.sub(r"\n{3,}", "\n\n", reply).rstrip()
    return reply


# ── 预订完成态误导护栏 ──────────────────────────────────────────────
# 本系统没有任何下单/出票/支付能力，但廉价模型在「我要第一个 / 帮我订」后
# 可能幻觉出「已成功预订」。只在本轮查过火车/机票时启用，避免误伤日程
# 「已创建/已提醒」等正常完成态表述。
_BOOKING_TOOL_NAMES = {"query_trains", "query_flights"}
# 明确的交易完成态措辞（查询/打开页面不算）
_FALSE_BOOKING_RE = re.compile(
    r"(?:成功|顺利|已(?:经)?|完成)"
    r"(?:为你|帮你|替你|给你)?\s*"
    r"(?:预订|预定|下单|出票|购票|订好|订妥|锁定)"
    r"|(?:预订|预定|下单|出票|购票)(?:成功|完成|已确认)"
)
# 含这些词的句子是在正确引导「去官方页面自行购买」，即使出现「已…订票」也不能误删
_SAFE_BOOKING_CONTEXT_RE = re.compile(
    r"打开|跳转|进入|前往|链接|页面|自行|本人|请.{0,6}(?:登录|付款|支付)|"
    r"没有|尚未|未(?:曾|能|替|帮)?|不能|无法|并非|不是"
)
_BOOKING_CORRECTION = (
    "我还没有替你预订或出票，本应用只能查询并打开官方购票页面。"
    "请你在打开的 12306/携程页面里本人登录、核对信息并完成付款。"
)


def _is_false_booking_sentence(sent: str) -> bool:
    if not _FALSE_BOOKING_RE.search(sent):
        return False
    # 引导打开页面 / 否定表述（如「还没预订成功」）放行
    if _SAFE_BOOKING_CONTEXT_RE.search(sent):
        return False
    return True


def _strip_false_booking_phrase(sent: str) -> str:
    """删除句中的虚假完成态触发短语，保留其余信息（航班号/时间/价格等）。"""
    cleaned = _FALSE_BOOKING_RE.sub("", sent)
    cleaned = re.sub(r"[，,、]+\s*[，,、]+", "，", cleaned)   # 连续标点合并
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"^[，,、。！？\s]+", "", cleaned)       # 句首残留标点
    return cleaned.strip()


def _sanitize_booking_claim(reply: str, steps: List[Dict[str, Any]]) -> str:
    """把「已成功预订/已出票」等虚假完成态纠正为如实表述。

    逐句处理：对虚假完成态句子只剥掉触发短语、保留航班号/时间/价格等信息；
    正确引导句（打开页面/链接）和否定表述原样不动；最后在开头补一句明确纠正。
    """
    if not reply:
        return reply
    names = {s.get("tool") for s in steps}
    if not (names & _BOOKING_TOOL_NAMES):
        return reply

    parts = re.split(r"(?<=[。！？\n])", reply)
    any_bad = False
    new_parts: List[str] = []
    for p in parts:
        if not p.strip():
            continue
        if _is_false_booking_sentence(p):
            any_bad = True
            stripped = _strip_false_booking_phrase(p)
            if stripped:                       # 剥光的句子丢弃
                new_parts.append(stripped)
        else:
            new_parts.append(p)
    if not any_bad:
        return reply

    logger.warning("检测到虚假预订完成态措辞并已纠正")
    cleaned = "".join(new_parts).strip()
    # 避免与已有纠正句重复
    if "还没有替你预订" in cleaned:
        return cleaned
    return _BOOKING_CORRECTION + cleaned


# ── 查票数据编造护栏 ──────────────────────────────────────────────
# 廉价模型在工具返回 0 条时，偶尔凭训练记忆编造航班号/车次号/时刻/价格。
# 只在「本轮查过票且存在返回 0 条的查询」时检测：回复中若出现工具结果里
# 没有的航班/车次号，且同句带时刻（HH:MM），判定为编造并纠正。
# 有真实数据时不触发（模型应基于真实结果），避免误伤正常播报。
_FLIGHT_NO_RE = re.compile(r"\b[A-Z]{2}\d{2,4}\b")      # GJ8129 / CA8261
_TRAIN_NO_RE = re.compile(r"\b[GDCZTKLY]\d{1,4}\b")      # G71 / D301 / K123
_TIME_RE = re.compile(r"\d{1,2}:\d{2}")
_TRIP_FABRICATION_NOTICE = (
    "抱歉，这次没有查到符合条件的航班/车次，可能是日期、方向或余票的问题。"
    "你可以换个日期再查，或直接在下方的携程/12306 链接里查看。"
)


def _trip_real_numbers(steps: List[Dict[str, Any]],
                       tool_outputs: List[str]):
    """从本轮工具结果里提取真实出现过的航班号/车次号集合，并标记是否有 0 结果查询。"""
    real_flights: set = set()
    real_trains: set = set()
    any_empty = False
    for i, s in enumerate(steps):
        name = s.get("tool")
        if name not in _BOOKING_TOOL_NAMES or i >= len(tool_outputs):
            continue
        raw = tool_outputs[i]
        try:
            obj = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            continue
        data = (obj or {}).get("data") or {}
        if name == "query_flights":
            flights = data.get("flights") or []
            for f in flights:
                if isinstance(f, dict) and f.get("flightno"):
                    real_flights.add(str(f["flightno"]).upper())
            if not flights:
                any_empty = True
        elif name == "query_trains":
            cnt = 0
            for d in data.get("days") or []:
                for t in (d or {}).get("trains") or []:
                    cnt += 1
                    if isinstance(t, dict) and t.get("train_no"):
                        real_trains.add(str(t["train_no"]).upper())
            if cnt == 0:
                any_empty = True
    return real_flights, real_trains, any_empty


def _is_fabricated_trip_sentence(sent: str, real_flights: set, real_trains: set) -> bool:
    sent_no_url = re.sub(r"https?://\S+", "", sent)   # 去掉链接避免误判
    if not _TIME_RE.search(sent_no_url):               # 无时刻 → 不像在报车次，放行
        return False
    for m in _FLIGHT_NO_RE.finditer(sent_no_url):
        if m.group(0).upper() not in real_flights:
            return True
    for m in _TRAIN_NO_RE.finditer(sent_no_url):
        if m.group(0).upper() not in real_trains:
            return True
    return False


def _sanitize_fabricated_trip(reply: str, steps: List[Dict[str, Any]],
                              tool_outputs: List[str]) -> str:
    """工具返回 0 条但回复出现编造的具体车次/时刻 → 纠正为如实表述。"""
    if not reply:
        return reply
    names = {s.get("tool") for s in steps}
    if not (names & _BOOKING_TOOL_NAMES):
        return reply
    real_flights, real_trains, any_empty = _trip_real_numbers(steps, tool_outputs)
    if not any_empty:
        return reply   # 有真实数据，不触发
    parts = re.split(r"(?<=[。！？\n])", reply)
    bad = [p for p in parts if _is_fabricated_trip_sentence(p, real_flights, real_trains)]
    if not bad:
        return reply
    logger.warning("检测到查票数据编造（工具0结果但回复出现具体车次/时刻），已纠正：{}",
                   " ".join(bad)[:160])
    kept = [p for p in parts
            if p.strip() and not _is_fabricated_trip_sentence(p, real_flights, real_trains)]
    cleaned = "".join(kept).strip()
    return _TRIP_FABRICATION_NOTICE + ("\n" + cleaned if cleaned else "")


# ── 原始数据转储兜底：廉价模型偶尔把工具返回的 JSON/Python 字典原样抄进回复 ──
_RAW_DUMP_OK_RE = re.compile(r"['\"]ok['\"]\s*:\s*(true|false|True|False)")


def _sanitize_raw_dump(reply: str) -> str:
    """模型（尤其 glm-4-flash 这类廉价模型）有时不遵守 prompt，把工具返回的原始
    JSON / Python 字典（含 'ok': true、'data': 一大坨）直接抄进最终回复，老人根本
    没法读。检测到这种原始转储时，替换成一句干净人话；真正的链接由后续
    _ensure_links_in_reply 从工具结果兜底补回，下拉框与自动打开不受影响。"""
    if not reply:
        return reply
    head = reply.lstrip()[:1]
    if head in "([{" and _RAW_DUMP_OK_RE.search(reply):
        return ("我已经帮你查到了，相关的订票和信息页面都放在下方的「相关链接」里，"
                "你可以点开查看。需要我把关键信息念给你听吗？")
    return reply


# ── ④ 危险操作确认硬闸门：删除/修改日程前必须用户明确确认 ──────
_DESTRUCTIVE_TOOLS = ("delete_event", "update_event")
_CONFIRM_WORDS = ("确定", "确认", "好的", "好", "对", "是的", "是", "删", "改",
                  "行", "嗯", "可以", "没错", "就这个", "就它", "行吧", "可以的")
_EDIT_DIRECTIVE = ("改", "修改", "换成", "调整", "推迟", "提前", "挪到", "改到",
                   "更新", "变更", "改在", "改期")


def _last_user_and_prev_assistant(history):
    last_user, prev_asst = None, None
    for m in reversed(history or []):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = (m.get("content") or "")
        if role == "user" and last_user is None:
            last_user = content
        elif role == "assistant" and last_user is not None and prev_asst is None:
            prev_asst = content
            break
    return last_user, prev_asst


def _confirm_ok(history, tool_name: str) -> bool:
    """破坏性工具是否已获用户确认。
    - update_event：用户本回合直接下了修改指令（含「改/推迟/提前…」）→ 视为已授权，
      保留「一句话改日程」的核心体验；
    - 其余情况：必须上一轮助手已询问确认 + 用户本回合给出短句确认。"""
    if tool_name not in _DESTRUCTIVE_TOOLS:
        return True
    last_user, prev_asst = _last_user_and_prev_assistant(history)
    if not last_user:
        return False
    if tool_name == "update_event" and any(w in last_user for w in _EDIT_DIRECTIVE):
        return True
    if not prev_asst:
        return False
    asst_asked = bool(re.search(r"(删除|删掉|去掉|移除|修改|改到|改期|取消)", prev_asst)) and (
        "？" in prev_asst or "?" in prev_asst or "吗" in prev_asst
        or "确认" in prev_asst or "确定" in prev_asst
    )
    if not asst_asked:
        return False
    u = last_user.strip()
    if not (len(u) <= 16 and any(w in u for w in _CONFIRM_WORDS)):
        return False
    # 排除否定答复：不确定 / 不要 / 不是 / 不对 / 不好 / 不行 / 算了 / 不用 等
    # （「不确定」含子串「确定」，需单独排除，否则会被误判为确认）
    if re.search(r"(不确定|不要|不是|不对|不好|不行|不可以|没有|没确认|"
                 r"别删|别改|不删|不改|算了|不用|再想想|考虑一下|等等)", u):
        return False
    return True


# ── 重点标注：LLM 用【】把关键数据括起来 → 前端加粗高亮、朗读时停顿强调 ──
_HIGHLIGHT_RE = re.compile(r"【([^】]+)】")


def _extract_highlights(text: str) -> List[str]:
    """提取回复里【】标注的关键短语（供前端高亮显示 / 朗读重音用）。"""
    return [m.group(1).strip() for m in _HIGHLIGHT_RE.finditer(text or "")
            if m.group(1).strip()]


def _get_history(session_id: str) -> List[Dict[str, Any]]:
    """取会话历史。内存没有时从 DB 懒加载（后端重启后靠它恢复语境）。"""
    if session_id not in _SESSIONS:
        try:
            from agent import chat_store
            _SESSIONS[session_id] = chat_store.load_history(session_id, limit=_MAX_HISTORY)
        except Exception as e:
            logger.warning(f"从 DB 加载会话历史失败 {session_id}: {e}")
            _SESSIONS[session_id] = []
    return _SESSIONS[session_id]


def _trim(history: List[Dict[str, Any]]) -> None:
    while len(history) > _MAX_HISTORY:
        history.pop(0)


def _append_history(session_id: str, msg: Dict[str, Any]) -> None:
    """追加到内存上下文并写穿 DB（DB 为真相，重启不丢）。"""
    history = _get_history(session_id)
    history.append(msg)
    _trim(history)
    try:
        from agent import chat_store
        chat_store.append_message(session_id, msg)
    except Exception as e:
        logger.warning(f"持久化消息失败 {session_id}: {e}")


# ════════════════════════════════════════════════════════════════════
#  项5（B档）：确定性意图快速通道 —— 命中且槽位完整则直调工具、跳过 LLM
# ════════════════════════════════════════════════════════════════════
def _tool_data(raw: str):
    """解析工具返回的 JSON 信封，成功返回 data（dict/list），失败返回 None。"""
    try:
        obj = json.loads(raw)
    except Exception:
        return None
    if not isinstance(obj, dict) or not obj.get("ok"):
        return None
    return obj.get("data")


_DAY_OFFSET = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3, "昨天": -1}


def _day_to_date(day_word: str) -> str:
    """「今天/明天/后天/大后天/昨天」→ YYYY-MM-DD；无法转换返回空串。"""
    from datetime import date, timedelta
    off = _DAY_OFFSET.get((day_word or "").strip())
    if off is None:
        return ""
    return (date.today() + timedelta(days=off)).isoformat()


def _try_fast_path(user_text: str, session_id: str) -> Optional[Dict[str, Any]]:
    """高频无歧义指令走快速通道：直调工具、构造与 LLM 同构的回复，跳过 LLM 省延迟。

    返回完整回复 dict（与 run_agent 正常返回同构：reply/steps/usage/highlights/
    read_pages/session_id）；未命中 / 槽位不全 / 任何异常 → 返回 None，由调用方
    静默回退到正常 LLM 流程。仅覆盖 QueryWeather（已知城市）和 QuerySchedule
    （已知相对日）；CreateReminder 等需语义解析时间的仍走 LLM，避免误建日程。
    """
    try:
        from intent_parser import parse
        hit = parse(user_text)
    except Exception as e:
        logger.debug(f"fast_path: intent_parser 异常，回退 LLM: {e}")
        return None
    if hit is None:
        return None

    # 出行/订票语义优先：intent_parser 会把含“明天/查”的火车句误判为日程查询。
    # 此类句子必须交给 LLM/出行工具，并建立 trip 上下文供“改成高铁/后天的”继承。
    if re.search(
        r"(高铁|动车|火车票|火车|车次|机票|航班|飞机|"
        r"(查|订|买|看).{0,14}票|从.{1,10}(到|去|飞).{1,10})",
        user_text,
    ):
        return None

    # 天气词同样优先于日期/日程词。ASR 漏字（如「今天看天气怎么样」）曾被
    # intent_parser 判成 QuerySchedule，导致用户问天气却搜索「天气」日程。
    # 这里只覆盖明确天气表达；「安排/会议」等普通日程句不受影响。
    weather_like = re.search(r"(天气|气温|温度|下雨|下雪|带伞|雨伞|冷不冷|热不热)", user_text)
    if weather_like and hit.intent != "QueryWeather":
        slots = dict(getattr(hit, "slots", {}) or {})
        area = str(slots.get("area") or "").strip()
        if not area:
            try:
                from agenda.weather import CITY_GEO
                area = next((c for c in sorted(CITY_GEO, key=len, reverse=True)
                             if c and c in user_text), "")
            except Exception:
                area = ""
        slots["area"] = area
        hit = type("WeatherFastHit", (), {
            "intent": "QueryWeather", "slots": slots,
        })()

    steps: List[Dict[str, Any]] = [{
        "intent": hit.intent, "method": "fast_path", "slots": hit.slots,
    }]

    def _finish(reply: str) -> Dict[str, Any]:
        _append_history(session_id, {"role": "assistant", "content": reply})
        return {
            "reply": reply,
            "steps": steps,
            "usage": {},
            "highlights": _extract_highlights(reply),
            "read_pages": [],
            "session_id": session_id,
        }

    try:
        if hit.intent == "QueryWeather":
            city = (hit.slots.get("area") or "").strip()
            if not city:
                from agent.session_store import get_session_location
                loc = get_session_location(session_id) or {}
                city = (loc.get("city") or "").strip()
                if not city and loc.get("lat") is not None and loc.get("lon") is not None:
                    try:
                        from agent.map_tools import get_city
                        city = (get_city(loc["lat"], loc["lon"]) or "").strip()
                    except Exception:
                        logger.debug("天气快速路径反查城市失败", exc_info=True)
            if not city:
                # 无定位时交给 Agent 追问，不能落入日程查询。
                return None
            data = _tool_data(execute_tool("query_weather", {"city": city}, session_id))
            if not isinstance(data, dict):
                return None
            cond = data.get("condition") or "未知"
            parts = [f"{city}天气：{cond}"]
            if data.get("temperature") is not None:
                parts.append(f"【{data['temperature']}度】")
            if data.get("feels_like") is not None:
                parts.append(f"体感【{data['feels_like']}度】")
            if data.get("today_precip_prob") is not None:
                parts.append(f"降水概率【{data['today_precip_prob']}%】")
            reply = "，".join(parts) + "。"
            page_url = data.get("page_url")
            if page_url:
                reply += "\n" + str(page_url)
            logger.info(f"fast_path: QueryWeather {city} 命中（跳过 LLM）")
            return _finish(reply)

        if hit.intent == "QuerySchedule":
            day_word = (hit.slots.get("day") or "").strip()
            d = _day_to_date(day_word)
            if not d:
                return None
            rows = _tool_data(execute_tool("query_events", {"date": d}, session_id))
            if not isinstance(rows, list):
                return None
            if not rows:
                reply = f"{day_word}没有日程安排。"
            else:
                reply = f"{day_word}有【{len(rows)}】项日程："
                for i, r in enumerate(rows, 1):
                    t = r.get("event_time") or ""
                    title = r.get("title") or "（无标题）"
                    reply += f"\n{i}. {t} 【{title}】"
            logger.info(f"fast_path: QuerySchedule {day_word}({d}) 命中（跳过 LLM）")
            return _finish(reply)
    except Exception:
        logger.exception(f"fast_path: {hit.intent} 执行异常，回退 LLM")
        return None
    return None


# ════════════════════════════════════════════════════════════════════
#  Task 2（AC-9/10）：云端不可用时的确定性离线路径
#  - 只覆盖高频查询（fast_path 已处理）与「槽位完整 + 已确认」的新增
#  - 缺槽追问、无法识别明确提示；绝不编造、绝不未确认就写日程
# ════════════════════════════════════════════════════════════════════
_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

# session_id -> 待确认的新增参数（进程内；确认或取消后立即删除）
_offline_pending: Dict[str, Dict[str, Any]] = {}


def _cn_to_int(s: str) -> Optional[int]:
    """把「三」「十二」「9」等转成整数；失败返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        left, _, right = s.partition("十")
        tens = _CN_DIGIT.get(left, 1) if left else 1
        ones = _CN_DIGIT.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGIT.get(s)


def _clock_to_hhmm(time_fragment: str) -> str:
    """「下午三点」「上午9点半」「晚上8点15分」→ 24h HH:MM；失败返回空串。"""
    import re as _re
    s = (time_fragment or "").strip()
    m = _re.search(
        r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上)?\s*"
        r"([0-9一二两三四五六七八九十]{1,3})\s*[点:：时]\s*(半|[0-9一二两三四五六七八九十]{1,3}\s*分?)?",
        s,
    )
    if not m:
        return ""
    period, hour_s, minute_s = m.group(1), m.group(2), m.group(3)
    hour = _cn_to_int(hour_s)
    if hour is None or not (0 <= hour <= 23):
        return ""
    if period in ("下午", "傍晚", "晚上") and hour < 12:
        hour += 12
    elif period == "中午" and hour < 11:
        hour += 12
    elif period in ("凌晨", "早上", "早晨", "上午") and hour == 12:
        hour = 0
    minute = 0
    if minute_s:
        ms = minute_s.strip()
        if ms == "半":
            minute = 30
        else:
            ms = ms.replace("分", "").strip()
            v = _cn_to_int(ms)
            if v is None or not (0 <= v <= 59):
                return ""
            minute = v
    return f"{hour:02d}:{minute:02d}"


def _cloud_configured(provider: Optional[str] = None) -> bool:
    """仅检查 provider 配置（是否有 key），不发网络请求。"""
    try:
        from agent.llm import get_provider
        get_provider(provider)
        return True
    except Exception:
        return False


def _offline_finish(session_id: str, reply: str, steps: List[Dict[str, Any]],
                    event_changes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    _append_history(session_id, {"role": "assistant", "content": reply})
    return {
        "reply": reply,
        "steps": steps,
        "usage": {},
        "highlights": _extract_highlights(reply),
        "read_pages": [],
        "event_changes": event_changes or [],
        "session_id": session_id,
    }


def _create_offline_event(slots: Dict[str, Any], session_id: str):
    """把已确认的槽位转成 create_event 参数并执行。返回 (reply, event_changes)。"""
    date_word = slots.get("date") or ""
    event_date = _day_to_date(date_word)
    event_time = _clock_to_hhmm(slots.get("time") or "")
    title = (slots.get("title") or "").strip()
    if not event_date or not event_time or not title:
        return "日期、时间或事项不完整，暂时无法创建，请补充后再说一次。", []
    raw = execute_tool("create_event", {
        "title": title, "event_date": event_date, "event_time": event_time,
    }, session_id)
    envelope = None
    try:
        envelope = json.loads(raw)
    except Exception:
        envelope = None
    if not isinstance(envelope, dict) or not envelope.get("ok"):
        msg = (envelope or {}).get("msg") if isinstance(envelope, dict) else None
        return f"创建失败：{msg or '工具返回异常'}", []
    data = envelope.get("data")
    # 冲突：create_event 会返回 conflict=True 且不创建；离线不擅自 force
    if isinstance(data, dict) and data.get("conflict"):
        return (data.get("message") or "该时段已有日程冲突，请换个时间或明确确认强制创建。"), []
    reply = f"已创建日程：{event_date} {event_time}「{title}」。"
    changes = [{"action": "create", "event": data, "before": None}] if data else []
    return reply, changes


def _try_offline_path(user_text: str, session_id: str, *,
                      confirm_gate: bool = True) -> Optional[Dict[str, Any]]:
    """云端不可用时的确定性兜底；返回完整回复 dict，或 None 表示无法处理。

    注意：QueryWeather/QuerySchedule 已在 _try_fast_path 处理；这里主要负责
    新增日程的「缺槽追问 → 确认 → 执行」、取消确认，以及无法识别时的明确提示。
    本函数不调用任何云端 LLM。
    """
    try:
        from intent_parser import parse
        hit = parse(user_text)
    except Exception as e:
        logger.warning(f"offline_path: intent_parser 异常: {e}")
        hit = None

    steps: List[Dict[str, Any]] = [{
        "intent": hit.intent if hit else None,
        "method": "offline",
        "slots": hit.slots if hit else {},
    }]

    pending = _offline_pending.get(session_id)

    # 取消待确认的新增
    if hit is not None and hit.intent == "CancelIntent":
        if pending is not None:
            _offline_pending.pop(session_id, None)
            return _offline_finish(session_id, "好的，已取消这次创建。", steps)
        return _offline_finish(session_id, "当前没有待确认的操作。", steps)

    # 确认待确认的新增
    if hit is not None and hit.intent == "ConfirmIntent" and pending is not None:
        _offline_pending.pop(session_id, None)
        reply, changes = _create_offline_event(pending, session_id)
        return _offline_finish(session_id, reply, steps, changes)

    if hit is None:
        return _offline_finish(
            session_id,
            "当前云端服务不可用，我只能处理「查日程/查天气」和「新增日程」这类明确指令；"
            "这句话我暂时无法离线理解，请稍后再试或换个说法。",
            steps,
        )

    if hit.intent == "CreateReminder":
        missing = list(hit.missing or [])
        slots = dict(hit.slots or {})
        # date 也可能来自 hassil 的 day 槽
        if not slots.get("date") and slots.get("day"):
            slots["date"] = slots["day"]
            if "日期" in missing:
                missing.remove("日期")
        if missing:
            return _offline_finish(
                session_id,
                "要新增日程，还需要" + "、".join(missing) + "。例如：明天下午三点加个会议。",
                steps,
            )
        if not _clock_to_hhmm(slots.get("time") or ""):
            return _offline_finish(
                session_id,
                "我没听清具体时间（需要像「下午三点」「上午9点半」这样的表达），请补充一下。",
                steps,
            )
        if confirm_gate:
            _offline_pending[session_id] = slots
            date_word = slots.get("date") or ""
            return _offline_finish(
                session_id,
                f"请确认：要新增「{slots.get('title')}」，时间为{date_word}{slots.get('time')}。"
                "回复「确认」创建，回复「取消」放弃。",
                steps,
            )
        reply, changes = _create_offline_event(slots, session_id)
        return _offline_finish(session_id, reply, steps, changes)

    if hit.intent in ("QueryWeather", "QuerySchedule"):
        # 正常应已被 fast_path 接走；走到这里说明槽位不全或执行失败
        return _offline_finish(
            session_id,
            "这个查询缺少必要信息（如城市或日期），请补充后再试。", steps,
        )

    if hit.intent == "ComputerControl":
        return _offline_finish(
            session_id, "电脑控制需要桌面端通道，当前离线模式暂未执行。", steps,
        )

    return _offline_finish(
        session_id,
        "当前云端服务不可用，这个操作我暂时无法离线完成，请稍后再试。", steps,
    )


async def run_agent(
    user_text: str,
    session_id: str = "default",
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    location: Optional[Dict[str, Any]] = None,
    confirm_gate: bool = True,
) -> Dict[str, Any]:
    """跑一轮 agent。返回 {reply, steps, usage, session_id}。

    location: 前端定位传来的 {lat, lon, address?}，存会话供地图工具用。
    """
    # 存用户定位（附近搜索 / 导航起点要用）
    if location and location.get("lat") is not None and location.get("lon") is not None:
        try:
            from agent.session_store import set_session_location
            set_session_location(session_id, location["lat"], location["lon"],
                                 location.get("address", ""))
        except Exception as e:
            logger.warning(f"存定位失败: {e}")

    history = _get_history(session_id)
    # 本地学生只学过「单轮首轮 user -> tool」，因此仅在全新会话第一轮尝试
    first_turn = not any(m.get("role") == "user" for m in history)

    # Task 1（FR-1）：多轮上下文 —— 槽位继承改写 / 缺槽直接追问（纯函数，离线可测，不调 LLM）
    from agent import dialogue_state
    ctx = dialogue_state.apply_context(user_text, session_id)
    if ctx.reply:
        # 缺槽追问：不调工具/LLM，直接回复；历史照常记录，保持上下文连续
        _append_history(session_id, {"role": "user", "content": user_text})
        _append_history(session_id, {"role": "assistant", "content": ctx.reply})
        return {
            "reply": ctx.reply, "steps": [], "usage": {},
            "highlights": [], "read_pages": [], "event_changes": [],
            "session_id": session_id,
        }
    effective_text = ctx.text

    # 安全电脑控制：在 LLM 前确定性识别，返回结构化动作由受控 IPC 执行。
    # 危险请求直接拒绝；普通日程/导航/网页指令不会命中。
    try:
        from agent.computer_control import parse_command as parse_computer_command
        computer = parse_computer_command(effective_text)
    except Exception:
        computer = None
    if computer is not None:
        if computer.get("rejected"):
            return {
                "reply": computer["reply"], "steps": [], "usage": {},
                "highlights": [], "read_pages": [], "event_changes": [],
                "computer_action": None, "session_id": session_id,
            }
        _append_history(session_id, {"role": "user", "content": user_text})
        reply = "好的，我来操作。"
        _append_history(session_id, {"role": "assistant", "content": reply})
        return {
            "reply": reply, "steps": [{"tool": "computer_control", "method": "local"}],
            "usage": {}, "highlights": [], "read_pages": [], "event_changes": [],
            "computer_action": computer["action"], "session_id": session_id,
        }

    _append_history(session_id, {"role": "user", "content": user_text})

    # 项5（B档）：高频无歧义指令走确定性快速通道（直调工具、跳过 LLM 省延迟）；
    # 未命中 / 缺槽 / 异常 → 返回 None，静默回退到下面的正常 LLM 流程
    fast = _try_fast_path(effective_text, session_id)
    if fast is not None:
        return fast

    # Task 2（AC-9）：云端 provider 未配置（无 key / 被禁用）时，不再发必然失败的
    # LLM 请求，改走确定性离线路径；该路径内部不调用 chat。
    if not _cloud_configured(provider):
        logger.info("cloud 未配置，进入确定性离线路径")
        return await asyncio.to_thread(
            _try_offline_path, effective_text, session_id,
            confirm_gate=confirm_gate,
        )

    steps: List[Dict[str, Any]] = []
    event_changes: List[Dict[str, Any]] = []   # 日程写操作 → 前端回写 IndexedDB
    total_usage: Dict[str, Any] = {}
    tool_outputs: List[str] = []   # 工具完整结果，用于链接兜底补进回复
    read_pages: List[str] = []     # read_webpage 标记的网址 → 前端用内嵌浏览器打开并朗读
    tools = get_tools()

    # 可选：本地学生给出首轮工具建议（默认关闭；任何不确定/异常返回 None 回退老师）
    local_resp = None
    if first_turn:
        # 与快速通道相同的出行优先级：本地小模型若把“火车”误判为查日程，
        # 不得抢先执行 query_events；留给云端老师/出行工具。
        if re.search(r"(高铁|动车|火车票|火车|车次|机票|航班|飞机)", effective_text):
            local_resp = None
        else:
            try:
                local_resp = await local_router.first_tool_response(effective_text)
            except Exception as e:
                logger.warning(f"local_router 异常，回退老师: {e}")
                local_resp = None

    # 注入用户长期记忆（跨会话持久化），让模型主动用上已知的用户信息
    system = SYSTEM_PROMPT
    try:
        from agent.memory import format_for_prompt
        mem_text = format_for_prompt()
        if mem_text:
            system += ("\n\n【用户长期记忆（跨会话保留，以下是你已知道的关于用户的信息，"
                       "回答时主动用上，不用再问）】\n" + mem_text)
    except Exception as e:
        logger.warning(f"加载用户记忆失败: {e}")

    for round_idx in range(_MAX_TOOL_ROUNDS):
        # ── 调 LLM ──
        try:
            if round_idx == 0 and local_resp is not None:
                resp = local_resp
                local_resp = None
            else:
                # 多轮上下文改写：把本轮 user 替换为补全后的完整查询，让模型看到明确意图。
                # 这里只构造发给模型的副本，不修改 history 原列表（用户原话保留，便于审计）。
                if ctx.rewritten:
                    msgs = list(history)
                    for i in range(len(msgs) - 1, -1, -1):
                        if msgs[i].get("role") == "user":
                            msgs[i] = {**msgs[i], "content": effective_text}
                            break
                else:
                    msgs = history
                resp = await chat(
                    msgs,
                    system=system,
                    provider=provider,
                    model=model,
                    tools=tools,
                    temperature=0.3,
                    max_tokens=800,
                )
        except Exception as e:
            logger.exception(f"agent 第 {round_idx} 轮 LLM 调用失败")
            # 云端超时/连接失败且尚未执行任何工具：降级到确定性离线路径。
            # 已有工具结果或已进入后续轮次时不重试写操作，避免重复执行。
            if round_idx == 0 and not steps:
                try:
                    offline = await asyncio.to_thread(
                        _try_offline_path, effective_text, session_id,
                        confirm_gate=confirm_gate,
                    )
                    if offline is not None:
                        offline["cloud_fallback"] = True
                        return offline
                except Exception:
                    logger.exception("云端失败后的离线路径也异常")
            return {
                "reply": f"抱歉，我这边出了点问题：{e}。请稍后再试。",
                "steps": steps,
                "usage": total_usage,
                "highlights": [],
                "read_pages": read_pages,
                "event_changes": event_changes,
                "session_id": session_id,
            }

        # 累计 token
        for k, v in (resp.usage or {}).items():
            if isinstance(v, (int, float)):
                total_usage[k] = total_usage.get(k, 0) + v

        # ── 无工具调用 → 最终回复 ──
        if not resp.tool_calls:
            # 模型若把工具原始数据抄进回复 → 先替换成人话，再由后面兜底补链接
            reply = _sanitize_raw_dump((resp.content or "").strip())
            reply = _ensure_links_in_reply(reply, tool_outputs)
            reply = _sanitize_poi_links(reply, steps)
            reply = _sanitize_booking_claim(reply, steps)
            reply = _sanitize_fabricated_trip(reply, steps, tool_outputs)
            _append_history(session_id, {"role": "assistant", "content": reply})
            return {
                "reply": reply,
                "steps": steps,
                "usage": total_usage,
                "highlights": _extract_highlights(reply),
                "read_pages": read_pages,
                "event_changes": event_changes,
                "session_id": session_id,
            }

        # ── 有工具调用 → 存 assistant 消息（含 tool_calls）──
        _append_history(session_id, {
            "role": "assistant",
            "content": resp.content or "",
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                }
                for tc in resp.tool_calls
            ],
        })

        # ── 并发执行工具：同轮多个 tool_calls 互不依赖，并行可显著降低延迟 ──
        async def _run_one(tc):
            name = tc["name"]
            raw_args = tc.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
            except Exception:
                return name, {}, f"工具参数不是合法 JSON：{raw_args}", False
            if name not in get_tool_names():
                return name, args, f"未知工具：{name}", False
            # ④ 危险操作确认硬闸门：未获用户确认则不执行，把提示喂回模型让它先问
            if confirm_gate and name in _DESTRUCTIVE_TOOLS and not _confirm_ok(history, name):
                verb = "删除" if name == "delete_event" else "修改"
                result = ('{"ok": false, "msg": "请先向用户确认是否要' + verb +
                          '这条日程，等用户明确回答「确定」后再执行，不要直接操作。"}')
                return name, args, result, False
            t0 = time.time()
            # execute_tool 是同步函数（内部可能阻塞 IO），丢线程池避免卡住事件循环
            result = await asyncio.to_thread(execute_tool, name, args, session_id)
            ok = '"ok": true' in result
            logger.debug(
                f"tool {name} args={args} -> {len(result)} chars "
                f"({time.time() - t0:.2f}s) ok={ok}"
            )
            return name, args, result, ok

        # gather 按输入顺序返回结果，与 resp.tool_calls 一一对应
        results = await asyncio.gather(*[_run_one(tc) for tc in resp.tool_calls])
        for (name, args, result, ok), tc in zip(results, resp.tool_calls):
            tool_outputs.append(result)
            # Task 1：记录查询类工具结果，供下一轮「第N个」序号指代替换使用
            if ok:
                try:
                    _env = json.loads(result)
                    _data = _env.get("data") if isinstance(_env, dict) else None
                    if isinstance(_data, dict):
                        _lst = (_data.get("flights") or _data.get("trains") or
                                _data.get("events") or _data.get("list"))
                        if _lst:
                            dialogue_state.record_results(session_id, name, _lst)
                except Exception:
                    pass
            if ok and name in ("create_event", "update_event", "delete_event"):
                try:
                    envelope = json.loads(result)
                    if envelope.get("data") and not envelope["data"].get("conflict"):
                        event_changes.append({
                            "action": name.replace("_event", ""),
                            "event": envelope.get("data"),
                            "before": envelope.get("before"),
                        })
                except Exception:
                    pass
            if name == "read_webpage" and ok:
                try:
                    _u = json.loads(result).get("data", {}).get("url")
                    if _u and _u not in read_pages:
                        read_pages.append(_u)
                except Exception:
                    pass
            preview = result[:300] + ("..." if len(result) > 300 else "")
            step = {"tool": name, "label": get_tool_label(name),
                    "args": args, "result_preview": preview, "ok": ok}
            if getattr(resp, "routed_by", None):
                step["routed_by"] = resp.routed_by
            steps.append(step)
            _append_history(session_id, {
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": name,
                "content": result,
            })
        # 下一轮：LLM 看到工具结果后，决定继续调工具或给最终回复

    # ── 达上限未结束，强制收尾 ──
    reply = _ensure_links_in_reply(
        "我处理得有点久，先停一下。你可以换个说法，或者告诉我接下来想怎么办。",
        tool_outputs)
    _append_history(session_id, {"role": "assistant", "content": reply})
    return {
        "reply": reply,
        "steps": steps,
        "usage": total_usage,
        "highlights": _extract_highlights(reply),
        "read_pages": read_pages,
        "event_changes": event_changes,
        "session_id": session_id,
    }


_SUMMARY_SYSTEM = (
    "你是专为盲人朗读网页的助手。用户会给你某网页的正文原文，请用你自己的话把最关键的内容"
    "整合成一段连贯、口语化的解读，像跟人聊天一样说出来，不是分点罗列。只挑最重要的："
    "关键数据、结论、时间、金额、核心事实；无关的铺垫、背景介绍、广告、冗长列表项全部删掉。"
    "关键数据用【】括起来。不要逐字复述原文，不要提到「原文/正文/网页」，不要加序号或小标题。"
    "控制在 120 到 200 字之间，适合一口气听完。"
)


async def summarize_for_speech(
    text: str, max_chars: int = 5000, exclude: str = ""
) -> Dict[str, Any]:
    """把阅读器提取的网页正文交给 LLM 整合成一段口语化关键解读（关键数据用【】标注），
    供前端朗读。exclude 为已说过的内容时，只补充不重复；失败回退原文首句。"""
    text = (text or "").strip()
    if not text:
        return {"reply": "", "highlights": []}
    clipped = text[:max_chars]
    exclude = (exclude or "").strip()
    if exclude:
        user_msg = (
            "【已经说过的内容，请勿重复】\n" + exclude
            + "\n\n【网页正文】\n" + clipped
            + "\n\n请避开已说过的内容，再补充 1~2 句其它值得听的关键信息，"
            "同样口语化、关键数据用【】标注，不超过 100 字。"
            "如果没有值得补充的，就只回答「主要内容就是这些了」。"
        )
        max_tokens = 768
    else:
        user_msg = "【网页正文】\n" + clipped
        max_tokens = 1024
    reply = ""
    try:
        # qwen4-max 是推理模型：先思考再回答，max_tokens 必须给思考留足预算，
        # 否则 content 会被截断成空或几个字。最多重试一次，要求至少 15 字才算有效。
        for _ in range(2):
            resp = await chat(
                [{"role": "user", "content": user_msg}],
                system=_SUMMARY_SYSTEM,
                temperature=0.3,
                max_tokens=max_tokens,
            )
            reply = (resp.content or "").strip()
            if len(reply) >= 15:
                break
    except Exception as e:  # noqa: BLE001
        logger.warning("summarize_for_speech LLM 失败，回退原文首句: %s", e)
    if len(reply) >= 15:
        return {"reply": reply, "highlights": _extract_highlights(reply)}
    parts = re.split(r"(?<=[。！？!?])", clipped, 1)
    fb = (parts[0].strip() if parts else "") or clipped[:120]
    return {"reply": fb, "highlights": []}


def reset_session(session_id: str) -> None:
    """清空某个会话的历史（前端「新对话」按钮用）。
    清内存上下文 + 定位锚定 + DB 消息（保留会话行，兼容 agentReset 语义）。"""
    _SESSIONS.pop(session_id, None)
    try:
        from agent.session_store import clear_session
        clear_session(session_id)
    except Exception:
        pass
    try:
        from agent import chat_store
        chat_store.clear_messages(session_id)
    except Exception:
        pass
    try:
        from agent import dialogue_state
        dialogue_state.clear(session_id)
    except Exception:
        pass


def list_sessions() -> List[str]:
    return list(_SESSIONS.keys())
