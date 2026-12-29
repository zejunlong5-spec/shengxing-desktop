"""方言归一单测：老人/视障用户说方言时，时间词必须先变成普通话。"""
import pytest

from agent.agent import normalize_dialect


@pytest.mark.parametrize("raw,expected", [
    # 粤语
    ("听日下昼三点提我开会", "明天下午三点提醒我开会"),
    ("琴日落雨，今日冇落", "昨天下雨，今天没落"),
    ("朝早晏昼都要提醒我食药", "早上中午都要提醒我食药"),
    ("听日使唔使带遮", "明天需不需要带伞"),
    # 川渝
    ("我明儿个下午三点要开会，你帮我记到起", "我明天下午三点要开会，你帮我记一下"),
    ("啥子时候安逸点", "什么时候安逸点"),
    # 河南
    ("明儿下午三点中不中", "明天下午三点可以吗"),
    ("夜儿个弄啥去了", "昨天干什么去了"),
    # 东北
    ("明儿个咋整", "明天怎么办"),
    # 吴语
    ("明朝下半日三点钟", "明天下午三点钟"),
    # 湖北
    ("冇得事，我明儿一哈就搞完", "没有事，我明天一下就搞完"),
    ("明儿下午三点搞么事", "明天下午三点干什么"),
    ("我蛮久冇去过屋里了", "我很久没去过家里了"),
    ("克哪过早", "去哪吃早饭"),
    ("莫迟到，我马上克一哈", "别迟到，我马上去一下"),
    ("这个东西几多钱", "这个东西多少钱"),
    ("一哈儿就回来", "一会儿就回来"),
    ("你晓得么斯时候开会不", "你知道什么时候开会不"),
    # 北方通用
    ("今儿个下午三点开会", "今天下午三点开会"),
    ("昨儿没去，后儿去", "昨天没去，后天去"),
    ("赶明儿再说", "明天再说"),
    # 闽南
    ("明仔载下晡三点提我开会", "明天下午三点提醒我开会"),
    ("今仔日暗时八点", "今天晚上八点"),
    # 客家
    ("天光日朝晨七点出发", "明天早上七点出发"),
    ("今晡日暗晡八点", "今天晚上八点"),
    # 湘语
    ("明朝子下午三点", "明天下午三点"),
    # 晋语
    ("黑夜八点提醒我", "晚上八点提醒我"),
])
def test_normalize_dialect_time_words(raw, expected):
    assert normalize_dialect(raw) == expected


def test_normalize_dialect_hubei_common_phrases():
    """湖北日常口语：劝人、程度、称呼、宵夜这类说法也要能归一。"""
    assert normalize_dialect("莫慌莫急，我克一哈就来") == "别慌别急，我去一下就来"
    assert normalize_dialect("蛮冷蛮累，屋里消夜") == "很冷很累，家里吃夜宵"
    assert normalize_dialect("拐子蛮扎实") == "哥哥很棒"
    assert normalize_dialect("莫闹眼子") == "别忽悠"
    # 「么样」= 怎么；但不能把普通话「怎么样」改坏（守卫字「怎」）
    assert normalize_dialect("你么样了") == "你怎么了"
    assert normalize_dialect("这个事怎么样") == "这个事怎么样"
    assert normalize_dialect("什么事") == "什么事"


def test_normalize_dialect_hubei_more_phrases():
    """湖北口语补充：听到的说法（含 ASR 同音写法）也要能归一。"""
    assert normalize_dialect("你搞么子") == "你干什么"
    assert normalize_dialect("为么斯不克") == "为什么不去"
    assert normalize_dialect("在屋滴等我一哈") == "在家里等我一下"
    assert normalize_dialect("七过早再去") == "吃早饭再去"
    assert normalize_dialect("七饭了冇") == "吃饭了没"
    assert normalize_dialect("要不得就莫搞") == "不行就别搞"
    assert normalize_dialect("你莫样了") == "你怎么了"


def test_normalize_dialect_other_regions_more_phrases():
    """粤语/吴语/川渝/东北常用口语补充。"""
    assert normalize_dialect("唔使担心，听日见") == "不用担心，明天见"
    assert normalize_dialect("系唔系佢") == "是不是他"
    assert normalize_dialect("你几时睇") == "你什么时候看"
    assert normalize_dialect("勿要着急") == "不要着急"
    assert normalize_dialect("啷个搞的") == "怎么搞的"
    assert normalize_dialect("你干哈呢") == "你干什么呢"
    assert normalize_dialect("噶哈呢") == "干什么呢"
    assert normalize_dialect("啥时候走") == "什么时候走"


def test_normalize_dialect_is_idempotent():
    once = normalize_dialect("听日下昼三点提我开会")
    assert normalize_dialect(once) == once


def test_normalize_dialect_keeps_standard_text():
    text = "明天下午三点提醒我开会"
    assert normalize_dialect(text) == text


def test_normalize_dialect_handles_empty():
    assert normalize_dialect("") == ""
