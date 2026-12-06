from datetime import timedelta

import sentry_sdk
import structlog
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_MISSED, JobExecutionEvent
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.core.logging import redact_secrets
from app.utils.kst import now_kst

logger = structlog.get_logger()

# misfire_grace_time: APScheduler 기본값(1초)이면 이벤트 루프가 동기 연산(pandas/MVO 등)으로 잠깐만 밀려도
# 잡이 "missed"로 조용히 버려진다. coalesce=True라 늦게 실행돼도 1회로 합쳐지므로 넉넉히 잡는다.
# 주의: jobstore가 메모리라 프로세스 재시작(재배포/Render 무료 플랜 슬립) 사이에 놓친 잡은 이 값과 무관하게
# 복구되지 않는다 — 슬립은 Supabase pg_cron 핑(scripts/supabase_keepalive_cron.sql)이
# 막는다 (app/jobs/CLAUDE.md "스케줄러 실행 제약").
MISFIRE_GRACE_SECONDS = 900

scheduler = AsyncIOScheduler(
    timezone="Asia/Seoul",
    job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": MISFIRE_GRACE_SECONDS},
)


def _on_job_event(event: JobExecutionEvent) -> None:
    """잡이 예외를 밖으로 던졌거나(EVENT_JOB_ERROR) 유예시간을 넘겨 버려졌을 때(EVENT_JOB_MISSED) 기록.

    대부분의 잡은 내부에서 예외를 삼키지만, 삼키지 않는 잡(동기화·청소·플랜 실행 등)의 실패와 misfire는
    이 리스너 없이는 APScheduler 기본 stdlib 로그에만 남아 구조화 로그·Sentry에서 보이지 않는다.
    Sentry는 스택 없는 메시지로 보낸다 — 주문 실행 잡은 자격증명을 지역변수로 다룬다
    (`report_handled_failure`와 같은 이유).
    """
    if event.code == EVENT_JOB_MISSED:
        logger.warning("scheduler_job_missed", job_id=event.job_id, scheduled_run_time=str(event.scheduled_run_time))
    elif event.exception is not None:
        exc = event.exception
        logger.error(
            "scheduler_job_error",
            job_id=event.job_id,
            error=redact_secrets(str(exc)),
            error_type=type(exc).__name__,
        )
        sentry_sdk.capture_message(f"scheduler_job_error {event.job_id}: {type(exc).__name__}", level="error")


# `SCHEDULER_SCOPE=broker`(운영 DB를 같이 쓰는 로컬 PC 서버)가 돌리는 잡 — 운영이 부르지 못하는 키움의 실행·동기화와
# 이 프로세스 자신의 캐시·예열뿐. 알림·리포트·플랜 생성·하트비트는 운영만 돈다: 선점 키(`cache_keys._env_prefix`)와
# 하트비트 키가 환경별로 갈려 두 서버가 서로의 발송·중단 구간을 모른다.
BROKER_SCOPE_JOB_IDS = frozenset(
    {
        "asset_sync_post_execution",
        "asset_sync_intraday",
        "asset_sync_daily",
        "rebalancing_plan_buy_execution",
        "dca_fx_wait_retry",
        "cache_sweep",
        "kosdaq_tickers_refresh",
        "startup_warmup",
    }
)


def init_scheduler() -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    from app.core.config import settings
    from app.jobs.app_state_sweep import run_app_state_sweep
    from app.jobs.asset_sync import run_daily_asset_sync, run_intraday_asset_sync, run_post_execution_sync
    from app.jobs.cache_sweep import run_cache_sweep
    from app.jobs.challenge_deposit_reminder import run_challenge_deposit_reminder
    from app.jobs.challenge_monthly_wrap import run_challenge_monthly_wrap
    from app.jobs.dca_cash_shortfall import run_dca_cash_shortfall_check
    from app.jobs.dca_dip_buy_notice import run_dip_buy_day_notice, run_dip_buy_pre_notice
    from app.jobs.dca_fx_wait_retry import run_dca_fx_wait_retry
    from app.jobs.dca_missed_notice import run_dca_missed_notice
    from app.jobs.exchange_rate_alert import run_exchange_rate_alert_check
    from app.jobs.goal_achievement import run_goal_achievement_check
    from app.jobs.market_signal_alert import run_market_signal_alert_check
    from app.jobs.market_signal_daily_digest import run_market_signal_daily_digest
    from app.jobs.monthly_report import run_monthly_report
    from app.jobs.periodic_catchup import run_periodic_catchup
    from app.jobs.rebalancing_alert import run_rebalancing_alert_check
    from app.jobs.rebalancing_auto_execution import run_rebalancing_auto_execution
    from app.jobs.rebalancing_plan_buy_execution import run_rebalancing_plan_buy_execution
    from app.jobs.rebalancing_plan_sell_expiry import run_rebalancing_plan_sell_expiry
    from app.jobs.recommendation_drift_alert import run_recommendation_drift_alert
    from app.jobs.scheduler_heartbeat import run_scheduler_heartbeat
    from app.jobs.startup_warmup import run_startup_warmup
    from app.jobs.stock_price_alert import run_stock_price_alert_check
    from app.jobs.tactical_regime_check import run_tactical_regime_check
    from app.jobs.token_refresh import refresh_all_user_tokens
    from app.jobs.year_end_tax_reminder import run_year_end_tax_reminder
    from app.services.market_data.yahoo_price import refresh_kosdaq_tickers
    from app.services.scheduler_health_service import HEARTBEAT_INTERVAL_MINUTES

    def kst(**kwargs: str | int) -> CronTrigger:
        return CronTrigger(timezone="Asia/Seoul", **kwargs)

    jobs = [
        # 운영 서버는 평일 07:20~다음 날 01:00에만 깨어 있다(plans/168) — 하루 1회 잡은 그 안에 둔다
        (refresh_all_user_tokens, kst(hour=7, minute=30), "kis_token_refresh_daily"),
        # 밤 미국장 체결분을 오전 자동 실행 전에 반영 — 07:30 토큰 갱신 뒤
        (run_post_execution_sync, kst(day_of_week="mon-fri", hour=7, minute=50), "asset_sync_post_execution"),
        (run_intraday_asset_sync, kst(hour=15, minute=30), "asset_sync_intraday"),
        (run_daily_asset_sync, kst(hour=18, minute=0), "asset_sync_daily"),
        (run_exchange_rate_alert_check, IntervalTrigger(minutes=5), "exchange_rate_alert_check"),
        # 정각 정렬 필수 — notify_time(:00/:30)을 ±4분 창으로 매칭하므로, 기동 시각 기준 IntervalTrigger면
        # tick이 :x5에 놓일 때 모든 리밸런싱 알림이 매일 누락된다(plans/62 A3)
        (run_rebalancing_alert_check, kst(minute="*/10"), "rebalancing_alert_check_interval"),
        (run_market_signal_alert_check, IntervalTrigger(hours=1), "market_signal_alert_check_interval"),
        (run_rebalancing_auto_execution, kst(minute="*/5"), "rebalancing_auto_execution_intraday"),
        (run_rebalancing_plan_buy_execution, IntervalTrigger(minutes=1), "rebalancing_plan_buy_execution"),
        (run_rebalancing_plan_sell_expiry, IntervalTrigger(minutes=15), "rebalancing_plan_sell_expiry"),
        (run_dca_fx_wait_retry, IntervalTrigger(minutes=30), "dca_fx_wait_retry"),
        (run_stock_price_alert_check, IntervalTrigger(minutes=10), "stock_price_alert_check"),
        (run_monthly_report, kst(day=1, hour=9, minute=0), "monthly_report_job"),
        (run_goal_achievement_check, kst(hour=18, minute=45), "goal_achievement_check_daily"),
        (run_market_signal_daily_digest, kst(hour=8, minute=30), "market_signal_daily_digest"),
        # 미국 장 마감(서머타임 05:00/표준 06:00 KST) 후 일봉 확정 — 전술 배분 국면 점검·전환 알림
        (run_tactical_regime_check, kst(hour=7, minute=40), "tactical_regime_check_daily"),
        (
            run_year_end_tax_reminder,
            kst(month="11-12", day_of_week="mon", hour=9, minute=0),
            "year_end_tax_reminder",
        ),
        (run_recommendation_drift_alert, kst(day_of_week="mon", hour=9, minute=15), "recommendation_drift_alert"),
        (run_challenge_deposit_reminder, kst(day=25, hour=9, minute=0), "challenge_deposit_reminder"),
        (run_challenge_monthly_wrap, kst(day=1, hour=9, minute=30), "challenge_monthly_wrap"),
        # 정기 적립·낙폭 추매 알림은 슬립으로 정시를 놓쳐도 깨어난 뒤 보충되게 시간대 안에서 반복한다(plans/163 A3).
        # 같은 알림은 durable 선점으로 한 번만 가고, 잡 함수가 시간대 밖 실행(기동 직후 등)을 거른다.
        (run_dca_cash_shortfall_check, kst(hour="18-21", minute=30), "dca_cash_shortfall_check"),
        # 낙폭 추매 안내(plans/147, 주문 없음) — 적립일 1~3일 전 저녁 + 당일 아침(미국장 마감 종가 확정 후)
        (run_dip_buy_pre_notice, kst(hour="18-21", minute=40), "dca_dip_buy_pre_notice"),
        (run_dip_buy_day_notice, kst(hour="8-21", minute="10,40"), "dca_dip_buy_day_notice"),
        (run_dca_missed_notice, kst(hour="8-21", minute="20,50"), "dca_missed_notice"),
        (run_cache_sweep, IntervalTrigger(minutes=15), "cache_sweep"),
        (run_app_state_sweep, kst(hour=12, minute=10), "app_state_sweep"),
        (refresh_kosdaq_tickers, kst(hour=7, minute=35), "kosdaq_tickers_refresh"),
        (run_periodic_catchup, kst(hour="10-21", minute=25), "periodic_catchup"),
        # 중단 구간 기록(plans/158 A) — 무료 플랜 슬립 동안 AUTO 실행·알림이 멈춘 사실을 화면에 보이기 위함
        (run_scheduler_heartbeat, IntervalTrigger(minutes=HEARTBEAT_INTERVAL_MINUTES), "scheduler_heartbeat"),
    ]
    scope = settings.scheduler_scope
    if scope == "off":
        logger.info("scheduler_disabled", scope=scope)
        return
    if scope == "broker":
        jobs = [job for job in jobs if job[2] in BROKER_SCOPE_JOB_IDS]
    for func, trigger, job_id in jobs:
        scheduler.add_job(func, trigger, id=job_id, replace_existing=True)
    # 기동 직후 1회도 실행 — 07:35까지 비어 있으면 그동안 KOSDAQ 보유종목이 `.KS`로 조회돼 Yahoo 404가 난다
    scheduler.modify_job("kosdaq_tickers_refresh", next_run_time=now_kst())
    # 기동 직후 1회 — 환율·시장 신호·기술적 신호·JWKS 예열(콜드 스타트 첫 요청의 외부 API 대기 제거)
    scheduler.add_job(run_startup_warmup, id="startup_warmup", next_run_time=now_kst(), replace_existing=True)

    if scope == "all":
        # 슬립에서 깨어난 직후에도 보충한다 — 예열이 끝날 시간을 두고
        scheduler.modify_job("periodic_catchup", next_run_time=now_kst() + timedelta(minutes=2))
        # 깨어난 직후 바로 — 잠든 구간을 첫 요청 직후부터 기록해 둔다
        scheduler.modify_job("scheduler_heartbeat", next_run_time=now_kst())
        # 적립·추매 알림 보충도 깨어난 직후에 — 다음 정시(최대 30분 뒤)를 기다리면 그 사이 다시 잠들 수 있다.
        # 하트비트가 중단 구간을 먼저 기록하도록 조금 뒤에 돈다. 시간대 밖이면 잡 함수가 바로 끝난다.
        for job_id in (
            "dca_dip_buy_day_notice",
            "dca_missed_notice",
            "dca_cash_shortfall_check",
            "dca_dip_buy_pre_notice",
        ):
            scheduler.modify_job(job_id, next_run_time=now_kst() + timedelta(minutes=3))

    scheduler.add_listener(_on_job_event, EVENT_JOB_ERROR | EVENT_JOB_MISSED)
    scheduler.start()
    logger.info("scheduler_started", scope=scope, jobs=len(scheduler.get_jobs()))
