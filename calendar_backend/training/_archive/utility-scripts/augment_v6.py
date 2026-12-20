"""augment_v6.py —— 用智谱老师增量生成欠采样类别的训练样本。

只补三类（训练集里几乎空白）：set_location / remember / recall。
复用 gen_distill_data.teacher_trace，输出到 shengxing_toolcall_v6_aug.jsonl，
不碰原始 shengxing_toolcall.jsonl。之后由 _make_v6.py 合并 + 压缩。
"""
from __future__ import annotations
import asyncio, json, os, sys, tempfile, time
from pathlib import Path

_BACKEND = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, _BACKEND)
_DBP = os.path.join(tempfile.gettempdir(), "distill_v6_aug.db")
if os.path.exists(_DBP):
    os.remove(_DBP)
os.environ["DB_PATH"] = _DBP
try:
    from dotenv import load_dotenv; load_dotenv(os.path.join(_BACKEND, ".env"))
except Exception: pass
# 必须在 import db 之前关掉 loguru，否则 db.init_db 的 INFO 行写到 stderr，
# PowerShell 5 会把 native stderr 当错误流、导致管道中断、进程被杀。
try:
    from loguru import logger as _lg; _lg.remove(); _lg.add(lambda _: None, level="CRITICAL")
except Exception: pass
from db import init_db; init_db()

# 复用 gen_distill_data 的老师轨迹逻辑（它 import 时会再 init_db，但同库无副作用）
from gen_distill_data import teacher_trace, seed_demo_memories  # noqa: E402
from agent.tools import get_tools  # noqa: E402
from agent.memory import remember  # noqa: E402

_AUG = Path(__file__).resolve().parent / "data" / "shengxing_toolcall_v6_aug.jsonl"

NEW_UTTERANCES = [
    # set_location —— 各种"我在XX / 定位不准"说法
    ("set_loc", "我在北京大学东门"),
    ("set_loc", "我现在在上海迪士尼门口"),
    ("set_loc", "定位错了，我其实在广州塔下面"),
    ("set_loc", "我在深圳万象城"),
    ("set_loc", "我人在成都双流机场T2"),
    ("set_loc", "我的位置是杭州东站"),
    ("set_loc", "我在南京夫子庙"),
    ("set_loc", "定位不准，我在北京三里屯"),
    ("set_loc", "我现在在武汉光谷步行街"),
    ("set_loc", "我在西安大雁塔北广场"),
    ("set_loc", "我在重庆解放碑"),
    ("set_loc", "我的位置是苏州火车站"),
    ("set_loc", "我在天津之眼附近"),
    ("set_loc", "我人在青岛栈桥"),
    ("set_loc", "定位应该是厦门鼓浪屿码头"),
    ("set_loc", "我在长沙橘子洲头"),
    ("set_loc", "我在郑州二七广场"),
    ("set_loc", "我在合肥天鹅湖畔"),
    ("set_loc", "其实我在北京西站北广场"),
    ("set_loc", "我在上海外滩"),
    # remember —— 各记忆类别（地址/车次/偏好/联系人/健康）
    ("remember", "我家在上海浦东新区世纪大道100号"),
    ("remember", "记住我常坐的航班是 MU5101"),
    ("remember", "我喜欢靠过道的座位，记一下"),
    ("remember", "我爸叫老王，电话13800138000"),
    ("remember", "以后播报详细一点"),
    ("remember", "我公司在广州天河珠江新城"),
    ("remember", "我对海鲜过敏，记住"),
    ("remember", "我常用的高铁车次是 G79"),
    ("remember", "我女儿叫小花，在实验小学"),
    ("remember", "我不爱吃辣，记一下"),
    ("remember", "我的邮箱是test@example.com"),
    ("remember", "记住我每周二晚上有瑜伽课"),
    ("remember", "我家在深圳南山区科技园"),
    ("remember", "我常飞北京到上海的早班机"),
    ("remember", "我喜欢安静的环境，记一下"),
    ("remember", "我妈妈住在杭州西湖区"),
    ("remember", "我对芒果过敏"),
    ("remember", "我平时坐地铁上班"),
    ("remember", "我常去的健身房在朝阳大悦城"),
    ("remember", "我不吃香菜，记一下"),
    # recall —— 查已记住的信息
    ("recall", "我家地址是什么来着"),
    ("recall", "查一下我记住的常用航班"),
    ("recall", "我之前说的座位偏好是什么"),
    ("recall", "我爸的电话是多少"),
    ("recall", "我让你记住的播报风格是什么"),
    ("recall", "我公司在哪"),
    ("recall", "我有什么过敏的东西吗"),
    ("recall", "查一下我记住的常用车次"),
    ("recall", "我女儿在哪上学"),
    ("recall", "我的饮食习惯你记得吗"),
    ("recall", "我记住的邮箱是什么"),
    ("recall", "我周二晚上有什么安排"),
    ("recall", "我妈妈住在哪"),
    ("recall", "查一下我都记住了哪些地址"),
    ("recall", "我平时怎么上班来着"),
    ("recall", "我常去的健身房在哪"),
    ("recall", "我有什么忌口的"),
]


def seed_rich_memories():
    """比默认更全的演示记忆，覆盖 recall 话术要查的内容。"""
    seed_demo_memories()  # 家/常用车次/播报风格
    pairs = [
        ("location", "家", "上海浦东新区世纪大道100号"),
        ("route", "常用航班", "MU5101 北京→上海"),
        ("preference", "座位偏好", "靠过道"),
        ("person", "爸爸", "老王 13800138000"),
        ("location", "公司", "广州天河珠江新城"),
        ("health", "过敏", "海鲜、芒果"),
        ("route", "常用高铁", "G79"),
        ("person", "女儿", "小花 实验小学"),
        ("preference", "饮食", "不吃辣、不吃香菜"),
        ("contact", "邮箱", "test@example.com"),
        ("schedule", "周二晚", "瑜伽课"),
        ("location", "妈妈家", "杭州西湖区"),
        ("preference", "通勤", "坐地铁"),
        ("location", "健身房", "朝阳大悦城"),
    ]
    for cat, key, val in pairs:
        try: remember(cat, key, val)
        except Exception: pass


async def main():
    try:
        from agent.session_store import set_session_location
        set_session_location("v6aug", 39.9042, 116.4074, "北京市")
    except Exception: pass
    seed_rich_memories()
    tools = get_tools()

    # 去重（避免与原始集重复）
    existing = set()
    orig = Path(__file__).resolve().parent / "data" / "shengxing_toolcall.jsonl"
    if orig.exists():
        for line in open(orig, encoding="utf-8"):
            try:
                r = json.loads(line)
                h = next((c["value"] for c in r["conversations"] if c.get("from") == "human"), None)
                if h: existing.add(h)
            except Exception: pass

    todo = [(cat, t) for cat, t in NEW_UTTERANCES if t not in existing]
    # 断点续跑：跳过已写进 _AUG 的话术（进程中途被杀也不丢进度、不重复）
    done_aug = set()
    if _AUG.exists():
        for line in open(_AUG, encoding="utf-8"):
            try:
                r = json.loads(line)
                h = next((c["value"] for c in r["conversations"] if c.get("from") == "human"), None)
                if h: done_aug.add(h)
            except Exception: pass
    todo = [(cat, t) for cat, t in todo if t not in done_aug]
    print(f"待生成 {len(todo)} 条（原始集重复 {len(NEW_UTTERANCES)-len(todo)-len(done_aug)} 条，已生成 {len(done_aug)} 条）")

    t0 = time.time(); ok = 0
    from collections import Counter
    first_tool = Counter()
    for i, (cat, text) in enumerate(todo, 1):
        rec = await teacher_trace(text, "v6aug", "zhipu", tools)
        if rec is not None:
            with open(_AUG, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            ok += 1
            for c in rec["conversations"]:
                if c.get("from") == "function_call":
                    try: first_tool[json.loads(c["value"])["name"]] += 1
                    except Exception: pass
                    break
        print(f"[{i:02d}/{len(todo)}] {'OK ' if rec else 'skip'} [{cat}] {text[:22]!r} ({time.time()-t0:.0f}s)", flush=True)

    print(f"\n完成：生成 {ok}/{len(todo)} 条 → {_AUG}")
    print("首工具分布:", dict(first_tool))


if __name__ == "__main__":
    asyncio.run(main())
