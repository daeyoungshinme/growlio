# 계획 163 — 정기 적립 + 낙폭 추매를 서버 슬립과 무관하게 (2026-12-01)

## Context
사용자 요청: "정기 적립식 투자를 기본으로 하고, 특정 기준 아래에 도달했을 때 추매하는 게 가장 중요한 기능이다. 알림 등을 운영 서버가 구동되지 않아도 동작하게 할 방법이 있으면 검토해 달라."

조사 결과, 가장 중요한 두 흐름이 모두 서버 슬립에 취약했다.

- 잡은 전부 Render 웹 프로세스 안의 APScheduler에서 돈다. Render 무료 플랜은 15분 동안 요청이 없으면 잠든다. `keep-alive.yml`은 GitHub 스로틀 때문에 실제로 2~9시간 간격으로만 돈다. 그래서 새벽·아침에는 사실상 늘 잠들어 있다.
- **정기 적립 자동매수**는 지정 시각 ±4분 창에서만 실행됐다. 그 순간 서버가 잠들어 있으면 그 달 적립이 통째로 빠졌다. 빠진 사실은 홈 `AUTOMATION_PAUSED`에만 보이고 푸시는 없었다.
- **낙폭 추매 알림**
  - 당일 안내는 08:10에 `run == today`일 때만 보냈다. 08:10에 잠들어 있으면 그 달 안내가 사라졌다.
  - ON_REACH도 08:10에만 돌았다.
  - dedup은 발송 **뒤에** 키를 쓰는 방식(get → send → set)이었다. 실행 주체가 둘이 되면 같은 알림이 두 번 간다.
- 서버 없이 알림을 보내는 경로는 하나도 없었다(Supabase 함수·pg_cron·로컬 알림·웹 푸시 모두 없음).

## 결정(사용자, 2026-12-01)
- 구동 방식: **외부 크론으로 서버를 깨우는 것을 기본으로 하고, GitHub Actions가 알림을 직접 보내는 백업을 둔다.**
- 늦은 적립: 지정 시각에 서버가 자고 있었으면 **같은 날(KST) 장중에 늦게라도 실행**한다. 하루를 넘기면 실행하지 않고 빠짐 알림을 보낸다.
- 폰 로컬 알림(WorkManager)은 이번 범위에서 뺀다. 같은 로직이 두 벌이 되면 계산이 어긋날 수 있어서다.
- 추매는 지금처럼 **안내만 하고 주문은 넣지 않는다**(147·148). 여윳돈은 계좌 밖의 돈이라는 전제다.

## A. 늦게 돌아도 맞게 (백엔드)
**A1 정기 적립 늦은 실행**
- `market_hours.is_auto_execution_due`는 지정 시각 −4분부터 그날 자정 전까지 참이다.
- 정액 적립(`is_dca_amount_mode`)만 이 창을 쓴다. 매도가 섞일 수 있는 일반 AUTO는 ±4분 창 그대로다.
- 늦은 실행일 때는 포트폴리오 시장이 열려 있어야 계획을 만든다. 창 안의 정시 실행은 예전처럼 장 밖이어도 만들고, leg 기한을 다음 개장으로 미룬다.
- 늦은 창은 하루 종일이므로 게이트 차단·주문 없음으로 끝난 평가도 그날 한 번으로 친다(claim 유지). 그렇지 않으면 차단 알림이 5분마다 반복된다.
- `missed_auto_run_days`는 잡과 같은 tick 조건(`_tick_eligible`)을 쓴다. 적립은 KST 하루가 끝나야 빠짐 여부를 판정한다.
- 알려진 한계: 23:40 KST처럼 자정 직전에 지정한 미국 종목 적립은, 서버가 자정 뒤에 깨면 날짜가 바뀌어 빠짐으로 처리된다.

**A2 적립 빠짐 알림**
- 새 잡 `dca_missed_notice`는 08~21시 매시 20·50분에 돈다. 최근 3일 안에 빠진 날만 알린다. 첫 배포 때 일주일 치가 한꺼번에 가지 않게 하기 위해서다.
- `alert_type`·푸시 `type`은 `DCA_MISSED`이고, 푸시를 누르면 그 포트폴리오의 실행 화면이 열린다.

**A3 추매 알림 보충**
- 당일 잡은 08~21시 매시 10·40분에 돈다. 알림일이 지나도 3일 안이면 당일 안내를 보낸다(`day_slot_run_date`).
- 사전 안내와 예수금 부족 알림은 18~21시에 반복한다. 원래 1~3일 창이 있어 하루 안 반복은 dedup이 막는다.
- 밤에는 보내지 않는다. 기동 직후 실행과 Actions 실행은 잡 함수(`within_kst_hours`)가 시간대로 거른다.
- 기동 3분 뒤 네 잡을 한 번씩 돌린다. 다음 정시를 기다리는 사이 서버가 다시 잠들 수 있어서다.

**A4 실행 주체 2개 대비**
- 추매·빠짐·예수금 부족 알림은 dedup 키를 **발송 전에** `claim_durable`로 선점한다. 두 채널이 모두 실패하면 선점을 푼다.
- ON_REACH는 (규칙, 새 구간) 조합의 해시로 같은 날을 선점한다. 그 뒤의 재발송은 지금처럼 `notified_tiers`가 막는다.
- 계획서 초안의 사용자별 advisory lock은 쓰지 않았다. `summarize_user`가 중간에 commit해 트랜잭션 락이 풀리고, Transaction Pooler에서는 세션 락을 쓸 수 없기 때문이다. 선점 키만으로 충분하다.

## B. 외부 크론으로 깨우기 (기본)
- `backend/scripts/supabase_keepalive_cron.sql`은 `pg_cron`·`pg_net`으로 5분마다 `/health`를 호출한다. 잡 이름은 `growlio-keepalive`이다.
  - 공유 Supabase라 `growlio-` 접두사를 붙였다.
  - **운영에는 사용자가 SQL Editor에서 수동으로 적용한다.** Alembic이 아닌 이유는 확장·cron 잡이 growlio 테이블이 아니고, 로컬 Docker DB에는 pg_cron이 없기 때문이다.
- 대안은 cron-job.org나 UptimeRobot이다(같은 URL).
- Render 무료 시간은 월 750시간이고, 서비스 1개를 24시간 켜면 약 744시간이다. 같은 계정의 다른 무료 서비스와 시간을 나눠 쓴다는 점은 확인이 필요하다.
- 적용 뒤 설정 › 알림의 "서버 자동 점검"이 48시간 동안 중단 0이면 `keep-alive.yml`을 지운다.

## C. GitHub Actions 백업 (알림만, 주문 없음)
- `app/jobs/cli.py`는 `dip-buy-day`·`dip-buy-pre`·`dca-missed`·`dca-shortfall`을 스케줄러 없이 한 번 실행한다. 하트비트는 쓰지 않는다. 쓰면 운영 중단 구간이 가려진다.
- `JOB_RUNNER=actions`의 동작:
  - 자격증명 키와 Supabase 인증 값 없이 뜬다. `FRONTEND_URL`만 요구한다.
  - 시세 조회의 KIS 폴백은 건너뛴다.
  - 그 결과 `KIS_CRED_ENCRYPTION_KEY`를 Actions에 두지 않는다.
- `.github/workflows/alerts-fallback.yml`
  - 08:45·19:15 KST에 돈다. 트리거는 schedule과 수동 실행뿐이다. 그래서 fork PR에는 Secrets가 넘어가지 않는다.
  - Secrets: `DATABASE_URL`·`RESEND_API_KEY`·`EMAIL_FROM`·`FIREBASE_CREDENTIALS_JSON`·(선택) `SENTRY_DSN`
  - Variable: `FRONTEND_URL`
  - `DATABASE_URL`이 없으면 경고만 남기고 끝난다.
- 한계
  - schedule이 수십 분 늦을 수 있다.
  - 60일 동안 저장소 활동이 없으면 GitHub이 자동으로 끈다.
  - AUTO 주문은 백업하지 않는다. 주문은 Render가 깨어 있어야 하므로 B가 기본이다.

## 검증
- 백엔드 전체 테스트: 4449 passed. ruff·format·mypy 통과.
- 프론트 변경 파일: 테스트·eslint·prettier·typecheck 통과.
- 새 테스트
  - `test_market_hours`: 늦은 창.
  - `test_rebalancing_auto_execution`(`TestDcaLateExecution`): 늦은 실행, 장 밖 대기, 비적립 제외, 차단 시 claim 유지.
  - `test_scheduler_health`: 늦은 창 기준 빠짐.
  - `test_dca_missed_notice`
  - `test_dip_buy`: 3일 보충, 선점 경합, 발송 실패 시 해제, ON_REACH 선점, 시간대.
  - `test_dca_cash_shortfall`: 선점 해제, 시간대.
  - `test_jobs_cli`, `test_config`(actions 모드), `test_price_service`(KIS 폴백 생략).
- 마이그레이션 없음.
- 확인 대기(사용자)
  1. Supabase에 keepalive SQL 적용 → 48시간 중단 0 확인 → `keep-alive.yml` 제거.
  2. Actions Secrets·Variable 등록 → `alerts-fallback`을 수동 실행 → Render가 이미 보낸 날은 발송 0건이고 `alert_history`에 중복이 없는지 확인.
  3. 다음 적립일에 정시 또는 늦은 실행 기록, 추매 알림 수신 확인.
