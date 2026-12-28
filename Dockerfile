# 声行 Docker 镜像（云端/自用实验路线，风险说明见 docs/云端部署风险说明.md）
# ⚠ 后端无鉴权：compose 默认只绑 127.0.0.1；上云必须加鉴权/反向代理，禁止裸奔。
# ⚠ 启动阻塞：routes/sign.py -> sign_hands 顶层 import cv2，精简依赖无 opencv 时
#   整个服务导入期失败。需先给 sign/face 路由做可选导入降级（推荐），
#   或按下方注释改装 headless 视觉依赖。未真跑 docker build 验证前勿宣称一键可用。

# ── Stage 1: 构建前端 ──────────────────────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# ── Stage 2: Python 后端 + 前端静态文件 ─────────────────────────────
FROM python:3.12-slim
WORKDIR /app

# 系统依赖：
# - ffmpeg：pydub/imageio-ffmpeg 转码兜底
# - libgl1/libglib2.0-0/libgomp1：仅当改装 opencv-python-headless/mediapipe 时需要，
#   精简集可删这三行以减小镜像；保留是为路线 B 预留（见风险说明第 2 节）。
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖：云端精简集（去掉 pywinauto/opencv/mediapipe/vosk/
# faster-whisper/pyttsx3 等桌面/视觉重包），不要改回 requirements.txt 全量。
COPY calendar_backend/requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt

# 后端代码（.dockerignore 已排除 calendar.db/.env/tests/training/大模型，
# 防止真实日程库与密钥被打进镜像）
COPY calendar_backend/ .

# 前端构建产物
# 注：前端打包 dist 写死 http://127.0.0.1:8000/api，换机器打开页面会连访客
# 自己电脑的 8000；云端同源托管需前端改相对基址（前端待办，见风险说明）。
COPY --from=frontend /app/frontend/dist ./frontend_dist

# SQLite 数据目录
RUN mkdir -p /app/data
ENV DB_PATH=/app/data/calendar.db

EXPOSE 8000
# 容器内绑 0.0.0.0 是 Docker 常规做法；对外暴露范围由 compose 的端口绑定
# 控制（默认 127.0.0.1）。不要直接 docker run -p 8000:8000 上公网。
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
