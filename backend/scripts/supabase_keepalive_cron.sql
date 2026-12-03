-- Render 백엔드 깨우기 — Supabase pg_cron + pg_net (plans/163 B). 운영 Supabase SQL Editor에서 사용자가 수동 실행.
--
-- Render 무료 플랜은 15분 동안 요청이 없으면 잠들고, 그동안 스케줄러(정기 적립 자동매수·낙폭 추매 알림 등)도 멈춘다.
-- 평일 07:20부터 다음 날 01:00까지(KST)만 5분마다 /health를 호출한다(plans/168). 무료 750시간은 워크스페이스의 모든
-- 무료 서비스가 나눠 쓰고, 다 쓰면 전부 다음 달까지 정지된다 — 이 시간대면 growlio가 월 최대 약 410시간을 쓴다.
-- 시간대를 바꾸면 backend scheduler_health_service.AWAKE_*와 frontend constants/serverSchedule.ts도 함께 바꾼다.
--
-- 공유 Supabase(nestlio와 같은 DB)라 잡 이름에 growlio- 접두사를 붙인다. Alembic 마이그레이션이 아니다 — 확장·cron 잡은
-- growlio 테이블이 아니어서 env.py의 include_name 필터 밖이고, 로컬 Docker DB에는 pg_cron이 없다.
--
-- pg_cron을 쓸 수 없으면 cron-job.org(무료, 1~5분 간격)나 UptimeRobot(5분)에 같은 URL을 등록해도 된다.
-- 쉬는 시간에도 cron 실행 자체는 성공으로 남는다(호출만 안 한다). 등록 뒤 운영 화면의 설정 › 알림 "서버 자동 점검"에 새 중단이 생기지 않는지 확인한다.

create extension if not exists pg_cron;
create extension if not exists pg_net;

-- 다시 실행해도 같은 이름이면 덮어쓴다
select cron.schedule(
  'growlio-keepalive',
  '*/5 * * * *',
  $$select net.http_get(
      url := 'https://growlio-w5wc.onrender.com/health',
      timeout_milliseconds := 60000
    )
    from (select now() at time zone 'Asia/Seoul' as kst) t
    where (extract(isodow from kst) <= 5 and kst::time >= time '07:20')
       or (extract(isodow from kst) between 2 and 6 and kst::time < time '01:00')$$
);

-- 확인: 등록된 잡과 최근 실행 결과
-- select jobid, jobname, schedule, active from cron.job where jobname = 'growlio-keepalive';
-- select status, return_message, start_time from cron.job_run_details
--   where jobid = (select jobid from cron.job where jobname = 'growlio-keepalive') order by start_time desc limit 5;
-- select status_code, created from net._http_response order by created desc limit 5;

-- 해제(유료 플랜 전환 등):
-- select cron.unschedule('growlio-keepalive');
