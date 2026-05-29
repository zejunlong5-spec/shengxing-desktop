# ── 语音日历 后端环境 (Python 3.10+，文档使用 3.12) ──────────────
# 系统依赖（需先单独安装，非 pip）：ffmpeg
 
# Web 框架
fastapi==0.115.*
uvicorn[standard]==0.32.*
pydantic==2.*
python-multipart          # 表单/文件上传
sse-starlette             # SSE 推送
 
# 语音识别
openai-whisper            # 包名 openai-whisper，import 名 whisper
pydub                     # 音频预校验（格式/时长/静音）
numpy                     # 置信度计算
 
# NLP 解析
openai                    # LLM 主路径（千问 DashScope，需 DASHSCOPE_API_KEY 环境变量）
dateparser                # 时间解析 fallback
borax                     # 节日解析 fallback
 
# 提醒播报
pyttsx3                   # 本地 TTS（Linux 需 espeak/espeak-ng）
 
# 日志
loguru

{
  "name": "voice-calendar-frontend",
  "version": "1.0.0",
  "description": "语音日历前端 (Vue 3 + Vite + Element Plus + Pinia)",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "vue": "^3.4.0",
    "element-plus": "^2.7.0",
    "@element-plus/icons-vue": "^2.3.0",
    "pinia": "^2.1.0",
    "axios": "^1.7.0",
    "dayjs": "^1.11.0"
  },
  "devDependencies": {
    "vite": "^5.3.0",
    "@vitejs/plugin-vue": "^5.0.0"
  }
}
 