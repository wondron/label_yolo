# 先构建页面，再装后端。页面由后端一起提供，所以只有一个容器、一个端口。
# 一般不直接用，用 docker compose，见 README 的「部署到服务器」
ARG NODE_IMAGE=node:22-slim
ARG PYTHON_IMAGE=python:3.13-slim

FROM ${NODE_IMAGE} AS page
ARG NPM_REGISTRY=https://registry.npmjs.org
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --registry "$NPM_REGISTRY"
COPY frontend/ ./
RUN npm run build

FROM ${PYTHON_IMAGE}
ARG PIP_INDEX_URL=https://pypi.org/simple
# 有 NVIDIA 显卡时是 onnxruntime-gpu[cuda,cudnn]，由 docker-compose.gpu.yml 设
ARG ONNXRUNTIME=onnxruntime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt "$ONNXRUNTIME"
COPY backend/ ./
COPY deploy/config.docker.yaml config/config.local.yaml
COPY --from=page /page/dist /app/frontend/dist
VOLUME /data
EXPOSE 8350
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8350/api/health', timeout=4)"]
CMD ["python", "main.py"]
