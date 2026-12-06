"""语音识别统一入口：按配置选择本地离线（Vosk）或阿里云在线识别。"""

from config import ASR_BACKEND

if ASR_BACKEND == "aliyun":
    from cloud_asr import recognize_audio, AsrResult
else:
    from local_asr import recognize_audio, AsrResult

BACKEND = ASR_BACKEND
