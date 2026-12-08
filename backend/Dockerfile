FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.13-slim AS builder
WORKDIR /app
COPY --from=uv /uv /bin/uv
COPY pyproject.toml uv.lock ./
# 프로젝트 자체는 설치하지 않는다 — 의존성 레이어가 app/ 변경에 무효화되지 않게
RUN UV_PROJECT_ENVIRONMENT=/venv uv sync --locked --no-dev --no-install-project

FROM python:3.13-slim AS runtime
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN adduser --disabled-password --gecos '' appuser
COPY --from=builder /venv /venv
# 코드는 root 소유로 둔다 — 런타임 사용자가 앱 코드를 고칠 수 없게(plans/156 C6). 실행 중 쓰는 곳은 appuser 홈
# (yfinance 캐시 등)뿐이다
COPY . .
USER appuser
# 프로젝트를 설치하지 않으므로 scripts/*(bootstrap_alembic.py)의 `import app`이 이 경로에 의존한다
ENV PATH="/venv/bin:$PATH" PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
# uvicorn 접속 로그는 structlog를 거치지 않아 메일 링크 토큰 경로가 평문으로 남는다 — 요청 로그는 마스킹된
# `http_request`가 대신한다(plans/160 A1)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
