"""agent/local_embedding.py —— 本地中文语义向量（BGE-small-zh-v1.5，ONNX int8）。

为什么需要它：
- 记忆语义召回原本只靠云端智谱 embedding-3。2026-12-29 实测该账号 embedding 接口返回
  HTTP 429「余额不足或无可用资源包」，`_vec_search` 静默降级，语义召回整条腿失效，
  只剩 FTS5/LIKE 的字面匹配（"家在哪儿" 捞不到 home=…）。
- 本地模型零密钥、零联网、CPU 约 3ms/条，评审机/无密钥/断网环境也能语义召回。

来源：BAAI/bge-small-zh-v1.5（MIT），ONNX 导出 Xenova/bge-small-zh-v1.5 的
onnx/model_quantized.onnx；文件随包分发在 calendar_backend/models/bge_small_zh/。

分词：内置纯 Python WordPiece（BERT 规则），不依赖 tokenizers/transformers，
避免打包漏依赖导致整条链路失效；索引与查询用同一套分词，保证一致性。
"""
from __future__ import annotations

import struct
import threading
from pathlib import Path
from typing import Dict, List, Optional

DIM = 512
MAX_LEN = 256

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "bge_small_zh"
MODEL_PATH = MODEL_DIR / "model.onnx"
VOCAB_PATH = MODEL_DIR / "vocab.txt"

_LOCK = threading.Lock()
_SESSION = None
_VOCAB: Optional[Dict[str, int]] = None
_UNAVAILABLE_REASON: Optional[str] = None
_HAS_TOKEN_TYPE_IDS = False

# 记忆入库文本：类别/键的中文说法 + 原始 key=value。
# 实测（9 条记忆 × 18 条查询）这种格式比纯 "key=value" 的检索区分度更好：
# 正确命中均值 0.48，无关查询最高 0.37，阈值 0.40 即可分开。
_CATEGORY_LABEL = {
    "location": "地点",
    "person": "人物",
    "preference": "偏好",
    "route": "路线",
    "other": "其他",
}
_KEY_LABEL = {
    "home": "家",
    "work": "公司",
    "school": "学校",
    "hangout": "常去的地方",
    "frequent_start": "常用出发地",
    "name": "姓名",
    "nickname": "昵称",
    "seat": "座位偏好",
    "transport": "交通方式",
    "common_route": "常用路线",
    "height": "身高",
    "weight": "体重",
    "birthday": "生日",
    "allergy": "过敏",
    "avoid_food": "忌口",
    "voice_speed": "语速偏好",
    "dialect": "方言",
    "emergency_contact": "紧急联系人",
}


def index_text(category: str, key: str, value: str) -> str:
    """把一条记忆渲染成用于向量化/检索的文本。"""
    cat = _CATEGORY_LABEL.get((category or "other").strip().lower(), category or "其他")
    k = (key or "").strip()
    label = _KEY_LABEL.get(k, k)
    return f"{cat} {label} {k}={(value or '').strip()}"


def _load() -> bool:
    """懒加载模型与词表。失败记下原因并返回 False（调用方降级）。"""
    global _SESSION, _VOCAB, _UNAVAILABLE_REASON, _HAS_TOKEN_TYPE_IDS
    if _SESSION is not None and _VOCAB is not None:
        return True
    if _UNAVAILABLE_REASON:
        return False
    with _LOCK:
        if _SESSION is not None and _VOCAB is not None:
            return True
        if _UNAVAILABLE_REASON:
            return False
        try:
            if not MODEL_PATH.exists() or not VOCAB_PATH.exists():
                _UNAVAILABLE_REASON = f"模型文件缺失: {MODEL_PATH.name}/{VOCAB_PATH.name}"
                return False
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.log_severity_level = 3
            so.intra_op_num_threads = 2
            sess = ort.InferenceSession(
                str(MODEL_PATH), sess_options=so, providers=["CPUExecutionProvider"]
            )
            vocab: Dict[str, int] = {}
            with open(VOCAB_PATH, "r", encoding="utf-8") as f:
                for i, line in enumerate(f):
                    vocab[line.rstrip("\n")] = i
            for tok in ("[CLS]", "[SEP]", "[UNK]"):
                if tok not in vocab:
                    raise RuntimeError(f"词表缺少特殊符号 {tok}")
            _SESSION = sess
            _VOCAB = vocab
            _HAS_TOKEN_TYPE_IDS = any(i.name == "token_type_ids" for i in sess.get_inputs())
            return True
        except Exception as e:  # noqa: BLE001
            _UNAVAILABLE_REASON = f"本地向量模型加载失败: {e}"
            return False


def available() -> bool:
    """本地语义向量是否可用（模型文件在包内 + onnxruntime 可 import）。"""
    return _load()


def unavailable_reason() -> Optional[str]:
    return _UNAVAILABLE_REASON


def _is_cjk(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF
        or 0x3400 <= cp <= 0x4DBF
        or 0xF900 <= cp <= 0xFAFF
        or 0x20000 <= cp <= 0x2A6DF
    )


def _is_punct(ch: str) -> bool:
    cp = ord(ch)
    return (
        33 <= cp <= 47
        or 58 <= cp <= 64
        or 91 <= cp <= 96
        or 123 <= cp <= 126
        or 0x3000 <= cp <= 0x303F
        or 0xFF00 <= cp <= 0xFFEF
    )


def _basic_tokenize(text: str) -> List[str]:
    """BERT basic tokenizer：空白切分、中文逐字、标点单独成词（不做小写化）。"""
    out: List[str] = []
    buf: List[str] = []
    for ch in text:
        if ch.isspace():
            if buf:
                out.append("".join(buf))
                buf = []
        elif _is_cjk(ch) or _is_punct(ch):
            if buf:
                out.append("".join(buf))
                buf = []
            out.append(ch)
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _wordpiece(token: str, vocab: Dict[str, int]) -> List[str]:
    if token in vocab:
        return [token]
    if len(token) > 100:
        return ["[UNK]"]
    start = 0
    pieces: List[str] = []
    while start < len(token):
        end = len(token)
        cur = None
        while start < end:
            piece = token[start:end]
            if start > 0:
                piece = "##" + piece
            if piece in vocab:
                cur = piece
                break
            end -= 1
        if cur is None:
            return ["[UNK]"]
        pieces.append(cur)
        start = end
    return pieces


def encode(text: str, max_len: int = MAX_LEN) -> List[int]:
    """文本 → token id 序列（含 [CLS]/[SEP]）。模型不可用时抛异常。"""
    if not _load():
        raise RuntimeError(_UNAVAILABLE_REASON or "本地向量模型不可用")
    vocab = _VOCAB or {}
    ids = [vocab["[CLS]"]]
    for tok in _basic_tokenize(text):
        for piece in _wordpiece(tok, vocab):
            ids.append(vocab.get(piece, vocab["[UNK]"]))
            if len(ids) >= max_len - 1:
                break
        if len(ids) >= max_len - 1:
            break
    ids.append(vocab["[SEP]"])
    return ids


def embed(text: str) -> Optional[bytes]:
    """单条文本向量化，返回 L2 归一化的 float32 小端字节（512 维）。失败返回 None。"""
    if not text or not text.strip():
        return None
    if not _load():
        return None
    try:
        import numpy as np

        ids = encode(text)
        n = len(ids)
        feed = {
            "input_ids": np.array([ids], dtype=np.int64),
            "attention_mask": np.ones((1, n), dtype=np.int64),
        }
        if _HAS_TOKEN_TYPE_IDS:
            feed["token_type_ids"] = np.zeros((1, n), dtype=np.int64)
        hidden = _SESSION.run(None, feed)[0]  # last_hidden_state [1, L, 512]
        cls = hidden[0, 0].astype("float32")
        norm = float(np.linalg.norm(cls))
        if norm <= 1e-6:
            return None
        vec = (cls / norm).astype("<f4")
        return vec.tobytes()
    except Exception:  # noqa: BLE001
        return None


def embed_batch(texts: List[str]) -> List[Optional[bytes]]:
    """批量向量化（逐条推理，CPU 上每条几毫秒，够用且省内存）。"""
    return [embed(t) for t in texts]


def cosine(blob_a: bytes, blob_b: bytes) -> float:
    """两个归一化向量的余弦相似度（调试/自测用；召回走 sqlite-vec）。"""
    if not blob_a or not blob_b or len(blob_a) != len(blob_b):
        return 0.0
    n = len(blob_a) // 4
    a = struct.unpack(f"<{n}f", blob_a)
    b = struct.unpack(f"<{n}f", blob_b)
    return float(sum(x * y for x, y in zip(a, b)))
