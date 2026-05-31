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

# 系统依赖（pyttsx3 可选的 espeak，无头环境下跳过）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libespeak1 \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖
COPY calendar_backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 后端代码
COPY calendar_backend/ .

# 前端构建产物
COPY --from=frontend /app/frontend/dist ./frontend_dist

# SQLite 数据目录
RUN mkdir -p /app/data
ENV DB_PATH=/app/data/calendar.db

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
