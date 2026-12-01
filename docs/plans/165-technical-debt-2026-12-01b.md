# 계획 165 — 기술부채 (164 첫 감사, 2026-12-01)

## Context
직전 작업은 계획 164(PR #368, 늦은 적립 시장 조건)와 Dependabot 3건(#364 vitest, #365 프론트 12개, #366 백엔드)이다.

164 diff(`6ddbc7f0..8be0c8d3`)를 다 읽었다. 그다음 세 경로를 대조했다.
- 플랜 생성: `plan_generation`
- leg 실행·만료: `plan_execution._run_due_buy_leg`
- 잡 진입 조건: `run_rebalancing_auto_execution`

Dependabot 3건은 main CI를 통과했다. #365의 Capacitor 8.6.3은 `package.json` 변경이라 CI android `assembleDebug`가 실제로 돌아 성공했다(run 46554364160). 그래서 조치하지 않는다.

## A. 정액 적립 매수 leg — 장 밖이면 다음 개장까지 대기 (164 회귀)

**문제**
- 대상: 국내+해외 혼합 정기 적립(정액)이고, 실행 시각이 국내 장 마감 뒤·미국장 개장 전(예: 18:00~22:30)인 경우.
- 163에서는 미국장이 열릴 때 늦은 실행이 돌았다. 국내 몫은 만료됐지만 해외 몫은 샀다.
- 164부터는 늦은 실행이 국내 장중만 기다렸다(`late_dca_market_ready`). 그래서 그날 아무것도 사지 않았다.
- 그 시각 이후 조건을 만족하는 tick이 없으니 `missed_auto_run_days`에도 잡히지 않았다. 빠짐 알림도 가지 않았다.
- 국내 전용 포트폴리오에 장 밖 시각(예: 16:00)을 정한 경우도 같았다. 164에서는 "기록만"으로 남겼다.
- 원인: 정액 적립 매수 leg 가운데 US leg만 다음 개장까지 기한을 미뤘다. KR leg의 기한은 `now + buy_wait_minutes`라서 장 밖에 만들면 그대로 만료됐다.

**결정(사용자, 2026-12-01)**: KR leg도 다음 국내 개장까지 기다린다.

**수정**
- A1 `market_hours.next_korean_market_open` 추가
  - 오늘 개장 전이면 오늘 개장 시각, 장중·장 후면 다음 거래일 개장 시각을 돌려준다.
  - 휴장일은 건너뛴다.
  - 지연 개장(연초 첫 거래일·수능일 10:00)은 `krx_session_hours`로 반영한다.
- A2 `plan_generation` — 정액 적립(`is_dca_amount_mode`)은 KR·US 같은 규칙을 쓴다.
  - 그 시장이 닫혀 있으면 기한 = 다음 개장 + 대기.
  - 열려 있어도 `지금 + 대기`가 오늘 마감 뒤면 기한 = 다음 개장 + 대기. 15:25에 만든 KR leg처럼 실행 시점에 만료되는 것을 막는다.
  - 일반 AUTO는 그대로다. 닫힌 시장 leg는 만료되고 알림이 간다.
- A3 늦은 실행의 시장 조건 제거
  - `late_dca_market_ready`와 잡의 `_late_dca_market_ready`를 지웠다.
  - `_tick_eligible`도 늦은 적립이면 시장 조건 없이 평가된 tick으로 센다.
  - 이제 혼합 포트폴리오가 국내 장 내내 잠들었다가 미국장 시간에 깨면:
    - 늦은 실행이 돈다.
    - US 몫은 바로 사고, KR 몫은 다음 날 아침 개장 + 대기 뒤에 산다.
    - 빠짐으로 세지 않는다.

## B. 화면 문구
- `AlertQuickDcaSection`: 실행 시각 안내에 한 문장을 더했다. "그 시각에 닫혀 있는 시장의 몫은 다음 개장 때 체결돼요(예: 저녁 시각이면 국내 몫은 다음 날 아침)."
- `AlertAutoModeSection`: 정액 적립 프리셋이면 같은 문구를 보여 준다. 일반 AUTO는 기존 문구 그대로다("닫힌 시장의 매수는 만료").

## C. 문서
- README: 164행을 "처리"로 바꾸고 165행을 추가했다.
- `docs/remaining-tasks.md`: 완료 줄과 P2 "늦은 실행 실동작" 확인 항목을 갱신했다.
- `backend/CLAUDE.md`: "스케줄러 실행 제약"과 `plan_generation` 항목을 갱신했다.

## 기록만 (조치 없음)
- 국내 전용 포트폴리오에 장 마감 뒤 시각을 정했고 그날 미국이 휴장이면:
  - 잡 진입 조건(어느 한 시장이 열려 있음)이 그날 밤에 한 번도 맞지 않는다.
  - 그래서 실행되지 않고, 빠짐으로도 잡히지 않는다.
  - 연 몇 번뿐인 경계라 남긴다.
- 밤사이 PENDING으로 남는 KR leg:
  - 대기 플랜 화면에서 취소할 수 있다.
  - 수량은 생성 시점 시세로 정해진다. 체결 때 `_order_quantity_guard`가 예산 안으로 맞춘다.
  - US 연기와 같은 성질이다.

## 검증
- 새 테스트
  - `test_market_hours` `TestNextKoreanMarketOpen`: 장 전·장중·장 후·주말·한글날·수능일·연말→연초 지연 개장.
  - `test_dca_fixed_amount` `TestDcaPlanGeneration`:
    - KR 장 밖 → 다음 국내 개장.
    - 대기 중 마감 → 다음 개장(KR·US).
    - 일반 AUTO는 그대로.
  - `test_rebalancing_auto_execution` `TestDcaLateExecution`: 정액 적립은 포트폴리오 시장이 닫혀도 생성(창 안·늦은 실행 둘 다). 시각 미지정 알림은 그대로 대기.
  - `test_scheduler_health`: 국내 몫이 있어도 미국장 tick이 있으면 빠짐이 아님. 자정까지 잤으면 빠짐.
- 수정 전 코드에서 확인: 새 기한·개장 테스트와 빠짐 판정 테스트가 실패한다.
- `test_dca_missed_notice`의 "하루 종일 잠" 구간을 자정까지로 늘렸다. 늦은 실행이 밤 미국장 tick에도 돌기 때문이다.
- 백엔드: ruff·format·mypy 통과. 전체 4,466 passed, 커버리지 94%.
- 프론트: lint·format·typecheck 통과. vitest 2,385 passed.
- 마이그레이션 없음.
- 운영 확인(사용자, P2): 다음 적립일에, 장 밖에 만들어진 국내 leg가 다음 국내 개장 + 대기 뒤 체결됐는지 본다.
