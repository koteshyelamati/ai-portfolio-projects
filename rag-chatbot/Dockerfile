# syntax=docker/dockerfile:1
# Official Python image via the ECR Public mirror: avoids Docker Hub pull limits in
# CodeBuild/App Runner. Override with --build-arg PYTHON_IMAGE=python:3.12-slim.
ARG PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.12-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RAG_STORE_PATH=/data/store.json \
    PORT=8000

WORKDIR /app

# Install dependencies first so code changes don't invalidate this layer.
# Build with --build-arg WITH_OPENAI=1 to include the optional OpenAI integration.
ARG WITH_OPENAI=0
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && if [ "$WITH_OPENAI" = "1" ]; then pip install "langchain-openai>=0.2"; fi

COPY app ./app

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data && chown appuser /data
USER appuser
VOLUME ["/data"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=2)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
