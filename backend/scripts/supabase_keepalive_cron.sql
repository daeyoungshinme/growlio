-- Render 백엔드 깨우기 — Supabase pg_cron + pg_net (plans/163 B). 운영 Supabase SQL Editor에서 사용자가 수동 실행.
--
-- Render 무료 플랜은 15분 동안 요청이 없으면 잠들고, 그동안 스케줄러(정기 적립 자동매수·낙폭 추매 알림 등)도 멈춘다.
-- 5분마다 /health를 호출해 잠들지 않게 한다. 서비스 1개를 24시간 켜 두면 월 약 744시간이라 무료 750시간 안이다
-- (같은 계정의 다른 Render 무료 서비스와 시간을 나눠 쓴다).
--
-- 공유 Supabase(nestlio와 같은 DB)라 잡 이름에 growlio- 접두사를 붙인다. Alembic 마이그레이션이 아니다 — 확장·cron 잡은
-- growlio 테이블이 아니어서 env.py의 include_name 필터 밖이고, 로컬 Docker DB에는 pg_cron이 없다.
--
-- pg_cron을 쓸 수 없으면 cron-job.org(무료, 1~5분 간격)나 UptimeRobot(5분)에 같은 URL을 등록해도 된다.
-- 등록 뒤 설정 › 알림의 "서버 자동 점검"이 48시간 동안 중단 0인지 확인하고 .github/workflows/keep-alive.yml을 지운다.

create extension if not exists pg_cron;
create extension if not exists pg_net;

-- 다시 실행해도 같은 이름이면 덮어쓴다
select cron.schedule(
  'growlio-keepalive',
  '*/5 * * * *',
  $$select net.http_get(
      url := 'https://growlio-w5wc.onrender.com/health',
      timeout_milliseconds := 60000
    )$$
);

-- 확인: 등록된 잡과 최근 실행 결과
-- select jobid, jobname, schedule, active from cron.job where jobname = 'growlio-keepalive';
-- select status, return_message, start_time from cron.job_run_details
--   where jobid = (select jobid from cron.job where jobname = 'growlio-keepalive') order by start_time desc limit 5;
-- select status_code, created from net._http_response order by created desc limit 5;

-- 해제(유료 플랜 전환 등):
-- select cron.unschedule('growlio-keepalive');
