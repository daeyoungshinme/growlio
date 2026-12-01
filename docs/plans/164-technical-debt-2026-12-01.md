# 계획 164 — 기술부채 (163 첫 감사, 2026-12-01)

## Context
직전 작업은 계획 163과 Dependabot 2건이다.
- 계획 163: 정기 적립 늦은 실행, 빠짐 알림, 추매 알림 보충, GitHub Actions 백업(PR #367).
- Dependabot: #365(프론트 12개, minor·patch), #366(백엔드 그룹).

163 diff(`51d21029..336189e6`)를 전부 읽고 잡 → 플랜 생성 → leg 실행 경로를 대조했다. 결과는 실버그 1건, 설계 빈틈 1건, 문구 1건, 문서 드리프트 1건이다. Dependabot 2건은 main CI를 통과했고 minor·patch뿐이라 조치하지 않는다.

## A. 늦은 적립 실행의 시장 조건 (실버그)

근거가 된 코드:
- `rebalancing_auto_execution._process_one_alert`: 늦은 실행에 `_any_portfolio_market_open`(KR **또는** US가 열려 있음)을 요구했다.
- `plan_generation`: 정액 적립 매수 leg 가운데 **US leg만** 다음 미국장 개장까지 기한을 미룬다. KR leg의 기한은 `now + buy_wait_minutes`이다.
- `plan_execution`: 매수 leg를 실행할 때 그 시장이 닫혀 있으면 EXPIRED로 끝낸다(다음 날로 이월하지 않음).

**A1 국내+해외 혼합 포트폴리오의 국내 몫이 조용히 빠짐 (163 회귀)**
- 재현 조건: 지정 시각부터 국내 장 마감까지 서버가 잠들어 있다가, 미국장 시간(23:30 KST 무렵)에 깨어난다.
- 그러면 늦은 실행이 통과해 플랜이 생기고, 국내 매수 leg는 국내 장이 닫혀 있어 EXPIRED로 끝난다.
- `last_triggered_at`이 이미 찍혀 그날은 다시 실행되지 않는다. 그 달 국내 적립이 빠진다.
- `missed_auto_run_days`도 이 날을 "tick이 돈 날"로 판정한다. 그래서 `DCA_MISSED` 알림도 가지 않는다.

**A2 해외 전용 포트폴리오의 늦은 창이 30~90분뿐**
- 해외 leg는 다음 개장까지 기한을 미룰 수 있다. 그런데도 늦은 실행은 미국장이 열려 있을 때만 됐다.
- 그래서 실제로 늦은 실행이 가능한 시간은 미국장 개장부터 KST 자정까지뿐이었다.

**수정**
- `market_hours.late_dca_market_ready(groups, now)` 하나로 늦은 실행 조건을 정한다.
  - 국내(KR) 그룹이 있으면: 국내 장중일 때만 실행한다.
  - 해외만 있으면: 언제든 실행한다. 잡 진입 조건(어느 한 시장이 열려 있음)은 그대로 적용된다.
- 잡(`_late_dca_market_ready`)과 `scheduler_health_service._tick_eligible`이 이 함수를 같이 쓴다.
- 지정 시각 ±4분 창 안의 실행과, 시각 미지정 알림의 규칙(`_any_portfolio_market_open`)은 바꾸지 않는다.
- `_any_portfolio_market_open`은 `portfolio_market_groups`를 쓰도록 정리해 중복 코드를 없앴다.
- 혼합 포트폴리오가 국내 장 내내 잠들었다면, 이제 그날은 빠짐으로 판정되어 알림이 간다. 국내 몫만 만료되는 일은 없어진다.

## B. 지난 알림일 보충 안내 문구
- 163 A3 보충으로 알림일이 지난 뒤(`run_date < today`)에도 당일 안내를 보낸다.
- 그런데 푸시 제목이 "오늘 추매 N원"이고 메일 제목도 "오늘 추매할 금액이에요"였다.
- 수정:
  - 푸시 제목: `{알림일} 추매일 지남 · 지금 추매 N원`
  - 메일 제목: "알림일이 지났어요 — 지금 추매할 금액이에요"(`dip_buy_template(is_catchup=True)`)
  - phase 값과 dedup 키는 그대로 둔다.

## C. 문서
- `docs/remaining-tasks.md` P2 "Actions 백업 알림 설정": Secrets·Variable 등록과 수동 실행 성공(2026-12-01, run 46556313755)을 반영했다. 남은 일은 중복 발송이 없는지 확인하는 것뿐이다.
- `backend/CLAUDE.md` "스케줄러 실행 제약"의 늦은 실행 줄을 고쳤다.

## 기록만 (조치 없음)
- Actions 러너에서 Supabase까지 왕복이 400~560ms라 `slow_query` 경고가 많이 찍힌다. 소음이다.
- 국내 전용 포트폴리오에 국내 장 밖 시각(예: 16:00)을 지정하면 AUTO가 한 번도 돌지 않는다. 빠짐으로도 잡히지 않는다. 163 이전부터 그랬다. 필요하면 UI 경고로 다룬다.

## 검증
- 새 테스트:
  - `test_market_hours` `TestLateDcaMarketReady`
  - `test_scheduler_health`: 혼합 포트폴리오 빠짐, 해외 전용 낮 늦은 실행. 둘 다 수정 전 코드에서는 실패하는 것을 확인했다.
  - `test_rebalancing_auto_execution` `TestDcaLateExecution`: 창 안 실행은 장 밖이어도 생성, 그룹별 판정.
  - `test_dip_buy`: 보충 문구(푸시·메일).
- ruff·format·mypy 통과. 백엔드 전체 테스트와 커버리지는 PR 본문에 적는다.
- 마이그레이션 없음.
- 운영 확인(사용자): 혼합 포트폴리오가 있으면, 다음 적립일에 국내 leg가 EXPIRED 없이 체결됐는지 본다(P2 "늦은 실행 실동작"에 포함).
