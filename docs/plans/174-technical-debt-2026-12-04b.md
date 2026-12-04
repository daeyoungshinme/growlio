# 계획 174 — 기술부채 점검 (#389 머지 후 첫 감사)

## Context
계획 173(#389)은 운영 서버(Render, `KIWOOM_SYNC_ENABLED=false`)가 키움 API를 전혀 부르지 않게 막고, 키움 AUTO 매수 leg는 같은 DB로 스케줄러를 돌리는 로컬 PC 서버가 실행하게 했다. 이번 감사는 그 변경이 새로 만든 막힌 경로와 놓친 호출부를 본다.

## 발견

### A. 운영에서 키움 승인이 막다른 길 (중, 실버그)
- **A1 메일 매도 승인**: 173은 운영에서 키움 leg를 즉시 승인하면 선점 전에 409("로컬 PC에서 승인")를 돌려준다. 그런데 매도 승인 링크는 이메일에서 열리고 이메일 링크의 API는 운영(Vercel → Render)으로만 간다. 로컬 PC 앱이 없는 사용자에겐 **키움 매도 승인 방법이 아예 없고**, 기한이 지나면 만료된다. 앱의 "지금 매수 실행"도 같다.
- **A2 환전 대기 "다시 매수"**: `retry_fx_waiting_leg`가 키움 leg에서도 달러 예수금을 조회해 운영에서 8050 → 실패 응답·Sentry. 173은 30분 재확인 잡만 건너뛰게 했다.

**사용자 결정(2026-12-04)**: 운영은 승인만 기록하고 로컬 서버가 실행한다.

- leg 상태 `APPROVED` 추가(문자열 컬럼, DB 제약 없음 → 마이그레이션 없음). 운영의 즉시 승인은 선점하지 않고 `PENDING → APPROVED`(`decided_by`·`decided_at` 기록, 이력 "로컬 PC 서버 실행 대기")만 하고, 응답은 `SCHEDULED` + 안내 문구.
- 로컬 서버의 1분 매수 잡이 `execute_approved_legs`로 `APPROVED` leg를 집어 장중에 실행한다(선점 `token_consumed_at` → `_execute_leg` → 실행 메일). 장이 닫혔으면 매도는 기한 전까지 기다리고, 그 외는 `EXPIRED` + 만료 푸시("PC가 켜져 있었는지 확인해 주세요"). 운영도 같은 잡을 돌리지만 paused라 건너뛴다(만료 처리만 공유).
- `APPROVED`는 대기 중 상태로 센다(`OPEN_LEG_STATUSES`·`_OPEN_BUY_STATUSES`), 매도 거부·실행 결과 유실 마감 잡도 `APPROVED`를 포함한다.
- 환전 대기 "다시 매수"는 키움 leg면 달러를 조회하지 않고 바로 매수로 돌린다(재개 시각 = 미국장 열려 있으면 지금, 아니면 다음 개장). 결과 `LOCAL` → 응답 `SCHEDULED`.
- 프론트: 상태 라벨 "승인됨 · 로컬 실행 대기", 메일 확인 페이지 사유 `APPROVED` 안내, 이력 탭은 `APPROVED`도 30초 폴링·대기 중으로 보고 `SCHEDULED` 응답을 성공 토스트로.

### B. 실시간 예수금 덮어쓰기가 실패·건너뛴 계좌를 0원으로 (소, 실버그)
`useAnalysisState.fetchLiveDepositKrw`는 실시간 예수금 합계로 백엔드 총 예수금을 **통째로 바꾼다**. 계좌별 조회가 실패하면(운영의 키움 409 포함) 그 계좌 예수금이 합계에서 빠져 분석 현금이 줄어든다. → 실패·paused 계좌는 동기화된 `deposit_krw`로 채우고, paused 계좌는 아예 조회하지 않는다.

## 하지 않는 것
- 로컬 PC가 꺼진 날의 대안 실행 경로(고정 IP 프록시): 사용자 보류 결정 유지.
- `APPROVED` leg를 앱에서 되돌리는 취소 버튼: 매수 취소는 `PENDING`만 허용하는 기존 규칙 유지(기한 만료가 안전장치).

## 검증
```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov=app
cd D:/project/growlio/frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test
```
- 실계좌 주문 없음 — 승인 기록·로컬 실행·만료는 mock으로만 검증.
- 배포 뒤 확인(사용자): 운영에서 키움 매도 승인 메일을 승인 → 로컬 서버가 장중 실행하는지.

## 결과
- 백엔드 4,620 passed(커버리지 94%), 프론트 테스트 추가(승인 기록 응답·확인 페이지 사유·예수금 대체).
