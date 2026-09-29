# Code Defect Engine（FastAPI）
# 说明：模型产物 models/（约 480MB，含 CodeBERT）不打入镜像，
#       由 docker-compose 以卷挂载方式提供，避免镜像过大且便于更新模型。
# 基础镜像源可通过构建参数覆盖（默认官方源；国内构建可传
#   --build-arg REGISTRY=docker.m.daocloud.io/library），不写入主机配置。
ARG REGISTRY=docker.io/library
FROM ${REGISTRY}/python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# GitPython 运行时依赖系统 git；gcc 等仅在个别轮子编译时需要
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装 CPU 版 torch（满足 requirements 中的 torch 约束，镜像体积远小于 CUDA 版；
# 推理、SZZ、SHAP 与全部测试均可在 CPU 下运行，CodeBERT 全量微调除外）
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2.0"

COPY requirements.txt ./
RUN pip install -r requirements.txt

# 拷贝应用代码（.dockerignore 已排除 .venv/models/repositories 等）
COPY app ./app
COPY main.py ./
COPY scripts ./scripts
COPY data/fusion ./data/fusion

EXPOSE 8000

# 容器内以服务方式启动（关闭 --reload）
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
