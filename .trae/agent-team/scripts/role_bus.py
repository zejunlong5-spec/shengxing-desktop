#!/usr/bin/env python3
"""AgentTeam 公共派单总线 role_bus
所有角色脚本都可以 import 这个模块，在发现问题时 dispatch 到对应角色收件箱。

目标路径约定（角色脚本里直接字符串匹配即可）：
  role_inbox/<角色名>.jsonl     派单给某角色
  team_events.jsonl            所有事件（经理看板读这个）
"""
import os, json, datetime, threading

APPDATA = os.path.expandvars(r"%APPDATA%\声行")
INBOX_DIR = os.path.join(APPDATA, "role_inbox")
EVENTS = os.path.join(APPDATA, "team_events.jsonl")

# 文件名锁（Windows 下 jsonl 多进程追加不能裸写）
_lock = threading.Lock()

def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def dispatch(target, severity, msg, payload=None):
    """派单给角色。

    Args:
        target:   角色名（收件箱文件名，如 '清理师' / '巡警' / '文档管理员'）
        severity: 严重级别 'info' / 'warn' / 'error'
        msg:      问题描述（<=200 字，太长截断）
        payload:  可选附加数据（dict，随 json 序列化）

    Returns:
        写入的记录 dict（方便调用者打日志）
    """
    if not target or not isinstance(target, str):
        return None
    msg = (msg or "")[:500]
    rec = {"ts": _now(), "target": target, "severity": severity, "msg": msg}
    if payload:
        rec["payload"] = payload

    with _lock:
        try:
            os.makedirs(INBOX_DIR, exist_ok=True)
            with open(EVENTS, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            inbox_path = os.path.join(INBOX_DIR, f"{target}.jsonl")
            with open(inbox_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"[role_bus] dispatch 失败: {e}", flush=True)
            return None
    return rec

def inbox_read(target, since_ts=None):
    """读某角色收件箱里的未处理记录。
    since_ts: 可选，只返回 ts >= 此值的记录（避免重复消费）
    返回 list[dict]，按 ts 升序。
    """
    inbox_path = os.path.join(INBOX_DIR, f"{target}.jsonl")
    if not os.path.exists(inbox_path):
        return []
    out = []
    try:
        with open(inbox_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if since_ts and r.get("ts", "") < since_ts:
                    continue
                out.append(r)
    except Exception:
        return []
    return out

def inbox_counts():
    """所有收件箱的条数，返回 {角色名: 条数}"""
    out = {}
    if not os.path.isdir(INBOX_DIR):
        return out
    for fn in os.listdir(INBOX_DIR):
        if fn.endswith(".jsonl"):
            try:
                with open(os.path.join(INBOX_DIR, fn), encoding="utf-8") as f:
                    out[fn[:-6]] = sum(1 for _ in f)
            except Exception:
                pass
    return out

def inbox_clear(target=None, before_ts=None):
    """清空某角色收件箱，或清空所有。before_ts 只清早于该时间的记录。"""
    with _lock:
        if target:
            paths = [os.path.join(INBOX_DIR, f"{target}.jsonl")]
        else:
            paths = [os.path.join(INBOX_DIR, fn) for fn in os.listdir(INBOX_DIR) if fn.endswith(".jsonl")]
        for p in paths:
            if before_ts is None:
                try: os.remove(p)
                except OSError: pass
            elif os.path.exists(p):
                kept, removed = [], []
                with open(p, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line: continue
                        try:
                            r = json.loads(line)
                            if r.get("ts", "") < before_ts:
                                removed.append(line)
                            else:
                                kept.append(line)
                        except Exception:
                            kept.append(line)
                with open(p, "w", encoding="utf-8") as f:
                    for l in kept:
                        f.write(l + "\n")
