"""记忆自动抽取的清洗规则（2026-12-29）

背景：实测污染样本 `home = 里人克医院`。根因是 home/work/school 的锚点可选，
任何含「家」的句子都会被抽成 home。修复原则：锚点强制 + 值必须像地名/人名。
"""

import pytest

from agent import memory as mem


@pytest.fixture(autouse=True)
def _no_embedding_network(monkeypatch):
    monkeypatch.setattr(mem, "_upsert_vec_async", lambda *a, **k: None)


def _extracted(text: str):
    return {(i["category"], i["key"]): i["value"] for i in mem.auto_extract(text)}


# ── 垃圾值必须不再进记忆 ────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    "家里人克医院",          # 真实污染样本
    "我家里人很多",
    "大家在家吃饭",
    "国家在哪开会",
    "我家孩子今天考试",
    "回老家看看",
])
def test_no_more_garbage_home(text):
    got = _extracted(text)
    assert ("location", "home") not in got, f"「{text}」不该被抽成 home：{got}"


@pytest.mark.parametrize("text", [
    "我今天工作很累",
    "工作的时候别打扰我",
    "上班好累",
])
def test_no_more_garbage_work(text):
    assert ("location", "work") not in _extracted(text)


@pytest.mark.parametrize("text", [
    "我妈妈在医院",
    "我妈妈今天很累",
    "我老婆在医院上班",
])
def test_no_more_garbage_relation(text):
    got = _extracted(text)
    for k in ("mother", "wife"):
        assert ("person", k) not in got, f"「{text}」不该被抽成 {k}：{got}"


@pytest.mark.parametrize("text,why", [
    ("我是学生", "身份词不是名字"),
    ("我是武汉人", "籍贯不是名字"),
    ("我是来修电脑的", "句子不是名字"),
    ("你叫我干嘛", "动词短语不是名字"),
    ("我是盲人", "身份词不是名字"),
])
def test_no_more_garbage_nickname(text, why):
    got = _extracted(text)
    assert ("person", "nickname") not in got, f"{why}：「{text}」→ {got}"


def test_seat_needs_seat_context():
    assert ("preference", "seat") not in _extracted("我喜欢吃辣的")
    assert ("preference", "seat") not in _extracted("我喜欢你")
    got = _extracted("我喜欢坐靠窗的座位")
    assert got.get(("preference", "seat")) == "靠窗的座位" or "靠窗" in got.get(("preference", "seat"), "")


def test_announce_style_only_whitelist():
    assert ("preference", "announce_style") not in _extracted("播报的时候别太快")
    assert _extracted("播报尽量简洁点")[("preference", "announce_style")] == "简洁"


def test_avoid_food_rejects_non_food():
    assert ("preference", "avoid_food") not in _extracted("我不吃饭了")
    assert ("preference", "avoid_food") not in _extracted("我不吃这个东西")
    assert _extracted("我不吃辣")[("preference", "avoid_food")] == "辣"


def test_place_value_rejects_activity_phrase():
    assert ("location", "hangout") not in _extracted("我经常去医院看病")
    assert _extracted("我常去图书馆")[("location", "hangout")] == "图书馆"


# ── 该记的必须还能记 ────────────────────────────────────────────────────────
def test_good_home_still_extracted():
    assert _extracted("我家在武汉")[("location", "home")] == "武汉"
    assert _extracted("我家住在武汉光谷")[("location", "home")] == "武汉光谷"
    assert _extracted("家在武汉")["location", "home"] == "武汉"
    assert _extracted("我家在和平大道")[("location", "home")] == "和平大道"


def test_good_work_and_school():
    assert _extracted("我在武汉光谷上班")[("location", "work")] == "武汉光谷"
    assert _extracted("我工作在武昌")[("location", "work")] == "武昌"
    assert _extracted("我在武汉工程大学上学")[("location", "school")] == "武汉工程大学"


def test_good_person_names():
    assert _extracted("我叫小泽")[("person", "nickname")] == "小泽"
    assert _extracted("以后叫我小泽就好")[("person", "nickname")] == "小泽"
    assert _extracted("我是小泽")[("person", "nickname")] == "小泽"
    assert _extracted("我老婆叫小美")[("person", "wife")] == "小美"
    assert _extracted("我妈妈是王芳")[("person", "mother")] == "王芳"


def test_emergency_contact_relation_still_ok():
    assert _extracted("紧急联系人是我姐姐")[("person", "emergency_contact")] == "我姐姐"
    assert _extracted("紧急联系人叫王芳")[("person", "emergency_contact")] == "王芳"
    assert ("person", "emergency_contact") not in _extracted("紧急联系人改了")


def test_long_place_needs_suffix():
    # 长的值必须以地名后缀结尾
    assert mem._looks_like_place("光谷软件园") is True
    assert mem._looks_like_place("武汉") is True
    assert mem._looks_like_place("里人克医院") is True   # 单看值像地名，靠锚点挡住
    assert mem._looks_like_place("今天在医院看病的时候") is False
    assert mem._looks_like_place("这里") is False
    assert mem._looks_like_place("ABC123") is False


def test_clean_value_api():
    assert mem._clean_value("location", "home", "武汉") == "武汉"
    assert mem._clean_value("location", "home", "这里") is None
    assert mem._clean_value("person", "nickname", "学生") is None
    assert mem._clean_value("person", "nickname", "小泽") == "小泽"
    assert mem._clean_value("route", "train", "G1234") == "G1234"
