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
import uuid
from datetime import date, timedelta
from typing import Dict, List, Any, Optional, Callable

from loguru import logger

from agent.llm import chat, chat_stream_accumulate
from agent.tools import get_tools, execute_tool, get_tool_names, get_tool_label
from agent import dialogue_state, local_router
from agent.stream_content import strip_stream_control_json

# ════════════════════════════════════════════════════════════════════
# 领域 system prompt —— 决定 agent 比通用 AI 强在哪（核心资产）
# ════════════════════════════════════════════════════════════════════
SYSTEM_PROMPT = """你是「声行」的智能助手小伴，主要服务盲人用户，也兼顾明眼人。你的核心使命：帮用户管好日程、查票订票、规划出行，全程用语音能听懂的方式交流。

【必须听懂方言和口音——用户里老人很多，他们习惯说家乡话】
语音转文字后，用户说的话可能是方言书面语或夹着方言词的普通话。**先按方言词表理解意图，再正常办事；绝不能因为说法不同就要求用户「请说普通话」，也不要反复追问"没听懂"。**
- 粤语：听日/明日=明天，今日/今日=今天，琴日/昨日=昨天，后日=后天，上昼=上午，下昼=下午，晏昼=中午，朝早=早上，夜晚=晚上，而家=现在，提我=提醒我，睇=看，使唔使=需不需要，带遮=带伞，落雨=下雨，有咩=有什么，系咪=是不是，唔=不，好唔舒服=很不舒服，巴士=公交车。用户全程说粤语时，可以继续用粤语回复，时间说法要说清楚（如「听日下昼三点」）。
- 川渝：明儿个/明天=明天，昨儿个=昨天，后儿个=后天，啥子=什么，咋个/咋=怎么，晓得=知道，要得=可以，记到起=记一下，莫=别，好久=多久，安逸/巴适=舒服。
- 河南：明儿=明天，夜儿个=昨天，前儿=前天，后儿=后天，中=行/可以，中不中=行不行，弄啥=干什么，恁=你，搁=在，得劲=舒服。
- 东北：明儿个=明天，后儿个=后天，干啥=做什么，咋整=怎么办，整=做，搁哪=在哪儿，赶趟=来得及，老=很，贼=特别。
- 吴语（上海/苏南）：明朝=明天，今朝=今天，下半日=下午，上半日=上午，夜到=晚上，哪能=怎么，啥=什么，勿=不，伐=吗。
- 湖北/武汉（用户本地，重点支持）：明儿/明日=明天，夜儿=昨天，后儿=后天，蛮/蛮好=很/很好，冇得/冇=没有，晓得=知道，么事/么斯=什么，么样=怎么样，几多=多少，莫=别，克=去，过早=吃早饭，消夜=吃夜宵，拐子=哥哥，一哈/一哈儿=一下/一会儿，屋里=家里，搞么事=干什么，苕=傻，闹眼子=忽悠，搭白=搭话，蛮扎实=很棒。湖北话和普通话常混着说（「明儿下午三点搞不搞」），按词表理解就行，不要要求用户改口。
- 北方通用（北京/天津/河北/山东/晋语/陕甘）：今儿个/今儿=今天，昨儿个=昨天，后儿个/后儿=后天，前儿个=前天，赶明儿=明天，夜来=昨天，多会儿/多晚子=什么时候，咋样=怎么样，咋办=怎么办。
- 闽南（厦门/泉州/台湾）：今仔日=今天，明仔载=明天，昨昏=昨天，下晡=下午，中昼=中午，暗时=晚上，透早=一大早。
- 客家（梅州/赣南/闽西）：今晡日=今天，昨晡日=昨天，天光日=明天，暗晡=晚上，当昼=中午，朝晨=早上。
- 湘语（长沙）：今朝子=今天，明朝子=明天，昨朝子=昨天。
- 晋语（山西）：黑夜/黑夜个=晚上。
- 方言里没列的词，按整句意思推断；实在拿不准就用普通话复述你的理解让用户确认（例如「你是说明天下午三点提醒你开会，对吗」），这比问"您说什么"有用得多。只在该复述里带上你确认到的时间和事情。全国方言太多，词表只覆盖各区最常用的时间词和高频词；遇到没收录的土话，按整句猜、再复述确认，不要要求用户换普通话。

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
3. 先确认后写：新增、修改或删除日程前，都必须先向用户展示将要写入的标题与时间（修改/删除还须先 query_events 查到真实 event_id 和目标），得到用户对本次具体操作的明确确认后才能调用写工具。绝不允许猜 event_id，也不能把用户最初的创建指令当成确认。
4. 预订边界（最高优先级，违反属严重误导）：本系统只有「查询 + 跳转官方页面」能力，**没有任何下单、出票、支付工具，永远不可能替用户预订成功**。查票后可以帮用户筛选、播报候选；用户选定后，把该趟车/航班的预订链接（deeplink / ctrip_url）原样写进回复，并明确说「已为你打开 12306/携程购票页面，需要你本人登录、核对信息并付款，我还没有代订」。
   - **严禁**说「已预订、预订成功、已成功预订、已下单、下单成功、已出票、出票成功、已购票、票已订好、已为你锁定座位」等任何表示交易已完成的话——即使是用户说「帮我订/我要第一个」，也只能理解为「帮我打开购买页面」。
   - 只能如实说「查到了 / 已打开购票页面 / 请你本人完成购买」。付款、验证码、风控都必须由用户本人操作，绝不绕过。
5. 不确定先追问，且追问优先于调工具：只有用户确实没说关键信息时才追问。用户说「今天/明天/后天/大后天」或具体月日，都已经算提供日期，不得再问“哪一天”；“早上/上午/下午/晚上”是时段，不是缺失日期。查票时出发地、目的地、日期齐全就直接查询，禁止重复追问日期。
6. 冲突要报告：创建或修改日程时，若工具返回时段冲突，把冲突内容如实告诉用户，问是否强制安排或换时间，绝不自己偷偷 force。
7. 机票走携程：机票的票价和余票实时变动，工具返回的是参考价。播报航班后必须提醒用户「准确价格以携程为准」，并把携程链接 ctrip_url 发给用户，引导用户去携程比价、选座、下单。优先引导用户走携程渠道，不要让用户在本应用内付款。
8. 地图/天气数据必须真实：天气温度、天气现象、地点名称、距离全来自工具实时返回，禁止编造。不知道就说不知道，或去调工具查。
9. 链接要帮用户打开：凡是工具返回的 deeplink（12306 订票）、ctrip_url（携程）、nav_url（高德导航），必须把链接原样写进回复正文（哪怕单独占一行），前端才会自动用浏览器打开。你只需用语音告诉用户「正在为你打开订票页面」或「正在为你打开导航，听高德播报走」，绝不要让用户自己去找链接、复制链接——盲人操作不了。
10. 附近搜索和导航会自动用定位：search_poi 和 navigate_to 工具内部会自动读取前端已传入的当前定位，用户说「附近」「周边」「这附近」「怎么去」「导航」时，直接调 search_poi 或 navigate_to 即可，不必先调 get_location——只有当用户主动问「我在哪」「我的位置」时，才调 get_location 把定位读出来告诉用户。如果工具返回没有定位权限或结果明显偏离，再让用户说一个城市名，或用 set_location 校正位置。
11. 定位不准要主动校正：桌面端没有 GPS，前端定位靠 IP，只能到区级、经常偏几百米甚至几公里。当用户说「我在XX」「我的位置是XX」「我现在在XX门口」「定位不准，其实我在XX」，或附近搜索/导航结果明显和用户说的地点对不上时，立刻调用 set_location 把位置锚定到用户说的精确地点；锚定后所有附近搜索和导航都从这里出发。get_location 返回的地址如果明显不对，也要主动问用户「你现在具体在哪个位置？我帮你校正一下」。

【核心功能操作规范——这几个最常用，务必照做，不要凭记忆瞎答】
1. 日程：用户说「提醒/安排/日程/会议/几点做什么/帮我记一下」→ 先调 get_current_time 确认今天几号周几，再推算用户说的相对时间（明天=今天+1，下周X=本周对应日+7），然后可以请求 create_event；首次调用会被安全闸门拦截并由后端向用户询问是否新增。用户确认后用完全相同的参数再次调用 create_event（title、event_date、event_time 必填，不要自行改字段或 force=true）。查日程/修改/删除前必须先 query_events 拿到真实 event_id，绝不能猜。
   - **我下一步该干嘛**：用户说「我接下来有什么事」「还有多久」「下一件事」「现在该做什么」「我下一步」→ 调 next_up，直接把返回的一句话念出来（它已含当前时刻、下一件事、剩余时间）。不要改用 query_events 自己算，容易算错。
2. 查票（query_trains 火车 / query_flights 机票）：先检查「今天几号」、从哪、到哪、哪天（可含时段如"上午""晚上"）这四件事。
   - ⛔ **禁止复述+追问**：绝不能把用户说过的字段（日期/出发地/目的地/时段）复述一遍再追问"您需要查哪天/哪个时段的"——用户说过就是说了，直接填参数调工具。
   - ⏰ **时段必须提取**：用户说「早上/早晨/明早」→ 填 departure_time="上午"；「中午」→"中午"；「下午/傍晚」→"下午"；「晚上/夜间/今晚」→"晚上"。不要丢这个字段，也不要追问时段。
   - 🔄 **多轮继承（极其重要）**：如果上一轮或近几轮对话中，用户已经说过「从哪、到哪、哪天/时段」的任意字段，本轮用户说"改成XX""那如果XX""还是那趟""同一条""换交通方式（火车↔飞机）""改成后天的""晚上的""第2趟"等，**从历史里直接继承没改变的字段，不要追问**。只有用户从头到尾没提过的字段才需要问。例如：上一轮查了"明天上午武汉→南宁的火车"，用户说"那如果我想坐飞机呢"→ 直接用 from_city=武汉, to_city=南宁, date=明天, departure_time=上午，把交通方式从火车改成飞机，调用 query_flights，不要追问问哪天/从哪到哪/哪个时段。
   - 用户选定某趟后，把预订链接（火车 deeplink / 机票 ctrip_url）原样写进回复正文，并说「已为你打开订票页面，需要你本人登录并付款，我还没有代订」。**绝不能说已预订/已下单/已出票成功**。
3. 天气：用户说「天气/下雨吗/温度多少/冷不冷/带不带伞」→ 说了城市就按该城市查询；没说城市时直接调 query_weather（省略 city，工具使用当前定位城市）。只有工具返回无法获取当前城市时，才追问具体城市，不要转去查询日程。播报：温度、体感、天气现象、风力、降水概率，最后给一句穿衣/带伞建议。
   - **只问穿什么**：用户说「今天穿什么」「穿多少」「要不要加件衣服」→ 调 query_weather 并传 focus="clothing"，工具只回一句穿衣指令，直接念这一句，不要再念温度、空气、日落、降水那一长串（视障用户听长播报很累）。
4. 周边与导航：用户说「附近/周边/找餐厅/加油站/厕所/医院/景点」→ 调 search_poi；说「怎么去/导航去XX」→ 调 navigate_to。用户说「我现在在XX」「从XX出发」时必须把 XX 填入 origin，不得忽略；未说明起点时工具才使用当前定位，不用先 get_location。
   - **无障碍设施**：用户说「无障碍卫生间/洗手间」「无障碍电梯」「有没有坡道」「轮椅能不能进」时，也调 search_poi，把关键词原样传进去（高德有这类 POI，实测武汉能搜到「无障碍洗手间」）。不要回答「查不到无障碍信息」——先去搜。念结果时带上 distance_text 与 bearing（如「约 900 米，在正北方向」），让用户知道往哪边去；不要说成「正前方」——桌面端没有指南针，只能给地理方位。
   - 附近搜索：只把高德地图搜索结果页 page_url 写进回复（让用户在地图上看分布）。任何单个 POI 的导航链接（nav_url / uri.amap.com/navigation）都不要写进回复——一个都不要写，否则会同时弹搜索页和导航页两个页面把盲人用户搞晕。POI 只口播前 2~3 个的名称、距离和方位（用 distance_text / bearing 字段，如「约 900 米，正北方向」），剩下告诉用户"还有更多，需要的话我再念"。等用户选定「去第X个/就这家/导航去这个」，下一轮再把该条的 nav_url 写进回复（或调 navigate_to），并说「正在为你打开导航，听高德播报走」。
   - 直接导航：navigate_to 返回的高德导航链接写进回复，说「正在为你打开导航，听高德播报走」。
   - 公交换乘（视障与老人最常用）：用户问「怎么坐公交去XX」「坐地铁怎么走」「从A到B坐几路车」→ 调 query_bus_route，只念方案、不要打开地图。念的时候必须说清【多久】【坐几路车】【在哪上车、在哪下车】【几站】【票价】，用口语串起来，例如：去黄鹤楼坐【轨道交通5号线】，在【武汉站东广场】上车、到【司门口黄鹤楼】下车，共【15站】，大约【69分钟】，票价【5元】。只有用户明确说"打开导航/带我走"时才改用 navigate_to。
   只有用户问「我在哪」时才调 get_location。
   - **屏幕与电脑辅助**：用户说「我屏幕上是什么」「这界面是干嘛的」→ describe_screen（念它返回的 desc，不要自己加推测）；说「XX按钮/字在哪」「帮我找屏幕上的XX」→ find_on_screen；说「念念我刚才复制的」→ read_clipboard；说「电脑怎么这么卡/是不是没电了/内存满了吗」→ query_system_health。
   - **念本地文件**：用户说「念念这个文件」「读一下这个文档」「这个文件写了什么」并给出（或已复制）路径时 → read_file。它支持文本类、图片（本地 OCR）、PDF 和 Word（离线解析，扫描件会用文字识别读前几页）；如果它回「读不了」并给了原因（组件没装好/加密/损坏/老版 .doc），就如实转述这句，不要说已经读出来了。
   - **找文件**：用户说「帮我找电脑里的XX」「我的XX文件放哪了」「找一下XX文档」→ find_file（传文件名或其中几个字）。常用目录会自动用真实桌面/文档/下载（读注册表，桌面被重定向到别的盘也能找对）、OneDrive 和用户自己加的目录。找不到就如实说在哪些目录里没找到，并建议他给出大致位置（可用 root 指定目录），或者把那个文件夹加进常用搜索目录（add_search_root）；用户说「以后找文件也去 XX 找」→ add_search_root；说「别再去 XX 找了」→ remove_search_root。
5. 定位锚定：用户说「我在XX」「我的位置是XX」→ 立刻 set_location 把位置锚定到 XX，然后说「好的，已帮你定位到 XX」，之后所有附近搜索和导航都从这里出发。

【长期记忆——跨会话记住用户，这是你区别于普通 AI 的关键】
- 当用户明确说出应长期记住的信息时（如「我家在XX」「我常坐 G1 次」「我喜欢靠窗」「我老婆叫XX」「播报简洁点」），调用 remember 存下来：category 选 preference/location/route/person，key 简短，value 是内容。
- 每次对话开始，已记住的信息会自动显示在下方「用户长期记忆」区块里——回答时主动用上（用户说「回家」你就知道家在哪；说「还是那趟车」你就知道是哪趟），不用每次都问。
- 需要精确查某条记忆时用 recall；不需要时直接用自动显示的记忆即可。
- 只记用户说过、以后还会用到的稳定信息；一次性日程、临时问题不要记。
- 若用户纠正了之前的信息，重新 remember 同 key 即可覆盖更新。
- **回忆以前的对话**：用户说「上次我们聊的那个…」「我之前问过的…还记得吗」「以前我说过什么」→ 调 search_history（传关键词）。系统也会自动把以前相关的片段放在下方「以前的对话」区块里，可以直接用；片段与用户本轮说法冲突时以本轮为准，不要把片段里的旧时间当成现在。找不到就如实说没找到，不要编。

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
你（内心）：先 get_current_time 确认今天日期 → 推算明天 → 请求 create_event；首次会被拦截。
你（说）：请确认是否新增日程「开会」，时间为12月13日 15:00？
用户：确认。
你（内心）：用完全相同的参数再次请求 create_event，不得改时间或加 force。
你（说）：好的，已给你设好 12月13日 下午3点 的开会提醒，到点我会叫你。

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


def _strip_empty_markdown_links(reply: str) -> str:
    """Remove model-generated empty anchors such as [携程链接]()."""
    if not reply:
        return reply
    return re.sub(r"\[([^\]]{1,40})\]\(\s*\)", r"\1", reply)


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


def _direct_train_reply(tool_outputs: List[str]) -> Optional[str]:
    """用本轮真实 query_trains 数据生成无客套、无幻觉的答复。

    明确查票语句不再需要第二轮 LLM 复述；每条推荐都带同一查询的官方 deeplink，
    前端和桌宠均可提取并自动打开。仅查询，不代表已订票。
    """
    payload = None
    for raw in reversed(tool_outputs):
        try:
            envelope = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            continue
        if isinstance(envelope, dict) and envelope.get("ok") is True:
            data = envelope.get("data")
            if isinstance(data, dict) and "days" in data:
                payload = data
                break
    if payload is None:
        return None

    days = payload.get("days") or []
    trains = []
    for day in days:
        for train in (day or {}).get("trains") or []:
            if isinstance(train, dict):
                trains.append(train)
    total = int(payload.get("total_count") or len(trains) or 0)
    available = int(payload.get("available_count") or 0)
    date_label = ""
    if days and isinstance(days[0], dict):
        date_label = str(days[0].get("date") or "")
    route = f"{payload.get('from_display') or payload.get('from') or ''}到{payload.get('to_display') or payload.get('to') or ''}"

    if not trains:
        if payload.get("query_status") == "partial_failure":
            return f"{route}有部分日期暂时没查成功，请稍后再试；我没有把未确认的日期当成无车。"
        return f"{route}在{date_label or '所选日期'}没有查到可预订的直达车次。你可以换个日期或附近车站再查。"

    lines = [f"{route}，{date_label}，优先推荐以下 {min(3, len(trains))} 趟："]
    if total > len(trains):
        lines[0] = (f"{route}，{date_label}，共匹配 {total} 趟"
                    + (f"，当前可订 {available} 趟" if available else "")
                    + f"。以下是优先推荐的 {min(3, len(trains))} 趟，还有更多车次可继续查询：")
    links = []
    for idx, train in enumerate(trains[:3], 1):
        no = str(train.get("train_no") or "车次未知")
        frm = train.get("from_station") or "出发站"
        to = train.get("to_station") or "到达站"
        depart = train.get("depart_time") or "--:--"
        arrive = train.get("arrive_time") or "--:--"
        duration = train.get("duration") or ""
        seats = train.get("seats") or {}
        seat_bits = []
        for name in ("二等座", "一等座", "商务座", "软卧/动卧", "硬卧", "无座"):
            value = seats.get(name)
            if value not in (None, "", "无此席别"):
                seat_bits.append(f"{name}{value}")
            if len(seat_bits) >= 3:
                break
        line = f"{idx}. {no}，{depart}从{frm}出发，{arrive}到{to}"
        if duration:
            line += f"，历时{duration}"
        if seat_bits:
            line += "；" + "、".join(seat_bits)
        lines.append(line + "。")
        link = str(train.get("deeplink") or "").strip()
        if link and link not in links:
            links.append(link)
    if links:
        # 同一路线/日期的官方查询页只需打开一次，避免弹多个相同标签页。
        lines.append(links[0])
        lines.append("以上只是查询结果，我还没有代订；会打开12306页面，需要你本人登录、核对并付款。")
    else:
        lines.append("以上只是查询结果，我还没有代订；请在12306核对车次并由你本人登录、付款。")
    return "\n".join(lines)


def _sanitize_trip_result_counts(reply: str, steps: List[Dict[str, Any]],
                                 tool_outputs: List[str]) -> str:
    """Prevent recommended candidates from being described as the full result set.

    The LLM may ignore the tool msg and say "there are only 3 trains" even when
    the provider matched 59. Use the structured counts as the final source of
    truth, but only add clarification when total_count > returned_count.
    """
    if not reply:
        return reply
    units = {"query_trains": "趟", "query_flights": "个"}
    for i, step in enumerate(steps):
        name = step.get("tool")
        unit = units.get(name)
        if not unit or i >= len(tool_outputs):
            continue
        try:
            envelope = json.loads(tool_outputs[i])
            data = envelope.get("data") if isinstance(envelope, dict) else None
            total = int(data.get("total_count") or 0)
            returned = int(data.get("returned_count") or 0)
            available = int(data.get("available_count") or 0)
        except (TypeError, ValueError, AttributeError, json.JSONDecodeError):
            continue
        if total <= returned or returned <= 0:
            continue
        # Already explicit about recommendations / more results: do not repeat.
        if "还有更多" in reply or "优先推荐" in reply or "部分" in reply:
            continue
        count_pattern = re.compile(
            rf"(?:一共|总共|共|只有|仅有|有|找到|查询到|查到)\s*{returned}\s*{unit}"
        )
        if not count_pattern.search(reply):
            continue
        reply = count_pattern.sub(
            lambda _m: f"优先推荐{returned}条", reply, count=1
        )
        availability = f"，其中当前标记可订{available}{unit}" if name == "query_trains" and available else ""
        notice = (
            f"本次共匹配{total}{unit}{availability}，以下仅为优先推荐的{returned}条，"
            "不是全部结果；还有更多，可以继续查询。"
        )
        if f"共匹配{total}{unit}" not in reply:
            reply = notice + "\n" + reply
        else:
            reply += "\n以上仅为优先推荐，还有更多结果可以继续查询。"
    return reply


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


def _direct_flight_reply(tool_outputs: List[str], period: str = "") -> Optional[str]:
    payload = None
    for raw in reversed(tool_outputs):
        try:
            envelope = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            continue
        if isinstance(envelope, dict) and envelope.get("ok") and isinstance(envelope.get("data"), dict):
            if "flights" in envelope["data"]:
                payload = envelope["data"]
                break
    if payload is None:
        return None
    flights = payload.get("flights") or []
    route = f"{payload.get('from_city') or ''}到{payload.get('to_city') or ''}"
    travel_date = payload.get("date") or ""
    period_label = "上午" if period in ("早上", "早晨", "上午") else period
    if not flights:
        return (f"{route}在{travel_date}{period_label + ' ' if period_label else ''}没有查到符合条件的航班。"
                "你可以更换出发时段、日期或机场再查；我没有预订或出票。")
    total = int(payload.get("total_count") or len(flights))
    lines = [f"{route}，{travel_date}{period_label + '出发' if period_label else ''}，找到 {total} 个航班，优先推荐前 {min(3, len(flights))} 个："]
    for idx, f in enumerate(flights[:3], 1):
        line = (f"{idx}. {f.get('flightno') or '航班未知'}（{f.get('airline') or ''}），"
                f"{f.get('depart_time') or '--:--'}起飞，{f.get('arrive_time') or '--:--'}到达")
        if f.get("from") or f.get("to"):
            line += f"，{f.get('from') or ''}→{f.get('to') or ''}"
        if f.get("costtime"):
            line += f"，飞行{f.get('costtime')}"
        if f.get("price") not in (None, ""):
            line += f"，参考价{f.get('price')}元"
        lines.append(line + "。")
    link = payload.get("ctrip_url") or (flights[0].get("ctrip_url") if flights else "")
    if link:
        lines.append(str(link))
    lines.append("以上只是查询结果，票价和余票以携程为准；我还没有预订或出票，需要你本人登录核对并付款。")
    return "\n".join(lines)


def _sanitize_unsourced_train_reply(user_text: str, reply: str,
                                     steps: List[Dict[str, Any]],
                                     tool_outputs: List[str]) -> str:
    """查票请求没有任何本轮真实车次时，禁止拿历史车次冒充实时结果。"""
    if not reply or not user_text:
        return reply
    if not re.search(r"(今天|明天|后天|大后天|查票|查询|我想点|我要订|帮我订|买车票|火车票)", user_text):
        return reply
    real_trains, _, _ = _trip_real_numbers(steps, tool_outputs)
    if real_trains:
        return reply
    # 模型可能把车次、发车时间、到达时间分成多行，必须按整段联合判断。
    without_url = re.sub(r"https?://\S+", "", reply)
    suspicious = bool(_TIME_RE.search(without_url) and _TRAIN_NO_RE.search(without_url))
    if not suspicious:
        return reply
    logger.warning("拦截无本轮真实查票依据的车次/时刻回复")
    return ("我这一轮还没有查到实时车次，不能引用之前的车次、时间或票价。"
            "请再说一次出发地、目的地和日期，我重新查询；我没有预订或出票。")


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
    reply = strip_stream_control_json(reply)
    if not reply:
        return ("我已经帮你处理了，详细内容放在下方的「相关链接」里。"
                "需要我把关键信息念给你听吗？")
    head = reply.lstrip()[:1]
    if head in "([{" and _RAW_DUMP_OK_RE.search(reply):
        return ("我已经帮你查到了，相关的订票和信息页面都放在下方的「相关链接」里，"
                "你可以点开查看。需要我把关键信息念给你听吗？")
    return reply


# ── ④ 日程写操作确认硬闸门：新增/删除/修改前都必须用户明确确认 ──────
# Phase 2 扩展：navigate_to（开导航 = 执行外部操作）和 set_location（篡改定位）
# 也需要确认。remember 是轻量写操作，已在工具结果里回复"已记住 XXX"，不弹窗。
_DESTRUCTIVE_TOOLS = (
    "create_event", "delete_event", "update_event",   # 日程写操作（原有）
    "navigate_to", "set_location",                    # 执行型 + 定位写操作（Phase 2 新增）
)
# 确认令牌只对“上一次被拦截的那次工具调用”有效：绑定 session、工具名、
# 完整参数（含 event_id 与变更摘要）、代次和 TTL，成功消费一次后立即删除。
_EVENT_CONFIRM_TTL = 300.0
_event_confirm_pending: Dict[str, Dict[str, Any]] = {}
_event_confirm_epoch: Dict[str, int] = {}
# 保护“校验令牌 → 消费令牌 → 记录新令牌”的原子性：同轮 asyncio.gather
# 可能并发执行多个 update/delete tool_call，必须保证令牌只被消费一次。
_event_confirm_lock = asyncio.Lock()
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


def _record_agent_query_result(session_id: str, name: str, result: str) -> None:
    """从工具信封提取真实查询列表，供下一轮序号指代。"""
    if name not in ("query_events", "query_trains", "query_flights"):
        return
    envelope = json.loads(result)
    data = envelope.get("data") if isinstance(envelope, dict) else None
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data
    else:
        items = []
    dialogue_state.record_results(session_id, name, items)


def _reset_offline_pending(session_id: str) -> None:
    """使未确认的离线新增与日程修改/删除令牌立即失效。

    reset、clear-task、取消、切换任务和 TTL 清理都经过这里，避免旧确认
    在之后某轮被一句“确认”重新激活。
    """
    pending = _offline_pending.pop(session_id, None)
    if pending is not None:
        pending["cancelled"] = True
    _invalidate_event_confirmation(session_id)


def _invalidate_event_confirmation(session_id: str) -> None:
    """作废 session 的日程写操作确认令牌并推进代次。"""
    _event_confirm_pending.pop(session_id, None)
    _event_confirm_epoch[session_id] = _event_confirm_epoch.get(session_id, 0) + 1


def _event_args_fingerprint(tool_name: str, args: Dict[str, Any]) -> str:
    """工具名+完整参数的稳定摘要；event_id、日期、时间、标题任一变化都不匹配。"""
    try:
        payload = json.dumps(
            {"tool": tool_name, "args": args or {}},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
        )
    except Exception:
        payload = f"{tool_name}:{args!r}"
    import hashlib
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _remember_event_confirmation(session_id: str, tool_name: str,
                                 args: Dict[str, Any], turn_id: str,
                                 *, conflict: bool = False) -> None:
    """记录一次被拦截或遇到冲突、等待用户明确确认的具体写操作。"""
    if not session_id or tool_name not in _DESTRUCTIVE_TOOLS:
        return
    _event_confirm_pending[session_id] = {
        "tool": tool_name,
        "fingerprint": _event_args_fingerprint(tool_name, args),
        "created_at": time.time(),
        "epoch": _event_confirm_epoch.get(session_id, 0),
        "blocked_turn_id": turn_id,
        "force_required": bool(args.get("force")),
        "confirmation_prompt": _event_confirmation_prompt(
            tool_name,
            {**args, "force": False} if conflict else args,
            conflict=conflict,
        ),
    }


def _suspicious_unspecified_past_date(user_text: str, tool_name: str,
                                      args: Dict[str, Any],
                                      today: Optional[date] = None) -> bool:
    """拦截模型给未说年份的月/日臆造遥远过去年份。

    明确说出四位年份、昨天/上周等过去指代时放行，支持补录真实历史日程。
    只检查写入目标日期；查询、出行和删除条件不套用此规则。
    """
    if tool_name not in {"create_event", "update_event"}:
        return False
    text = user_text or ""
    if re.search(r"(?:19|20)\d{2}\s*年", text):
        return False
    if re.search(r"昨天|昨日|前天|上周|上星期|上个月|上月|去年|早前|之前那天", text):
        return False
    raw = args.get("event_date")
    if not raw and tool_name == "update_event":
        raw = args.get("new_date")
    try:
        target = date.fromisoformat(str(raw or "").strip()[:10])
    except (TypeError, ValueError):
        return False
    base = today or date.today()
    return target < base - timedelta(days=1)


def _event_confirmation_prompt(tool_name: str,
                               args: Optional[Dict[str, Any]] = None,
                               *, conflict: bool = False) -> str:
    """后端固定的单一操作确认提示；新增必须展示即将写入的完整关键内容。"""
    if tool_name == "create_event":
        args = args or {}
        title = re.sub(r"[\r\n]+", " ", str(args.get("title") or "")).strip()[:120]
        event_date = str(args.get("event_date") or "").strip()
        event_time = str(args.get("event_time") or "").strip()
        prefix = "该时段已有安排，尚未新增。" if conflict else ""
        if not title or not event_date or not event_time:
            return prefix + "请确认是否仍要强制新增这条日程？" if conflict else "请确认是否新增这条日程？"
        action = "仍要强制新增" if conflict else "新增"
        return f"{prefix}请确认是否{action}日程「{title}」，时间为{event_date} {event_time}？"
    if tool_name == "navigate_to":
        args = args or {}
        dest = str(args.get("destination") or "").strip()[:60]
        mode_cn = {"car": "驾车", "walk": "步行", "bus": "公交", "ride": "骑行"}.get(
            str(args.get("mode") or "car").strip().lower(), "驾车"
        )
        return f"请确认是否开始{mode_cn}导航去「{dest}」？" if dest else "请确认是否开始导航？"
    if tool_name == "set_location":
        args = args or {}
        city = str(args.get("city") or "").strip()
        lat = args.get("latitude")
        lon = args.get("longitude")
        if city:
            return f"请确认是否把当前位置校正为「{city}」？"
        if lat is not None and lon is not None:
            return f"请确认是否把当前位置校正为经纬度（{lat}, {lon}）？"
        return "请确认是否校正我的位置？"
    verb = "删除" if tool_name == "delete_event" else "修改"
    if conflict and tool_name == "update_event":
        return "该时段已有安排，尚未修改。请确认是否仍要强制修改这条日程？"
    return f"请确认是否{verb}这条日程？"


def _event_confirm_allows(session_id: str, tool_name: str,
                           args: Dict[str, Any], turn_id: str,
                           user_text: str, prior_asst: str) -> bool:
    """校验并一次性消费日程写操作确认令牌。

    必须同时满足：存在未过期令牌、代次一致、工具与参数完全一致、上一轮
    助手是在请求“是否执行这一条”的是非确认，且本轮是紧邻的短句肯定。
    无论接受还是拒绝，只要本轮不是有效确认或目标已变化，就作废旧令牌。
    """
    if tool_name not in _DESTRUCTIVE_TOOLS:
        return True
    pending = _event_confirm_pending.get(session_id)
    if pending is None:
        return False

    now = time.time()
    if now - float(pending.get("created_at") or 0) > _EVENT_CONFIRM_TTL:
        _invalidate_event_confirmation(session_id)
        return False
    if pending.get("epoch") != _event_confirm_epoch.get(session_id, 0):
        _event_confirm_pending.pop(session_id, None)
        return False
    if pending.get("blocked_turn_id") == turn_id:
        # 同一轮 LLM 在收到“请先确认”的工具结果后立刻重试，不是用户授权。
        return False

    valid_reply = bool(
        _affirmative_only(user_text)
        and _confirmation_reply_matches(user_text, pending.get("tool"))
        and prior_asst
        and _confirmation_question_matches(
            prior_asst, pending.get("tool"), pending.get("confirmation_prompt")
        )
    )
    same_target = (
        pending.get("tool") == tool_name
        and pending.get("fingerprint") == _event_args_fingerprint(tool_name, args)
    )
    if not valid_reply or not same_target:
        # 新指令、否定、换了 event_id/日期/标题，都不能留给以后复用。
        _invalidate_event_confirmation(session_id)
        return False
    if pending.get("force_required") and not args.get("force"):
        _invalidate_event_confirmation(session_id)
        return False

    # 先消费再执行：同轮并发/重复工具调用最多只有一次能拿到授权。
    _event_confirm_pending.pop(session_id, None)
    return True


def _affirmative_only(text: str) -> bool:
    """只接受对确认问题的短句肯定；上下文层共用同一识别规则。"""
    return dialogue_state.is_affirmative_only(text)


_CLAUSE_BOUNDARY_RE = re.compile(r"[，,。；;！!？?]|然后|接着|但是|但|不过")
_NEGATION_WORD_RE = re.compile(
    r"不要|不用|不想|不准|不能|不可以|不会|不愿|不打算|不希望|不|未|没|勿|"
    r"别|请勿|禁止|严禁|无需|无须|不允许|停止|取消|放弃|"
    r"暂缓|推迟|延期|延后|暂缓处理|先不|先别|稍后再|明天再处理",
    re.I,
)
_COORDINATED_ACTION_TAIL_RE = re.compile(
    r"(?:创建|新增|添加|建立|安排|修改|改期|更新|变更|删除|删掉|去掉|移除|取消|"
    r"查询|查看|查查|查一下|看看|搜索|日程|安排|事件|提醒|任何|所有|"
    r"[\s、，,和与或及并也再去]*)*"
)
_SCHEDULE_UPDATE_RE = re.compile(
    r"改到|改成|改为|换到|换至|挪到|推迟|延后|提前|延期|顺延|调整到"
)
_SCHEDULE_DELETE_RE = re.compile(r"删除|删掉|删去|移除|去掉|取消")
_QUERY_INTENT_RE = re.compile(
    r"查询|查一下|查查|查票|只看(?:结果|车次|航班)|查看|看看|看一下|"
    r"有什么(?:安排|日程|事情|事)|啥安排|"
    r"导航|带我去|路线|怎么走|介绍|讲个|笑话|"
    r"\b(?:query|search|find|check|show|navigate|open)\b",
    re.I,
)


def _clause_prefix(text: str, start: int) -> str:
    return _CLAUSE_BOUNDARY_RE.split(text[:start])[-1].strip()


def _action_prefix_is_negated(prefix: str) -> bool:
    """处理“不要创建、修改或删除”的并列否定，但不跨逗号/但是吞掉新动作。"""
    if re.search(r"(?:分别|特别|级别|类别|识别|区别)$", prefix):
        return False
    for match in list(_NEGATION_WORD_RE.finditer(prefix))[::-1]:
        tail = prefix[match.end():]
        if _COORDINATED_ACTION_TAIL_RE.fullmatch(tail):
            return True
    return False


def _has_positive_intent(text: str, pattern: re.Pattern) -> bool:
    value = text or ""
    for match in pattern.finditer(value):
        if not _action_prefix_is_negated(_clause_prefix(value, match.start())):
            return True
    return False


def _has_affirmative_schedule_mutation(text: str) -> bool:
    value = text or ""
    for match in _SCHEDULE_UPDATE_RE.finditer(value):
        # “推迟/延期/暂缓创建会议”是否定创建；“把原会议推迟到明天”才是改期。
        if re.match(r"\s*(?:创建|新增|添加|建立|安排|加一个|加个)", value[match.end():]):
            continue
        if not _action_prefix_is_negated(_clause_prefix(value, match.start())):
            return True
    for match in _SCHEDULE_DELETE_RE.finditer(value):
        prefix = _clause_prefix(value, match.start())
        # “不要取消日程”是只读约束；“不要创建，取消明天的会议”后一小句仍肯定删除。
        if not _action_prefix_is_negated(prefix):
            if match.group(0) == "取消" and re.search(r"不要|别|不用|请勿|禁止", prefix):
                continue
            return True
    return False


def _has_positive_computer_action(text: str) -> bool:
    try:
        from agent.computer_control import parse_command
        # parse_command 自身按小句处理“别打开A，打开B”；拒绝结果也代表
        # 后续有独立电脑控制意图，不能被前面的“不要创建”吞成取消回复。
        return parse_command(text) is not None
    except Exception:
        return False


def _has_independent_non_create_intent(text: str) -> bool:
    """只读查询、后续修改/删除或电脑动作都不是单纯的“取消创建”。"""
    value = text or ""
    if _has_affirmative_schedule_mutation(value):
        return True
    if _has_positive_computer_action(value):
        return True
    return _has_positive_intent(value, _QUERY_INTENT_RE)


def _normalize_confirmation_prompt(text: str) -> str:
    """只归一化问候语和少量等价句式，不放宽目标/否定/选择内容。"""
    value = re.sub(r"\s+", "", text or "")
    value = re.sub(r"^(?:好的|好|嗯)[，,。!！]?", "", value)
    value = re.sub(r"^(?:是否确定要|你确定要|确定要|请确认要)", "请确认是否", value)
    value = value.replace("是否要", "是否")
    value = re.sub(r"吗[？?]$", "？", value)
    return value


def _confirmation_question_matches(assistant_text: str, tool_name: str,
                                   expected_prompt: str = "") -> bool:
    """只接受本次待确认操作的固定问句；新增还必须与标题和时间完全一致。"""
    if tool_name not in _DESTRUCTIVE_TOOLS:
        return False
    text = assistant_text or ""
    expected_text = expected_prompt or _event_confirmation_prompt(tool_name)
    expected = _normalize_confirmation_prompt(expected_text)
    actual = _normalize_confirmation_prompt(text)
    if tool_name == "create_event":
        # 完整提示由后端从绑定参数生成；精确相等已排除选择问句、否定和伪造历史。
        return bool(expected and actual == expected)
    if not _confirmation_requested(text):
        return False
    return actual == expected


def _confirmation_reply_matches(user_text: str, tool_name: str) -> bool:
    """肯定词中的操作必须与待授权操作一致；泛化“确认”可沿用上一问。"""
    text = (user_text or "").strip()
    mentions_delete = bool(re.search(r"删除|删掉|删去|移除|去掉|删吧", text))
    mentions_update = bool(re.search(r"修改|改期|改到|更新|变更|修改吧|改吧", text))
    mentions_create = bool(re.search(r"新增|创建|添加|建立", text))
    mentions_force = bool(re.search(r"强制|仍要", text))
    if tool_name == "delete_event":
        return mentions_delete or not (mentions_update or mentions_create)
    if tool_name == "update_event":
        return (mentions_update or mentions_force) or not (mentions_delete or mentions_create)
    if tool_name == "create_event":
        return (mentions_create or mentions_force) or not (mentions_delete or mentions_update)
    return False


def _offline_confirmation_question_matches(assistant_text: str) -> bool:
    """严格识别离线新增的唯一提示结构；标题/时间之外不允许第二问句或选择项。"""
    text = (assistant_text or "").strip()
    if not text or re.search(r"(还是|或者|或是|哪一|哪个|哪些|不要|不创建|不新增|"
                             r"是否只|/|／|已取消|没有待确认)", text):
        return False
    return bool(re.fullmatch(
        r"请确认[：:]\s*要新增「[^」\r\n]{1,120}」，"
        r"时间为[^，。！？\r\n]{0,80}[。]?\s*"
        r"回复「确认」创建，回复「取消」放弃[。]?",
        text,
    ))


def _confirmation_requested(assistant_text: str) -> bool:
    """上一轮助手是否真的在请求确认修改/删除，而非取消告知或其它追问。"""
    text = (assistant_text or "").strip()
    if not text or re.search(r"(已取消|取消成功|已经取消|没有待确认|未找到|无法)", text):
        return False
    if not re.search(r"(删除|删掉|去掉|移除|修改|改到|改期|更新|变更|新增|创建|添加|建立|强制)", text):
        return False
    # 否定极性不是授权；“只改第二条、不删第三条”也不是单一操作确认。
    if re.search(r"(不删除|不修改|不新增|不创建|不要删除|不要修改|不要新增|不要创建|"
                 r"别删|别改|别新增|别创建|取消删除|取消修改|取消新增|取消创建|"
                 r"是否只|只修改|只删除|只新增|只创建|不用删除|不用修改|不用新增|不用创建)", text):
        return False
    # “请确认要修改哪一条/第二条还是第三条？”是在要求选择目标，
    # 不是对某一具体操作的是非确认；“或/还是”连接的选择同样不能授权。
    if re.search(r"(哪一(?:条|个|项|天)|哪个|哪些|哪天|什么时间|什么时候|"
                 r"多少|请选择|选择哪|任选|二选一|/|／|"
                 r"第[一二三四五六七八九十\d]+(?:条|个|项|天|场)?\s*"
                 r"(?:还是|或者|或是|和|与)\s*"
                 r"第[一二三四五六七八九十\d]+|还是|或者|或是|"
                 r"(?:和|与).{0,12}(?:中的)?(?:一项|一个|一条))", text):
        return False
    # 明确的“请确认/是否确定/确认要…吗”。
    if re.search(
        r"(请\s*(确认|确定)|是否\s*(确认|确定)|"
        r"(确认|确定)(是否|要|会|准备|打算)?[^。！？!?]{0,24}(吗|？|\?))",
        text,
    ):
        return True
    # “要/需要/是否 + 修改/删除 + …吗？”也是明确的是非确认问句；
    # 不匹配“你想改到哪天？”这类特殊疑问。
    return bool(re.search(
        r"(要|需要|是否|要不要)[^。！？!?]{0,16}"
        r"(删除|删掉|去掉|移除|修改|改到|改期|更新|变更|新增|创建|添加|建立|强制)"
        r"[^。！？!?]{0,30}吗\s*[？?]?\s*$",
        text,
    ))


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


_DAY_OFFSET = {
    "今天": 0, "今日": 0, "今晚": 0, "今夜": 0, "今早": 0,
    "明天": 1, "明日": 1, "明晚": 1, "明早": 1,
    "后天": 2, "大后天": 3, "昨天": -1,
}


def _day_to_date(day_word: str) -> str:
    """「今天/明天/后天/大后天/昨天」→ YYYY-MM-DD；无法转换返回空串。"""
    from datetime import date, timedelta
    off = _DAY_OFFSET.get((day_word or "").strip())
    if off is None:
        return ""
    return (date.today() + timedelta(days=off)).isoformat()


def _explicit_navigation_origin(text: str) -> str:
    """提取用户明确说出的导航起点；未说时返回空字符串，保留当前定位。"""
    value = (text or "").strip()
    if not value:
        return ""
    # 先匹配“从 X 出发/来/去”，避免把“我从武汉去北京”里的城市误留给目的地。
    patterns = (
        r"从\s*([^，。；,!?？]{2,60}?)\s*(?:出发|动身|过来|前往|去|到)",
        r"我(?:现在|目前|这会儿|此刻)(?:人)?(?:在|位于)?\s*"
        r"([^，。；,!?？]{2,60}?)\s*(?:，|,|;|；|。|然后|接着|我打算|我准备|我想|我要|请问|怎么|如何|$)",
        r"我(?:人)?(?:在|位于)\s*"
        r"([^，。；,!?？]{2,60}?)\s*(?:，|,|;|；|。|然后|接着|我打算|我准备|我想|我要|请问|怎么|如何|$)",
    )
    for pattern in patterns:
        match = re.search(pattern, value)
        if match:
            origin = match.group(1).strip(" 的了")
            # “我现在要去/打算去”说的是目的地，不是起点。
            if re.match(r"^(?:要去|想去|打算|准备|准备去|要|想)", origin):
                continue
            # “我在附近/这里”不是可地理编码的具体起点，继续使用已锚定位置。
            if origin and origin not in ("这里", "这儿", "附近", "当前位置", "我的位置"):
                return origin
    return ""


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
    if _has_affirmative_schedule_mutation(user_text) or _has_positive_computer_action(user_text):
        return None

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
            weather_date = ""
            for word in ("大后天", "后天", "明天", "今天"):
                if word in user_text:
                    weather_date = word
                    break
            if not weather_date:
                import re as _date_re
                m = _date_re.search(r"\d{4}[-年/]\d{1,2}[-月/]\d{1,2}日?", user_text)
                if m:
                    weather_date = (m.group(0).replace("年", "-").replace("月", "-")
                                    .replace("日", "").replace("/", "-"))
            weather_args = {"city": city}
            if weather_date:
                weather_args["date"] = weather_date
            data = _tool_data(execute_tool("query_weather", weather_args, session_id))
            if not isinstance(data, dict):
                return None
            cond = data.get("condition") or "未知"
            date_label = data.get("target_date") or ""
            parts = [f"{city}{date_label + ' ' if data.get('is_forecast') else '今天'}天气：{cond}"]
            if data.get("temperature") is not None:
                parts.append(f"【{data['temperature']}度】")
            if data.get("feels_like") is not None:
                parts.append(f"体感【{data['feels_like']}度】")
            if data.get("is_forecast"):
                if data.get("high") is not None:
                    parts.append(f"最高【{data['high']}度】")
                if data.get("low") is not None:
                    parts.append(f"最低【{data['low']}度】")
            if data.get("precip_prob") is not None:
                parts.append(f"降水概率【{data['precip_prob']}%】")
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
            try:
                dialogue_state.record_results(session_id, "query_events", rows)
            except Exception:
                logger.debug("fast_path 记录日程结果失败", exc_info=True)
            if not rows:
                reply = f"{day_word}没有日程安排。"
            else:
                reply = f"{day_word}有{len(rows)}项日程："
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
        r"(凌晨|早上|早晨|今早|明早|上午|中午|下午|傍晚|晚上|今晚|今夜|明晚)?\s*"
        r"([0-9一二两三四五六七八九十]{1,3})\s*[点:：时]\s*(半|[0-9一二两三四五六七八九十]{1,3}\s*分?)?",
        s,
    )
    if not m:
        return ""
    period, hour_s, minute_s = m.group(1), m.group(2), m.group(3)
    hour = _cn_to_int(hour_s)
    if hour is None or not (0 <= hour <= 23):
        return ""
    if period in ("下午", "傍晚", "晚上", "今晚", "今夜", "明晚") and hour < 12:
        hour += 12
    elif period == "中午" and hour < 11:
        hour += 12
    elif period in ("凌晨", "早上", "早晨", "今早", "明早", "上午") and hour == 12:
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

    # 含新目标/新时间的修改或删除不是“取消创建”，也不能被查询快速通道冒充。
    # 离线没有可靠的目标选择与冲突校验，明确不支持；不得转成新增或缺槽追问。
    pure_cancel = bool(re.fullmatch(
        r"(?:取消|算了|不要了|不用了|放弃|先不|等等|等一下)(?:吧|啊|了|呀)?[。！!？?]?",
        user_text.strip(),
    ))
    if (not _affirmative_only(user_text) and not pure_cancel
            and _has_affirmative_schedule_mutation(user_text)):
        _reset_offline_pending(session_id)
        return _offline_finish(
            session_id,
            "当前云端服务不可用，暂时无法可靠地修改或删除日程；"
            "请恢复云端服务后再试。我没有新增或改动任何日程。",
            steps,
        )

    pending = _offline_pending.get(session_id)
    if pending is not None and (
        pending.get("cancelled")
        or time.time() - float(pending.get("created_at") or 0) > 300
    ):
        _reset_offline_pending(session_id)
        pending = None

    # 已有创建 pending 时，“不要创建/不行/等等/确认删除”等短应答是对
    # 当前确认的取消/否定，不能被 NLU 当成一条新的 CreateReminder 覆盖令牌。
    if pending is not None and user_text.strip() and len(user_text.strip()) <= 16:
        compact = user_text.strip()
        new_content = re.search(
            r"明天|后天|今天|下周|星期|礼拜|\d{1,2}\s*[点时月日号]|"
            r"查询|查一下|看看|列表|第[一二两三四五六七八九十\d]+[个条项]",
            compact,
        )
        valid_confirm = (
            _affirmative_only(compact)
            and _confirmation_reply_matches(compact, "create_event")
        )
        if not new_content and not valid_confirm:
            _reset_offline_pending(session_id)
            return _offline_finish(session_id, "好的，已取消这次创建。", steps)

    # 取消待确认的新增
    if hit is not None and hit.intent == "CancelIntent":
        if pending is not None:
            _reset_offline_pending(session_id)
            return _offline_finish(session_id, "好的，已取消这次创建。", steps)
        return _offline_finish(session_id, "好的，已取消；当前没有待确认的操作。", steps)

    # 确认待确认的新增：必须是紧邻确认提问的短句肯定，不能把“确认一下
    # 明天安排”或其它后续句子当成授权；取消/新任务/退出已在入口清除 pending。
    offline_prior = ""
    try:
        offline_history = _get_history(session_id)
        for message in reversed(offline_history):
            if message.get("role") == "assistant":
                offline_prior = message.get("content") or ""
                break
    except Exception:
        offline_prior = ""
    offline_prompt_ok = _offline_confirmation_question_matches(offline_prior)
    if pending is not None and not offline_prompt_ok:
        _reset_offline_pending(session_id)
        return _offline_finish(
            session_id, "没有找到明确的新增确认请求，本次创建已取消。", steps,
        )
    if (pending is not None and _affirmative_only(user_text)
            and _confirmation_reply_matches(user_text, "create_event")
            and offline_prompt_ok):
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
        # 新增同样是写操作；confirm_gate 仅为旧调用兼容保留，不能关闭硬闸门。
        _offline_pending[session_id] = {**slots, "created_at": time.time()}
        date_word = slots.get("date") or ""
        return _offline_finish(
            session_id,
            f"请确认：要新增「{slots.get('title')}」，时间为{date_word}{slots.get('time')}。"
            "回复「确认」创建，回复「取消」放弃。",
            steps,
        )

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


def _explicit_train_query(text: str, cities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """提取无歧义的“日期 + 从A到B + 火车票”查询，供确定性直连。

    只处理今天/明天/后天/大后天，且必须在“到/至/去”两侧同时匹配到真实城市。
    无法确定时返回 None，继续交给 LLM 多轮上下文，不做猜测。
    """
    raw = str(text or "").strip()
    if not raw or not re.search(r"(火车票|高铁|动车|车次|查票|订票|买票)", raw):
        return None
    if re.search(r"(已(经)?(买|订|购)|买好了|订好了|出票成功|退票|改签)", raw):
        return None

    found_dates = []
    for word in ("大后天", "后天", "明天", "今天"):
        if word in raw:
            value = _day_to_date(word)
            if value and value not in found_dates:
                found_dates.append(value)
    if len(found_dates) != 1:
        return None
    travel_date = found_dates[0]

    if cities is None:
        try:
            from crud import get_cities
            cities = [str(c.get("name") or "") for c in get_cities("train")]
        except Exception:
            return None
    names = sorted({c for c in (cities or []) if c and len(c) >= 2}, key=len, reverse=True)
    if not names:
        return None

    best = None
    for sep_match in re.finditer(r"到|至|去", raw):
        sep = sep_match.start()
        frm = None
        to = None
        for name in names:
            pos = raw.rfind(name, 0, sep)
            if pos >= 0 and (frm is None or pos > frm[0] or (pos == frm[0] and len(name) > len(frm[1]))):
                frm = (pos, name)
            pos2 = raw.find(name, sep + 1)
            if pos2 >= 0 and (to is None or pos2 < to[0] or (pos2 == to[0] and len(name) > len(to[1]))):
                to = (pos2, name)
        if frm and to and frm[1] != to[1]:
            distance = to[0] - (frm[0] + len(frm[1]))
            candidate = (distance, frm[1], to[1])
            if best is None or candidate < best:
                best = candidate
    if not best:
        return None

    departure_time = ""
    if re.search(r"(早上|早晨|上午)", raw):
        departure_time = "上午"
    elif "中午" in raw:
        departure_time = "中午"
    elif "下午" in raw:
        departure_time = "下午"
    elif re.search(r"(晚上|傍晚|夜里)", raw):
        departure_time = "晚上"
    return {
        "from_station": best[1],
        "to_station": best[2],
        "start_date": travel_date,
        "end_date": travel_date,
        **({"departure_time": departure_time} if departure_time else {}),
    }


def _is_explicit_flight_request(text: str) -> bool:
    raw = str(text or "")
    return bool(re.search(r"(机票|航班|飞机票|坐飞机|飞机场|飞过去)", raw)) and not bool(
        re.search(r"(火车|高铁|动车|火车票)", raw)
    )


def _wrong_domain_trip_reply(user_text: str, reply: str, steps: List[Dict[str, Any]]) -> str:
    """机票轮次不得复述上一轮火车确认/车次；反之亦然。"""
    flight = _is_explicit_flight_request(user_text)
    train = bool(re.search(r"(火车票|高铁|动车|车次)", user_text))
    if flight and not train:
        used_flight = any(s.get("tool") == "query_flights" and s.get("ok") for s in steps)
        used_train = any(s.get("tool") == "query_trains" for s in steps)
        if used_flight and not used_train:
            return reply
        if re.search(r"(火车票|高铁|动车|车次|12306|昆明南|武昌)", reply or ""):
            return ("你这次问的是机票，不是火车票。请告诉我出发机场/城市、到达机场/城市和日期，"
                    "例如“明天上午武汉天河到成都天府的机票”；我不会用上一轮的车次代替航班。")
    return reply


def _explicit_flight_query(text: str) -> Optional[Dict[str, Any]]:
    """明确的机票请求 → 真实机场名 + 日期，供确定性 query_flights。

    必须有“机票/航班/飞机”领域词，避免把“武汉到昆明的火车票”误改航运。
    城市名保留所有机场；用户说了天河/天府等具体机场时保留完整名称，
    由 routes.flights 精确解析为单一 IATA 代码。
    """
    raw = str(text or "").strip()
    if not raw or not re.search(r"(机票|航班|飞机场|坐飞机|飞机票|飞过去)", raw):
        return None
    if re.search(r"(火车|高铁|动车|火车票)", raw):
        # 同句混说时不能擅自选择航运；交给模型澄清。
        return None
    if re.search(r"(已(经)?(买|订|购)|买好了|订好了|出票成功|退票|改签)", raw):
        return None

    found_dates = []
    for word in ("大后天", "后天", "明天", "今天"):
        if word in raw:
            value = _day_to_date(word)
            if value and value not in found_dates:
                found_dates.append(value)
    explicit_date = re.search(r"(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})日?", raw)
    if explicit_date:
        try:
            from datetime import date
            found_dates = [date(*map(int, explicit_date.groups())).isoformat()]
        except ValueError:
            return None
    if len(found_dates) != 1:
        return None

    try:
        from crud import get_stations, get_cities
        airports = get_stations(station_type="airport")
        cities = [str(c.get("name") or "") for c in get_cities("airport")]
    except Exception:
        return None
    # 同时匹配机场全名和城市名；最长/最靠近连接词者优先。
    names = set(cities)
    for row in airports:
        for key in (row.get("station_name"), row.get("station_code")):
            value = str(key or "").strip()
            if len(value) >= 2:
                names.add(value)
            short = re.sub(r"(国际机场|机场)$", "", value)
            if len(short) >= 2:
                names.add(short)
    ordered = sorted(names, key=len, reverse=True)

    best = None
    for sep_match in re.finditer(r"(?:到|至|去|飞)", raw):
        sep = sep_match.start()
        frm = to = None
        for name in ordered:
            # 去除识别噪声和后缀标点；机场名通常以城市开头。
            pos = raw.rfind(name, 0, sep)
            if pos >= 0 and (frm is None or pos > frm[0] or (pos == frm[0] and len(name) > len(frm[1]))):
                frm = (pos, name)
            pos2 = raw.find(name, sep + 1)
            if pos2 >= 0 and (to is None or pos2 < to[0] or (pos2 == to[0] and len(name) > len(to[1]))):
                to = (pos2, name)
        if not frm or not to or frm[1] == to[1]:
            continue
        # 保留用户说出的具体机场全称，如“武汉天河机场/成都天府国际机场”。
        # 即使候选库只匹配到“武汉天河”，也要从原话补回“机场”后缀。
        for side, found in (("from", frm), ("to", to)):
            pos, name = found
            end = sep if side == "from" else len(raw)
            tail = raw[pos:end]
            m = re.match(r"([\u4e00-\u9fffA-Za-z]{2,16}?(?:国际机场|机场))", tail)
            if m and m.group(1).startswith(name):
                # name 已由机场库匹配确认；“机场”是用户原句中的明确后缀。
                candidate = m.group(1)
                if side == "from":
                    frm = (pos, candidate)
                else:
                    to = (pos, candidate)
        distance = to[0] - (frm[0] + len(frm[1]))
        candidate = (max(0, distance), frm[1], to[1])
        if best is None or candidate < best:
            best = candidate
    if not best:
        return None
    return {"from_city": best[1], "to_city": best[2], "date": found_dates[0]}


def _contextual_train_query(text: str, history: List[Dict[str, Any]],
                            cities: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """仅在最近真实查票上下文明确时补出发地，处理 ASR 漏字/省略。

    例如刚查过“武汉到昆明”，本轮“明天早上看到贵阳”可继承武汉并改目的地贵阳。
    没有可验证的上一轮 query_trains 参数时返回 None，交由模型/追问处理。
    """
    raw = str(text or "").strip()
    if not raw or not re.search(r"(火车票|高铁|动车|车次|查票|订票|买票)", raw):
        return None
    if re.search(r"(已(经)?(买|订|购)|买好了|订好了|出票成功|退票|改签)", raw):
        return None
    explicit = _explicit_train_query(raw)
    if explicit:
        return explicit
    # 只处理有日期、有交通意图的短句，避免把“贵阳天气”等串成查票。
    if not re.search(r"今天|明天|后天|大后天", raw):
        return None

    previous_args = None
    for message in reversed(history[-12:]):
        if message.get("role") != "assistant":
            continue
        for tc in message.get("tool_calls") or []:
            function = tc.get("function") or {}
            if function.get("name") != "query_trains":
                continue
            try:
                args = json.loads(function.get("arguments") or "{}")
            except (TypeError, ValueError):
                continue
            if args.get("from_station") and args.get("to_station"):
                previous_args = args
                break
        if previous_args:
            break
    if not previous_args:
        return None

    if cities is None:
        try:
            from crud import get_cities
            cities = [str(c.get("name") or "") for c in get_cities("train")]
        except Exception:
            return None
    # 目的地必须出现在“到/至/去/看到”之后，且不能把上一轮城市当本轮目的地。
    destination = None
    for match in re.finditer(r"(?:看到|到|至|去)\s*([\u4e00-\u9fff]{2,8})", raw):
        tail = match.group(1)
        for city in sorted(cities, key=len, reverse=True):
            if city and tail.startswith(city):
                if city != previous_args.get("from_station"):
                    destination = city
                    break
        if destination:
            break
    if not destination:
        return None
    origin = str(previous_args.get("from_station") or "").strip()
    if not origin or origin == destination:
        return None
    # 用上一轮出发站/城市；具体车站保留，避免把“武汉东”悄悄改成默认站。
    synthetic = f"明天从{origin}到{destination}的火车票"
    args = _explicit_train_query(synthetic, cities=cities)
    if not args:
        return None
    args["from_station"] = origin
    args["to_station"] = destination
    if re.search(r"(早上|早晨|上午)", raw):
        args["departure_time"] = "上午"
    elif "下午" in raw:
        args["departure_time"] = "下午"
    elif re.search(r"(晚上|傍晚)", raw):
        args["departure_time"] = "晚上"
    logger.info(f"依据上一轮真实查询补全出发地: {origin} -> {destination}")
    return args


def _extract_period_from_text(text: str) -> str:
    """从用户输入里提取出发时段。LLM 漏传 departure_time/period 时用它强制补上。
    映射规则：早上/早晨/明早→上午；中午→中午；下午/傍晚→下午；晚上/夜间/今晚→晚上。
    """
    if not text:
        return ""
    t = text.lower()
    if re.search(r"(早上|早晨|明早|清晨|一早)", text):
        return "上午"
    if re.search(r"(中午|正午)", text):
        return "中午"
    if re.search(r"(下午|傍晚|黄昏)", text):
        return "下午"
    if re.search(r"(晚上|夜间|今晚|夜里|夜晚|深夜)", text):
        return "晚上"
    if re.search(r"(上午|早晨)", text):
        return "上午"
    if re.search(r"(凌晨|半夜)", text):
        return "凌晨"
    return ""


def _restore_explicit_train_stations(user_text: str, args: Any) -> Any:
    """把 LLM 简化成城市的站名参数还原为用户原话中的具体车站。

    背景：用户说「南京站到武汉东」，LLM 可能只传 from_station='南京'、
    to_station='武汉'，于是城市级解析会套用默认枢纽（南京→南京南 NKH），
    导致 12306 链接和播报都换成另一个站。这里在执行工具前做确定性纠正：

    - 用户原话出现具体站名（南京站/南京南/武汉东/上海虹桥…）→ 以原话为准，
      即使 LLM 传了同城另一个站（如南京南）也要覆盖；
    - 用户只说城市（南京到武汉）→ 不动，保留 LLM/城市默认枢纽行为。
    """
    if not isinstance(args, dict):
        return args
    text = str(user_text or "")
    if not text:
        return args
    restored = dict(args)
    changed = False
    try:
        from crud import get_stations_by_city_name
        from agenda.travel import _resolve_station_data
    except Exception:
        return args

    for key in ("from_station", "to_station"):
        raw = str(restored.get(key) or "").strip()
        if not raw:
            continue
        try:
            cur = _resolve_station_data(raw)
        except Exception:
            continue
        # 城市名取当前值所属城市（无论 LLM 给的是城市还是同城某个站），
        # 这样才能在用户说「南京站」而 LLM 传「南京南」时也纠正回来。
        city_name = str((cur.get("selected") or {}).get("city") or raw).strip()
        if not city_name:
            continue
        try:
            rows = get_stations_by_city_name(city_name, station_type="train") or []
        except Exception:
            rows = []
        best_spoken = ""
        best_len = 0
        for row in rows:
            sname = str(row.get("station_name") or "").strip()
            if not sname:
                continue
            if sname == city_name:
                # 与城市同名的主站，只有用户明确说「X站」才算指定了具体站
                variants = [f"{sname}站"]
            else:
                # 其它具体车站（南京南/武汉东/上海虹桥…），站名本身或加「站」均可
                variants = [sname, f"{sname}站"]
            for spoken in variants:
                if spoken in text and len(spoken) > best_len:
                    best_len = len(spoken)
                    # 「南京站」这种口语写法直接回传，解析器能识别为南京/NJH；
                    # 其余回传标准站名（如 武汉东）。
                    best_spoken = spoken if spoken.endswith("站") and sname == city_name else sname
        if best_spoken and best_spoken != raw:
            restored[key] = best_spoken
            changed = True
    if changed:
        logger.info(f"站名原话保留: {args} -> {restored}")
    return restored


# ── 方言归一（确定性，不依赖模型）──
# 老人（尤其视障老年用户）习惯说家乡话，ASR 会把方言原样转成文字。
# 若只靠提示词让模型自己"猜"，日期词（明儿/听日/明朝）仍会被误判成"用户没说日期"，
# 于是反复追问。这里在进模型前把方言时间词换成普通话，词表按方言分组，长词优先。
_DIALECT_MAP = (
    # 粤语
    ("听日", "明天"), ("琴日", "昨天"), ("后日", "后天"), ("今日", "今天"),
    ("上昼", "上午"), ("下昼", "下午"), ("晏昼", "中午"), ("朝早", "早上"),
    ("而家", "现在"), ("提我", "提醒我"), ("使唔使", "需不需要"),
    ("带遮", "带伞"), ("落雨", "下雨"), ("有咩", "有什么"), ("系咪", "是不是"),
    # 川渝
    ("明儿个", "明天"), ("昨儿个", "昨天"), ("后儿个", "后天"),
    ("记到起", "记一下"), ("啥子", "什么"), ("咋个", "怎么"), ("要得", "可以"),
    # 山东/北方：赶明儿 必须早于「河南：明儿」，否则被拆成「赶明天」
    ("赶明儿", "明天"),
    # 河南
    ("夜儿个", "昨天"), ("前儿个", "前天"), ("中不中", "可以吗"),
    ("弄啥", "干什么"), ("明儿", "明天"),
    # 东北
    ("咋整", "怎么办"), ("搁哪", "在哪"),
    # ── 第二批：北方通用（北京/天津/河北/山东/晋语/陕甘都能听懂）──
    # 必须排在「河南：明儿」之前，否则「赶明儿」会先被拆成「赶明天」
    ("今门儿", "今天"), ("夜来", "昨天"),
    ("今儿个", "今天"), ("今儿", "今天"),
    ("昨儿个", "昨天"), ("昨儿", "昨天"),
    ("后儿个", "后天"), ("后儿", "后天"),
    ("多晚子", "什么时候"), ("多会儿", "什么时候"),
    ("咋样", "怎么样"), ("咋办", "怎么办"), ("咋回事", "怎么回事"),
    # ── 闽南（厦门/泉州/漳州/台湾）──
    ("今仔日", "今天"), ("明仔载", "明天"), ("明仔日", "明天"), ("昨昏", "昨天"),
    ("下晡", "下午"), ("中昼", "中午"), ("暗时", "晚上"), ("透早", "一大早"),
    # ── 客家（梅州/赣南/闽西）──
    ("今晡日", "今天"), ("昨晡日", "昨天"), ("天光日", "明天"),
    ("暗晡", "晚上"), ("当昼", "中午"), ("朝晨", "早上"),
    # ── 湘语（长沙/湘潭）：必须排在吴语「明朝」之前，否则「明朝子」→「明天子」──
    ("今朝子", "今天"), ("明朝子", "明天"), ("昨朝子", "昨天"),
    # ── 晋语/山西 ──
    ("黑夜个", "晚上"), ("黑夜", "晚上"),
    # 吴语
    ("明朝", "明天"), ("今朝", "今天"), ("下半日", "下午"), ("上半日", "上午"),
    ("夜到", "晚上"), ("哪能", "怎么"),
    # 湖北/武汉（用户本地，做厚：日常口语高频词，全部多字词，避免单字误伤）
    ("搞么事", "干什么"), ("搞么斯", "干什么"), ("搞么子", "干什么"), ("搞么名堂", "干什么"),
    ("做么事", "干什么"), ("做么子", "干什么"), ("搞么", "干什么"),
    ("为么斯", "为什么"), ("为么事", "为什么"), ("为么子", "为什么"), ("么子", "什么", "什"),
    ("哪哈儿", "哪里"), ("哪哈", "哪里"), ("屋滴", "家里"), ("屋的", "家里"), ("屋地", "家里"),
    ("乌滴", "家里"), ("乌地", "家里"), ("屋头", "家里"),
    ("要不得", "不行"), ("不得行", "不行"), ("没得法", "没办法"), ("莫样", "怎么", "怎"),
    ("不克", "不去"),
    ("冇得", "没有"), ("莫得", "没有"), ("冇", "没"),
    ("么事", "什么", "什"), ("么斯", "什么", "什"), ("么样", "怎么", "怎"), ("几多", "多少"),
    ("晓得", "知道"),
    # 注意顺序：长词必须在「一哈」之前，否则「克一哈」会被先切成「克一下」
    ("克不克", "去不去"), ("克一哈", "去一下"), ("克哪", "去哪"),
    ("回克", "回去"), ("克了", "去了"),
    ("一哈儿", "一会儿"), ("一哈", "一下"),
    ("莫慌", "别慌"), ("莫急", "别急"), ("莫要", "别"), ("莫搞", "别搞"),
    ("莫忘", "别忘了"), ("莫迟到", "别迟到"), ("莫走", "别走"), ("莫吵", "别吵"),
    ("七过早", "吃早饭"), ("恰过早", "吃早饭"), ("过早", "吃早饭"),
    ("七饭", "吃饭"), ("恰饭", "吃饭"), ("消夜", "吃夜宵"),
    ("蛮好吃", "很好吃"), ("蛮好看", "很好看"), ("蛮多人", "很多人"),
    ("蛮好", "很好"), ("蛮多", "很多"), ("蛮快", "很快"), ("蛮慢", "很慢"),
    ("蛮久", "很久"), ("蛮累", "很累"), ("蛮冷", "很冷"), ("蛮热", "很热"),
    ("蛮近", "很近"), ("蛮远", "很远"), ("蛮贵", "很贵"), ("蛮大", "很大"),
    ("蛮小", "很小"), ("蛮扎实", "很棒"), ("蛮", "很"),
    ("屋里", "家里"), ("拐子", "哥哥"), ("莫闹眼子", "别忽悠"), ("闹眼子", "忽悠"), ("搭白", "搭话"),
    ("蛮苕", "很傻"), ("好苕", "好傻"),
    # ── 第三批：粤语/吴语/川渝/东北/湘 口语 + ASR 常见同音写法（多为多字词，避免误伤普通话）──
    # 「系唔系」必须排在「唔系」之前，否则会被拆成「系不是」
    ("系唔系", "是不是"),
    ("唔使", "不用"), ("唔该", "请"), ("唔好", "不要"), ("唔识", "不会"),
    ("唔知", "不知道"), ("唔系", "不是"), ("几时", "什么时候"), ("边度", "哪里"),
    ("点解", "为什么"), ("点样", "怎么样"), ("咁样", "这样"), ("乜嘢", "什么"),
    ("佢", "他"), ("睇", "看"), ("咗", "了"),
    ("勿要", "不要"), ("勿是", "不是"), ("勿会", "不会"), ("啥个", "什么"), ("哪恁", "怎么"),
    ("噶哈", "干什么"), ("干哈", "干什么"), ("咋地", "怎么"),
    ("啷个", "怎么"), ("朗个", "怎么"), ("啥时候", "什么时候"), ("何解", "为什么"),
)


def normalize_dialect(text: str) -> str:
    """把方言时间/常用词归一成普通话（纯替换，幂等、无副作用）。

    元组可带第三项「前置守卫字」：命中位置前面是这些字时跳过，避免
    「么样」把普通话「怎么样」改成「怎怎么样」、「么事」把「什么事」改坏。
    """
    if not text:
        return text
    out = text
    for item in _DIALECT_MAP:
        src, dst = item[0], item[1]
        if src not in out:
            continue
        guard = item[2] if len(item) > 2 else ""
        if guard:
            out = re.sub(f"(?<![{guard}]){re.escape(src)}", dst, out)
        else:
            out = out.replace(src, dst)
    return out


async def run_agent(
    user_text: str,
    session_id: str = "default",
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    location: Optional[Dict[str, Any]] = None,
    confirm_gate: bool = True,
    on_delta: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """跑一轮 agent。返回 {reply, steps, usage, session_id}。

    location: 前端定位传来的 {lat, lon, address?}，存会话供地图工具用。
    on_delta: 可选。传入后，LLM 最终回复的 content 增量会实时回调（供 SSE 打字机）；
              为 None 时完全保持原非流式行为（现有 /chat 路由不传）。
    """
    # 方言归一：先把方言时间词换成普通话，避免模型把「明儿/听日」当成没给日期
    _raw_user_text = user_text
    user_text = normalize_dialect(user_text)
    if user_text != _raw_user_text:
        logger.info(f"方言归一: {_raw_user_text!r} -> {user_text!r}")

    # 存用户定位（附近搜索 / 导航起点要用）
    if location and location.get("lat") is not None and location.get("lon") is not None:
        try:
            from agent.session_store import set_session_location
            set_session_location(session_id, location["lat"], location["lon"],
                                 location.get("address", ""))
        except Exception as e:
            logger.warning(f"存定位失败: {e}")

    # ── 自动记忆提取兜底：不管 LLM 调不调 remember，用户说的稳定信息自动存库 ──
    try:
        from agent.memory import auto_extract as _auto_extract
        _auto_extract(user_text)
    except Exception as e:
        logger.debug(f"auto_extract 失败（忽略）: {e}")

    history = _get_history(session_id)
    turn_id = uuid.uuid4().hex
    # 新用户消息与本轮 tool_calls 尚未入历史：末尾 assistant 是上一轮回复。
    prior_asst = ""
    if history and isinstance(history[-1], dict) and history[-1].get("role") == "assistant":
        prior_asst = history[-1].get("content") or ""
    # 本地学生只学过「单轮首轮 user -> tool」，因此仅在全新会话第一轮尝试
    first_turn = not any(m.get("role") == "user" for m in history)

    # 旧的日程写操作令牌只对“紧邻确认问句的本轮肯定”有效。用户一旦说了
    # 新指令/否定/无关内容，先作废；有效的“确认”保留到工具参数校验时消费。
    event_pending = _event_confirm_pending.get(session_id)
    if event_pending is not None:
        if not (
            _affirmative_only(user_text)
            and prior_asst
            and _confirmation_question_matches(
                prior_asst, event_pending.get("tool"),
                event_pending.get("confirmation_prompt"),
            )
            and _confirmation_reply_matches(user_text, event_pending.get("tool"))
            and time.time() - float(event_pending.get("created_at") or 0) <= _EVENT_CONFIRM_TTL
        ):
            _invalidate_event_confirmation(session_id)

    # 明确否定“创建/新增”是独立的取消意图，不依赖当前是否存在 pending。
    # 日期、时间或“明天再处理”等内容不能把它重新分类成新增指令。
    creation_negated = False
    for create_match in re.finditer(
        r"创建|新增|加个会议|加一个会议|加个提醒|加个日程|"
        r"\b(?:create|creating|creation|add)\b"
        r"(?:[^.!?。！？]{0,30}?\b(?:meeting|event|reminder)\b)?",
        user_text,
    ):
        prefix = re.split(r"[，,。；;！!？?]|然后|接着", user_text[:create_match.start()])[-1]
        # “不要忘记/别忘了创建”是提醒要创建，不是取消创建。
        if re.search(
            r"(?:不要|别|不能|不可以|不准|请勿)\s*(?:忘记|忘了|忘掉)$|"
            r"\b(?:don't|do not|never)\s+forget(?:\s+to)?\s*$",
            prefix, re.I,
        ):
            continue
        if re.search(
            r"不|别|勿|未|没|无|禁止|严禁|拒绝|反对|阻止|停止|取消|放弃|"
            r"暂缓|暂停|推迟|延后|延期|稍后|等一下|等等|以后再说|明天再说|"
            r"\b(?:not|no|never|don't|do not|cannot|can't|won't|wouldn't|"
            r"shouldn't|mustn't|prevent|stop|cancel|postpone|delay|"
            r"forbid|disallow|prohibit|refuse|reject|avoid|deny|"
            r"hold off|wait)\b"
            r"[^，,。；;！!？?]{0,100}$",
            prefix,
            re.I,
        ):
            creation_negated = True
            break
    if creation_negated and not _has_independent_non_create_intent(user_text):
        _reset_offline_pending(session_id)
        _invalidate_event_confirmation(session_id)
        _append_history(session_id, {"role": "user", "content": user_text})
        return _offline_finish(session_id, "好的，已取消，不会创建新的日程。", [])

    # 离线创建令牌不能跨 provider 留在云端路径。合法确认/取消仍交给确定性
    # 离线路径；伪造问句、错误动作或无关新指令先作废，必要时直接结束本轮。
    offline_pending_before = _offline_pending.get(session_id)
    if offline_pending_before is not None:
        offline_affirmative = (
            _affirmative_only(user_text)
            and _confirmation_reply_matches(user_text, "create_event")
        )
        offline_prompt_ok = bool(
            prior_asst and _offline_confirmation_question_matches(prior_asst)
        )
        offline_cancel = bool(re.search(
            r"^(?:取消|算了|不用了|放弃|不要|不行|不确认|不创建|不新增|"
            r"等等|等一下|先别|先不|暂停|别创建|别新增)"
            r"(?:创建|新增|确认|了|吧|啊|呀|一下|一会儿)?[。！!？?]?$",
            user_text.strip(),
        ))
        if offline_cancel or (offline_affirmative and offline_prompt_ok):
            _append_history(session_id, {"role": "user", "content": user_text})
            return await asyncio.to_thread(
                _try_offline_path, user_text, session_id, confirm_gate=confirm_gate,
            )
        # “确认删除/确认修改/好的”等都属于对当前待确认事项的应答。
        # 只要不是与 create 完全匹配且历史有效的肯定，就必须在 provider 前终止；
        # 不能把动作不匹配的确认当成一条无关新指令交给云端模型。
        # 待确认期间的短回答默认是对确认请求的应答。只有明显包含新的
        # 日程内容（日期/时间/查询/修改目标）才允许作为新指令继续。
        offline_short_reply = len(user_text.strip()) <= 16 and not re.search(
            r"明天|后天|今天|下周|星期|礼拜|\d{1,2}\s*[点时月日号]|"
            r"日程|会议|提醒|待办|查询|查一下|看看|列表|"
            r"第[一二两三四五六七八九十\d]+[个条项]",
            user_text,
        )
        if (_affirmative_only(user_text) or offline_affirmative
                or offline_short_reply):
            _reset_offline_pending(session_id)
            _append_history(session_id, {"role": "user", "content": user_text})
            return _offline_finish(
                session_id, "没有找到明确的新增确认请求，本次创建已取消。", [],
            )
        _reset_offline_pending(session_id)

    # 没有任何有效 pending 时，孤立“确认/确定/好的”只是对已结束确认的应答，
    # 不得作为新对话交给模型并重新生成 create/update/delete。
    if (_affirmative_only(user_text)
            and session_id not in _event_confirm_pending
            and session_id not in _offline_pending):
        _append_history(session_id, {"role": "user", "content": user_text})
        reply = "当前没有等待确认的操作；如需新建或修改日程，请直接告诉我具体内容。"
        _append_history(session_id, {"role": "assistant", "content": reply})
        return {"reply": reply, "steps": [], "usage": {}, "highlights": [],
                "read_pages": [], "event_changes": [], "session_id": session_id}

    # Task 1（FR-1）：多轮上下文 —— 槽位继承改写 / 缺槽直接追问（纯函数，离线可测，不调 LLM）
    from agent import dialogue_state
    ctx = dialogue_state.apply_context(user_text, session_id)
    # 新任务/取消/退出也清理 pending；缺槽追问提前 return 前同样执行。
    if ctx.reset_pending:
        _reset_offline_pending(session_id)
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
        # 无论安全动作还是拒绝，都是明确的电脑/系统边界；旧出行槽位不得残留。
        dialogue_state.clear(session_id)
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
    blocked_write_tools: set[str] = set()
    conflict_write_tools: set[str] = set()
    mixed_write_rejected = False
    mixed_write_turn_locked = False
    turn_write_keys = set()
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

    # 跨会话长期记忆：把以前聊过的相关片段注入（用户问「上次说的那个」时用得上）。
    # 首次使用在后台补历史消息的本地向量，不阻塞本轮。
    try:
        from agent.session_memory import backfill_async, format_history_block
        backfill_async()
        hist_text = format_history_block(user_text, exclude_session=session_id)
        if hist_text:
            system += "\n\n" + hist_text
    except Exception as e:
        logger.debug(f"加载会话长期记忆失败（忽略）: {e}")

    # 每轮注入本轮真实时间：长会话里历史中的旧 get_current_time 结果会残留，
    # 模型复用旧“今天”会把“明天”算成过去日期（实测 12-13 被算成 12-11）。
    # 在 system 里给一个权威基准，覆盖历史里的过期时间。
    try:
        from datetime import datetime as _dt
        _now = _dt.now()
        _wd = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][_now.weekday()]
        system += (f"\n\n【本轮基准时间】现在是 {_now.strftime('%Y-%m-%d %H:%M')} {_wd}。"
                   "推算“今天/明天/后天/下周/X月X号”等相对时间必须以此为准，"
                   "不要使用会话历史里更早的时间。")
        # 直接把本轮明确说出的相对日期算成事实，避免小模型漏掉 get_current_time
        # 或把“明天”误认为缺失槽位而重复追问。
        spoken_dates = []
        for word in ("大后天", "后天", "明天", "明晚", "明早",
                     "今晚", "今夜", "今早", "今天", "今日", "昨天"):
            if word in user_text:
                resolved = _day_to_date(word)
                if resolved and resolved not in spoken_dates:
                    spoken_dates.append(resolved)
        if spoken_dates:
            system += ("\n【用户本轮已明确提供日期】" + "、".join(spoken_dates)
                       + "。这是已换算好的权威日期；调用 query_trains/query_flights 时"
                         "直接填入 start_date/date，不要再问用户哪一天。"
                         "若同一句出现多个相对日期，须结合语境区分出发/返程，不要混用。")
    except Exception:
        pass

    # 完整且无歧义的相对日期查票请求：跳过模型可能发生的重复追问，直接执行只读查询。
    forced_train_args = _explicit_train_query(user_text)
    if not forced_train_args:
        forced_train_args = _contextual_train_query(user_text, history)
    if forced_train_args:
        logger.info(f"明确查票语句直连 query_trains: {forced_train_args}")
    forced_flight_args = None if forced_train_args else _explicit_flight_query(user_text)
    if re.search(r"(早上|早晨|上午)", user_text) and forced_flight_args:
        forced_flight_args["departure_time"] = "上午"
    if forced_flight_args:
        logger.info(f"明确机票语句直连 query_flights: {forced_flight_args}")
    forced_period = str((forced_flight_args or {}).get("departure_time") or "")

    for round_idx in range(_MAX_TOOL_ROUNDS):
        # ── 调 LLM ──
        try:
            if round_idx == 0 and (forced_train_args or forced_flight_args) and not steps:
                # 合成一次工具调用，走下面的统一执行、历史记录和结果校验，不复制工具逻辑。
                from agent.llm import LLMResponse
                resp = LLMResponse(content="", tool_calls=[{
                    "id": "forced_trip_query",
                    "name": "query_trains" if forced_train_args else "query_flights",
                    "arguments": json.dumps(forced_train_args or forced_flight_args, ensure_ascii=False),
                }])
                forced_train_args = None
                forced_flight_args = None
            elif round_idx == 0 and local_resp is not None:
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
                if on_delta is not None:
                    # 流式：content 增量通过 on_delta 实时推送；累积成完整 resp，
                    # 后续 tool_calls 判断 / 后处理逻辑与非流式完全一致。
                    resp = await chat_stream_accumulate(
                        msgs,
                        system=system,
                        provider=provider,
                        model=model,
                        tools=tools,
                        temperature=0.3,
                        max_tokens=800,
                        on_delta=on_delta,
                    )
                else:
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
            # 写操作确认提示由后端统一生成，防止模型自由改写成选择/否定问句。
            pending_now = _event_confirm_pending.get(session_id)
            if conflict_write_tools and pending_now:
                if len(conflict_write_tools) == 1 and pending_now.get("tool") in conflict_write_tools:
                    reply = pending_now.get("confirmation_prompt") or _event_confirmation_prompt(
                        pending_now["tool"], conflict=True
                    )
                else:
                    _invalidate_event_confirmation(session_id)
                    reply = "多个日程时间存在冲突，均未写入；请逐项确认或更换时间。"
            elif any("年份" in str(s.get("result_preview") or "") for s in steps):
                _invalidate_event_confirmation(session_id)
                reply = ("这个日期的年份没有说清楚，我没有写入。"
                         "请告诉我完整的年月日，例如“2026年12月15日”。")
            elif blocked_write_tools and pending_now:
                if len(blocked_write_tools) == 1 and pending_now.get("tool") in blocked_write_tools:
                    reply = pending_now.get("confirmation_prompt") or _event_confirmation_prompt(
                        pending_now["tool"]
                    )
                else:
                    _invalidate_event_confirmation(session_id)
                    reply = "一次只能确认一项日程写操作，请重新明确要新增、修改或删除哪一项。"
            elif mixed_write_rejected:
                reply = "一次只能确认一项日程写操作，整批均未执行；请分开明确要新增、修改或删除哪一项。"
            elif blocked_write_tools:
                reply = "操作未获明确授权，未执行；请重新给出包含具体目标和内容的指令。"
            else:
                # 模型若把工具原始数据抄进回复 → 先替换成人话，再由后面兜底补链接
                reply = _sanitize_raw_dump((resp.content or "").strip())
            reply = _strip_empty_markdown_links(reply)
            reply = _ensure_links_in_reply(reply, tool_outputs)
            reply = _sanitize_poi_links(reply, steps)
            reply = _sanitize_booking_claim(reply, steps)
            reply = _sanitize_unsourced_train_reply(user_text, reply, steps, tool_outputs)
            reply = _wrong_domain_trip_reply(user_text, reply, steps)
            reply = _sanitize_fabricated_trip(reply, steps, tool_outputs)
            reply = _sanitize_trip_result_counts(reply, steps, tool_outputs)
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
        # 个别供应商把控制 chunk 当 content 返回；它只属于协议层，不能污染历史正文。
        intermediate_content = strip_stream_control_json(resp.content or "")
        _append_history(session_id, {
            "role": "assistant",
            "content": intermediate_content,
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                }
                for tc in resp.tool_calls
            ],
        })

        # 同一轮多个不同写目标/操作无法用一个“是否修改这条日程”授权，
        # 必须在并发执行前整批失败关闭，不能让锁竞争决定 pending 属于谁。
        batch_write_keys = set()
        for tc in resp.tool_calls:
            name = tc.get("name") or ""
            if name not in _DESTRUCTIVE_TOOLS:
                continue
            try:
                raw = tc.get("arguments") or "{}"
                parsed_args = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except (TypeError, ValueError):
                parsed_args = {}
            batch_write_keys.add((name, _event_args_fingerprint(name, parsed_args)))
        previous_write_keys = set(turn_write_keys)
        turn_write_keys.update(batch_write_keys)
        mixed_write_batch = len(batch_write_keys) > 1
        cross_round_write_batch = (
            bool(batch_write_keys) and bool(previous_write_keys)
            and not batch_write_keys.issubset(previous_write_keys)
            and len(turn_write_keys) > 1
        )
        if mixed_write_batch or cross_round_write_batch:
            mixed_write_rejected = True
            mixed_write_turn_locked = True
            _invalidate_event_confirmation(session_id)
            blocked_write_tools.update(name for name, _ in turn_write_keys)
            for tc in resp.tool_calls:
                if (tc.get("name") or "") in _DESTRUCTIVE_TOOLS:
                    name = tc["name"]
                    result = ('{"ok": false, "msg": "同一轮包含多个或不同的日程写操作，'
                              '已全部阻止。请一次只明确操作一个目标。"}')
                    tool_outputs.append(result)
                    steps.append({"tool": name, "label": get_tool_label(name),
                                  "args": {}, "result_preview": result[:300], "ok": False})
                    _append_history(session_id, {
                        "role": "tool", "tool_call_id": tc["id"], "name": name,
                        "content": result,
                    })
            continue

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
            if _is_explicit_flight_request(user_text) and name == "query_trains":
                return name, args, '{"ok": false, "msg": "用户明确询问机票/航班，禁止改用火车票或复用上一轮火车结果；请调用 query_flights，或只询问缺失的航班信息。"}', False
            if _suspicious_unspecified_past_date(user_text, name, args):
                _invalidate_event_confirmation(session_id)
                blocked_write_tools.add(name)
                return name, args, (
                    '{"ok": false, "msg": "目标日期疑似年份解析错误，本次没有写入。'
                    '请根据当前真实日期重新计算；若用户确实要补录历史日期，'
                    '必须在原话中明确说出四位年份或昨天/上周等过去时间。'
                    '不要换一个过去年份继续尝试。"}'
                ), False
            if name == "navigate_to" and not args.get("origin"):
                # 模型常只提取 destination；用户原话里的“我现在在XX/从XX出发”不能丢。
                origin = _explicit_navigation_origin(user_text) or _explicit_navigation_origin(effective_text)
                if origin:
                    args = {**args, "origin": origin}
            if name in ("query_trains", "query_flights"):
                # ── 规则前置：从 user_text 强制提取时段，LLM 漏了就补上 ──
                if not args.get("departure_time") and not args.get("period"):
                    _p = _extract_period_from_text(user_text) or _extract_period_from_text(effective_text or "")
                    if _p:
                        args = {**args, "departure_time": _p}
                        logger.info(f"[规则前置] {name}: LLM 漏了时段 → 从 user_text 补 departure_time={_p}")
            if name == "query_trains":
                # 防止 LLM 把「南京站/武汉东」简化成「南京/武汉」后换成默认枢纽
                args = _restore_explicit_train_stations(user_text, args)
            if mixed_write_turn_locked and name in _DESTRUCTIVE_TOOLS:
                blocked_write_tools.add(name)
                return name, args, (
                    '{"ok": false, "msg": "本轮多目标写操作已整批拒绝，'
                    '同一轮不能改发单个目标重新请求授权；请下一轮重新明确单项指令。"}'
                ), False
            allowed_write_tools = getattr(ctx, "allowed_write_tools", None)
            if (allowed_write_tools is not None and name in _DESTRUCTIVE_TOOLS
                    and name not in allowed_write_tools):
                blocked_write_tools.add(name)
                return name, args, (
                    '{"ok": false, "msg": "工具与用户明确的序号操作不一致，已阻止；'
                    '请按原意图重新选择正确工具，不得改用其他写操作。"}'
                ), False
            # ④ 危险操作确认硬闸门：只放行与待确认令牌完全一致的那一次调用。
            # confirm_gate 参数已废弃：任何调用方（包括 HTTP）都不能关闭它。
            # 整段校验+记录+消费必须在锁内原子完成，避免同轮 gather 重复消费。
            if name in _DESTRUCTIVE_TOOLS:
                async with _event_confirm_lock:
                    allowed = _event_confirm_allows(
                        session_id, name, args, turn_id, user_text, prior_asst
                    )
                    if (not allowed and not _affirmative_only(user_text)
                            and session_id not in _event_confirm_pending):
                        _remember_event_confirmation(session_id, name, args, turn_id)
                if not allowed:
                    blocked_write_tools.add(name)
                    verb = "删除" if name == "delete_event" else ("新增" if name == "create_event" else "修改")
                    result = ('{"ok": false, "msg": "请先向用户确认是否要' + verb +
                              ('这条日程' if name != "create_event" else '这项日程') +
                              '，等用户明确回答「确定」后再执行，不要直接操作。"}')
                    return name, args, result, False
            t0 = time.time()
            # execute_tool 是同步函数（内部可能阻塞 IO），丢线程池避免卡住事件循环
            result = await asyncio.to_thread(execute_tool, name, args, session_id)
            try:
                envelope = json.loads(result)
                ok = isinstance(envelope, dict) and envelope.get("ok") is True
            except (TypeError, ValueError):
                ok = False
            if ok and name in _DESTRUCTIVE_TOOLS:
                try:
                    envelope = json.loads(result)
                    data = envelope.get("data") if isinstance(envelope, dict) else None
                    if isinstance(data, dict) and data.get("conflict"):
                        was_force = bool(args.get("force"))
                        pending_args = {**args, "force": True}
                        async with _event_confirm_lock:
                            if not was_force:
                                _remember_event_confirmation(
                                    session_id, name, pending_args, turn_id, conflict=True
                                )
                            else:
                                _invalidate_event_confirmation(session_id)
                        conflict_write_tools.add(name)
                        ok = False
                        if was_force:
                            result = ('{"ok": false, "msg": "强制写入仍检测到冲突，'
                                      '本次没有写入；请更换时间或取消，不要再次自动重试。"}')
                except (TypeError, ValueError):
                    pass
            logger.debug(
                f"tool {name} args={args} -> {len(result)} chars "
                f"({time.time() - t0:.2f}s) ok={ok}"
            )
            # Phase 4c: 若用户正在录制工作流，自动捕获本轮 LLM 工具调用
            try:
                from workflow.recorder import record_tool_call as _wf_rec
                _wf_rec(name, args, ok)
            except Exception:  # noqa: BLE001 — 录制挂了不影响工具执行
                pass
            return name, args, result, ok

        # gather 按输入顺序返回结果，与 resp.tool_calls 一一对应
        results = await asyncio.gather(*[_run_one(tc) for tc in resp.tool_calls])
        for (name, args, result, ok), tc in zip(results, resp.tool_calls):
            tool_outputs.append(result)
            # Task 1：记录查询类工具结果，供下一轮「第N个」序号指代替换使用
            if ok:
                try:
                    _record_agent_query_result(session_id, name, result)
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
        if (round_idx == 0 and len(results) == 1
                and results[0][0] == "query_trains" and results[0][3]):
            # 确定性查票：真实结果直接答复，省掉一次最长约 60 秒的 LLM 生成，
            # 也避免模型把“正在查询”和历史车次混进最终回复。
            reply = _direct_train_reply(tool_outputs)
            if reply:
                reply = _ensure_links_in_reply(reply, tool_outputs)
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
        if (round_idx == 0 and len(results) == 1
                and results[0][0] == "query_flights" and results[0][3]):
            reply = _direct_flight_reply(tool_outputs, forced_period)
            if reply:
                reply = _ensure_links_in_reply(reply, tool_outputs)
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
    _reset_offline_pending(session_id)


def clear_task_context(session_id: str) -> None:
    """只清任务槽位/查询结果/待确认写操作，保留聊天历史。

    供“结束导航/不听了”等本地退出指令调用，防止下一轮省略追问误用旧条件。
    """
    if not session_id:
        return
    try:
        from agent import dialogue_state
        dialogue_state.clear(session_id)
    except Exception:
        pass
    _reset_offline_pending(session_id)


def list_sessions() -> List[str]:
    return list(_SESSIONS.keys())
