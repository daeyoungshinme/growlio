# 스케줄러 잡

> 공통 규칙은 `backend/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

## Jobs (`jobs/`, APScheduler)

| 파일 | 주기 (KST) | 비고 |
|---|---|---|
| `asset_sync.py` | 평일 07:50 / 매일 15:30 intraday·18:00 daily | 07:50은 **접수 주문이 마지막 동기화보다 뒤인 계좌만**(`plan_gates.last_accepted_order_at`) — 없으면 밤 체결 계좌의 오전 AUTO가 막힌다. 나머지는 전체 계좌 스냅샷 |
| `exchange_rate_alert.py` / `stock_price_alert.py` | 5분 / 10분 | |
| `rebalancing_alert.py` | 10분(:00·:10…) | 드리프트 알림. 07:30 이전 `notify_time`은 07:30에 발송(`EARLIEST_NOTIFY_TIME`) |
| `rebalancing_auto_execution.py` | 5분(두 시장이 닫히면 정액 적립만) | AUTO 플랜 생성(실행 안 함). **스케줄 준수**: DRIFT_ONLY/SCHEDULE_ONLY는 `is_auto_schedule_day`일 때만(빠지면 월간 AUTO가 매 거래일 실행). 알림마다 `claim_durable`로 원자적 선점 |
| `rebalancing_plan_buy_execution.py` | 1분 | 대기 지난 매수 leg 실행 + 승인 기록된(`APPROVED`) leg 실행 |
| `rebalancing_plan_sell_expiry.py` | 15분 | 매도 승인 만료 + stuck leg 마감 |
| `market_signal_alert.py` / `market_signal_daily_digest.py` | 1시간 / 08:30 | 등급 전환 / 요약(옵트인) |
| `tactical_regime_check.py` | 07:40 | 국면 확정·틸트 + 국면/웅덩이 알림. 주문 없음 |
| `dca_cash_shortfall.py` | 18~21시 매시 30분 | 적립 자동매수 1~3일 전 예수금 부족 알림. 판정은 `services/dca_cash_shortfall_service.py`(action-items와 공유) |
| `dca_dip_buy_notice.py` | 18~21시 :40 + 08~21시 :10·:40 | 낙폭 추매 안내 — 사용자 알림 방식대로: 구간 도달(규칙 `notified_tiers`로 구간당 1회) / 매달 정한 날(1~3일 전 예정·당일 확정(지난 알림일도 3일 안이면 보충)·회복 시 취소, 사용자·날짜·시점별 durable dedup). 사용자당 한 건으로 묶음 |
| `dca_missed_notice.py` | 08~21시 :20·:50 | 서버 중단으로 빠진 정기 적립(최근 3일)을 알림(`DCA_MISSED`). 판정은 `missed_auto_run_days` |
| `dca_fx_wait_retry.py` | 30분 | 환전 대기(WAITING_FX) leg — 미국장 중 달러 재확인해 충분하면 PENDING 복귀, 기한(평일 5일) 지나면 만료 |
| `goal_achievement.py` | 18:45 | 같은 목표는 1회만(연간 목표는 연도별, 목표 금액 바꾸면 재발송) — `app_state` 발송 키 |
| `monthly_report.py` / `challenge_monthly_wrap.py` | 매월 1일 09:00 / 09:30 | |
| `challenge_deposit_reminder.py` | 매월 25일 09:00 | 옵트인 |
| `year_end_tax_reminder.py` | 11~12월 매주 월 09:00 | 옵트인 |
| `recommendation_drift_alert.py` | 매주 월 09:15 | 옵트인 |
| `token_refresh.py` | 07:30 | 만료 18h 미만 토큰만 `force_refresh` — 없으면 남은 토큰을 돌려받아 장중 만료. 실패는 스택 없는 capture_message(자격증명 지역변수 전송 방지) |
| `startup_warmup.py` | 기동 직후 1회 | 환율·JWKS·시장신호·차트 지표·환율 1년 일봉·전술 틸트 입력 예열 |
| `periodic_catchup.py` | 기동 2분 뒤 + 10~21시 매시 25분 | 놓친 월간 잡 보충(1~3일: 리포트·챌린지 결산, 25~28일: 독려). 월 단위 dedup이 있는 잡만 넣을 것 |
| `cache_sweep.py` / `app_state_sweep.py` | 15분 / 12:10 | 만료 캐시 / durable row 청소 |
| `scheduler_heartbeat.py` | 5분 + 기동 직후 | 마지막 실행 시각·중단 구간 기록(`scheduler_health_service`) — 슬립 동안 AUTO 실행이 빠진 걸 화면에 보이기 위함 |
| `kosdaq_tickers_refresh` (`market_data/yahoo_price.py`, jobs 파일 없음) | 기동 직후 + 07:35 | KOSDAQ 종목 목록(`.KQ` 교정용) |
| `cli.py` | — | 알림 잡 단독 실행(`python -m app.jobs.cli <잡>`) — GitHub Actions 백업 전용(`alerts-fallback.yml`). **주문·브로커 조회 잡은 넣지 않는다**, 하트비트도 안 쓴다 |
| `_job_helpers.py` | — | job 공통 헬퍼(`run_alert_job`·`within_kst_hours`·`peak_rss_mb`·`challenge_reminder_recipients`). 유저별 루프 `run_per_user`·`report_job_failure`는 `core/job_runner.py`(알림 서비스도 쓰므로 core) |

- **새 job**: 파일 생성 → `scheduler.py` `init_scheduler()` jobs 리스트에 `(함수, 트리거, id)` 추가(cron은 `kst(...)` 헬퍼) → `tests/test_scheduler.py` `EXPECTED_JOB_IDS` 갱신.

## 스케줄러 실행 제약 (운영)

- 잡은 전부 웹 프로세스 안 APScheduler(메모리 jobstore). **Render 무료 플랜은 15분 무요청 시 잠들고, 그동안 AUTO 실행 포함 모든 잡이 멈춘다.** 깨우기는 `scripts/supabase_keepalive_cron.sql`(pg_cron). **평일 07:20~다음 날 01:00 KST만 깨운다**(무료 750시간을 다른 서비스와 나눠 쓴다) — 하루 1회 잡은 이 안에 둘 것. 시간대는 SQL·`scheduler_health_service.AWAKE_*`·프론트 `constants/serverSchedule.ts` 세 곳을 함께 바꾼다. 쉬는 시간은 화면 표시에서만 빼고(`outside_planned_rest`) `missed_auto_run_days`에는 그대로 넣는다. NOTIFY 알림의 주말 지정일은 월요일로 미룬다. GitHub Actions 스케줄은 스로틀로 2~9시간 간격이라 깨우기로 못 쓴다.
- 재시작 사이 놓친 실행은 스케줄러가 복구하지 않는다. 대신 잡이 스스로 보충한다: **정기 적립(정액)만** 지정 시각 뒤 그날 늦게 실행(`is_auto_execution_due` — 시장 조건 없음, 두 시장이 다 닫힌 휴장일 저녁에도 평가: 정액 적립 매수 leg는 그 시장이 닫혀 있거나 대기 중 마감되면 다음 개장까지 기한을 미룬다. 일반 AUTO는 ±4분 창 그대로, 닫힌 시장 leg는 만료), 적립·추매 알림은 시간대 안에서 반복 + 기동 3분 뒤 1회. 중단 구간은 `scheduler_heartbeat`가 기록한다. **`missed_auto_run_days`는 잡과 같은 tick 조건(`_tick_eligible`)** — 실행 창을 바꾸면 함께 고칠 것. `misfire_grace_time`(900초)은 살아 있는 동안의 지연만 커버.
- **실행 주체가 둘일 수 있다**: Render 스케줄러 + Actions 백업(`jobs/cli.py`, 알림만). 백업 대상 잡의 dedup은 **발송 전 `claim_durable` 선점**(실패 시 `delete_durable`) — get→send→set으로 되돌리면 중복 발송된다. 백업 대상 잡은 밤 발송을 막도록 `within_kst_hours`로 스스로 거른다. `JOB_RUNNER=actions`는 자격증명 키 없이 뜨고 KIS 시세 폴백을 건너뛴다.
- 단일 인스턴스 전제 — 2개↑(무중단 재배포 겹침 포함)면 선점 키가 없는 잡은 중복 실행된다. **같은 DB를 쓰는 로컬 서버는 `SCHEDULER_SCOPE=broker`**(키움 실행·동기화 잡만) — 선점 키에 `APP_ENV` 접두사가 붙어 운영과 로컬의 선점은 서로를 막지 못한다. 새 잡이 키움을 부르면 `BROKER_SCOPE_JOB_IDS`에도 넣는다
