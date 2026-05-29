import re
from typing import Optional
from loguru import logger

INTENT_RULES = [
    ("delete", re.compile(r"取消|删除|删掉|去掉|不要了|不去了|移除|清除")),
    ("update", re.compile(r"改[到为成]|推迟|提前[到至]|延[期后]|换[到成]|调整[到为]|挪[到]")),
    ("query",  re.compile(r"有什么|什么事|查[一看]|看看|有没有|几[个件]事|安排了|日程|行程")),
    ("add",    re.compile(r"提醒我|添加|新[建增]|加[一个]|安排|记[一下住]|帮我[记加]|别忘")),
]

def detect_intent(text: str) -> str:
    for intent, pattern in INTENT_RULES:
        if pattern.search(text):
            return intent
    return "add"

def extract_title(text: str, intent: str,
                  date_str: Optional[str] = None,
                  time_str: Optional[str] = None) -> str:
    result = text
    for _, pattern in INTENT_RULES:
        result = pattern.sub("", result)
    time_words = [
        "今天","明天","后天","大后天",
        "下周","这周","本周","周一","周二","周三","周四","周五","周六","周日",
        "上午","下午","早上","晚上","中午","傍晚","凌晨",
        r"\d{1,2}[点时号日月]\s*\d{0,2}[分半]?",
    ]
    for w in time_words:
        result = re.sub(w, "", result)
    result = re.sub(r"[的了吧呢啊哦嗯，。！？、]", "", result).strip()
    return result or text[:20]
