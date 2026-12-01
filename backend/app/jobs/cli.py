"""알림 잡 단독 실행 — GitHub Actions 백업(`.github/workflows/alerts-fallback.yml`, plans/163 C).

Render 서버가 죽었거나 배포가 실패해 스케줄러가 돌지 않아도 정기 적립·낙폭 추매 알림은 가게 한다.

    JOB_RUNNER=actions uv run python -m app.jobs.cli dip-buy-day [dca-missed ...]

- **주문·브로커 조회를 하는 잡은 넣지 않는다.** 자격증명 키(`KIS_CRED_ENCRYPTION_KEY`)를 Actions에 두지 않기 위함이다.
- 스케줄러를 띄우지 않고, `scheduler_heartbeat`도 기록하지 않는다 — 기록하면 운영 서버의 중단 구간이 가려진다.
- Render가 이미 보낸 알림은 각 잡의 `claim_durable` 선점 때문에 다시 가지 않는다. 시간대 밖이면 잡이 바로 끝난다.
- 잡은 실패를 스스로 처리(로그·Sentry)하고 삼키므로, 종료 코드는 인자 오류일 때만 0이 아니다.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable

import structlog

from app.core.config import settings
from app.core.logging import configure_logging

logger = structlog.get_logger()


def _jobs() -> dict[str, Callable[[], Awaitable[None]]]:
    from app.jobs.dca_cash_shortfall import run_dca_cash_shortfall_check
    from app.jobs.dca_dip_buy_notice import run_dip_buy_day_notice, run_dip_buy_pre_notice
    from app.jobs.dca_missed_notice import run_dca_missed_notice

    return {
        "dip-buy-day": run_dip_buy_day_notice,
        "dip-buy-pre": run_dip_buy_pre_notice,
        "dca-missed": run_dca_missed_notice,
        "dca-shortfall": run_dca_cash_shortfall_check,
    }


JOB_NAMES = ("dip-buy-day", "dip-buy-pre", "dca-missed", "dca-shortfall")


def _init_sentry() -> None:
    if not settings.sentry_dsn:
        return
    import sentry_sdk

    from app.core.sentry_options import SENTRY_DATA_COLLECTION, scrub_event, scrub_span

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=f"{settings.app_env}-actions",
        release=settings.sentry_release or None,
        traces_sample_rate=0.0,
        data_collection=SENTRY_DATA_COLLECTION,
        before_send=scrub_event,
        before_send_span=scrub_span,
    )


async def run(names: list[str]) -> None:
    from app.core.cache_store import close_cache_store
    from app.core.database import engine
    from app.providers.http_client import close_http_client

    jobs = _jobs()
    try:
        for name in names:
            logger.info("cli_job_started", job=name, runner=settings.job_runner or "local")
            await jobs[name]()
            logger.info("cli_job_finished", job=name)
    finally:
        await close_http_client()
        await close_cache_store()
        await engine.dispose()


def main(argv: list[str]) -> int:
    names = argv or list(JOB_NAMES)
    unknown = [n for n in names if n not in JOB_NAMES]
    if unknown:
        print(f"unknown job(s): {', '.join(unknown)} — choose from {', '.join(JOB_NAMES)}", file=sys.stderr)
        return 2
    configure_logging()
    _init_sentry()
    asyncio.run(run(names))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
