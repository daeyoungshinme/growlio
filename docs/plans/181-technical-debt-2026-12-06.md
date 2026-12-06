# 계획181 — 기술부채(전체 재점검: 로컬 스케줄러·적립 회차·환율·증권사 오류 경로)

## Context

180 재감사가 결함 0건이었고 그 뒤 코드 변경은 #399(KIS 배당 조회 도달 불가 분기 정리)뿐이라, 직전 계획 감사 대신 넓은 축으로 다시 봤다: 증권사 공통 헬퍼와 호출부의 오류 계약, 178~180에서 반복된 "외부 조회·커밋 순서" 잔존, 스케줄 잡의 재시도·중복, 커버리지, 의존성, 문서 드리프트.

측정: 백엔드 커버리지 94%, 무시간대 `date.today()`류 0건, TODO·noqa 0건, 의존성은 패치 수준만 밀림(메이저는 기존 결정대로 보류), `npm audit` 0건, CLAUDE.md 목록 드리프트 0건.

## A. 실버그

### A1. 로컬 서버가 운영 DB에서 알림·리포트 잡을 전부 돌려 중복 발송
- `main.py`가 환경 구분 없이 `init_scheduler()`. 로컬 `.env`는 `APP_ENV=development` + 공유 Supabase + Resend 키. 선점 키는 `cache_keys._env_prefix()`(`development:`/`production:`)로 갈려 `claim_durable`이 두 서버 사이에서 작동하지 않는다 → 로컬 서버(키움 실행용·개발용)가 켜진 동안 낙폭 추매·적립 부족·목표 달성·월간 리포트 등이 두 번 갈 수 있다. 하트비트도 환경별 키라 로컬은 자기 공백으로 빠진 적립을 판정할 수 있다
- **수정**(사용자 결정: 역할 제한): `SCHEDULER_SCOPE=all|broker|off`. `broker`는 `scheduler.BROKER_SCOPE_JOB_IDS`(계좌 동기화 3종·매수 leg 실행·환전 대기 재확인·캐시 청소·KOSDAQ 목록·예열)만 등록하고, 정기 동기화도 운영이 부르지 않는 연동 방식(`broker_api_gate.LOCAL_ONLY_DATA_SOURCES` — 키움)만. leg 실행·만료는 leg 행 잠금으로 이미 한 서버만 처리한다
- 사용자 작업: 로컬 `backend/.env`에 `SCHEDULER_SCOPE=broker`

### A2. 정기 적립이 "동기화 오래됨"에 막히면 그달 회차가 빠짐
- 정액 적립은 하루 선점(`once_per_day`)인데 해제 목록에 `SnapshotTooStale`이 없어, 안내를 보고 동기화해도 그날 재평가가 없고 다음 날은 지정일이 아니다. 실행된 것으로 보여 `DCA_MISSED`에도 안 잡힌다
- **수정**: 해제 목록에 추가. 안내는 이미 하루 1회 dedup, 스냅샷 나이 검사는 분석 전이라 5분 재평가 비용은 작다

### A3. 낙폭 추매 사이클 기준액·완료 금액이 폴백 환율(1300)로 저장
- 계좌 여윳돈의 달러를 `get_live_or_cached_usd_krw`로 환산하고 실값 여부를 안 본 채 `cycle_base_krw`·완료 금액을 커밋. 기준액은 설정이 바뀔 때만 다시 잡아 재저장으로 복구되지 않는다(180과 같은 구조)
- **수정**: 저장 경로(`_current_reserve`·`mark_completed`)는 `live_usd_rate_for_stored_reserve` — 고른 계좌에 달러가 있으면 `require_live_usd_krw`(없으면 503, 커밋 전이라 무변경). `FOR UPDATE`를 쥔 뒤에는 커넥션을 반납하지 않는다(커밋하면 잠금이 풀린다). 조회 경로(카드·알림)는 폴백 그대로

### A4. 토스 달러 매수가능금액 HTTP 오류가 동기화 전체를 실패시킴
- `_get_buying_power`가 `TossApiError`만 잡는데 `broker_request`는 4xx/5xx를 `httpx.HTTPStatusError`(rate limit 소진은 `MaxRetriesExceededError`)로 던진다. 테스트가 `TossApiError`로 mock해서 못 잡았다
- **수정**: 세 예외 모두 달러는 None(기존 값 유지), 원화는 그대로 실패. 테스트는 실제 `broker_request`를 거치는 httpx MockTransport로

## B. 중간 위험

- **B1** 수기 종목 저장이 포지션 DELETE 뒤 실환율을 기다림 → 지우기 전에 조회(`release_read_connection` 후)
- **B2** 낙폭 추매·적립 부족·놓친 적립 알림: 발송 성공 뒤 이력 커밋이 실패하면 선점을 풀어 30분 뒤 재발송 → `dispatch_dual_channel_alert(commit=False)` + `_dispatch.commit_after_send`(실패는 롤백·보고만)
- **B3 하지 않음**: 키움 주문 `return_code` 재검사는 156 D에서 방어 코드로 유지(테스트로 고정), 토스 provider의 `status_code == 403`은 토큰 발급(`toss/auth._request_token`)이 채워 실제로 닿고, KIS 주문 `rt_cd` 분기는 `rt_cd` 없는 200에서 닿는다
- **B4** 토스·메리츠·키움 토큰 발급 응답 해석 테스트(`tests/test_broker_token_issue.py` — 오류 봉투·만료 기본값·키움 KST `expires_dt`)

## C. 문서

- README 상태 갱신(147~152·163·165~169 머지·적용 반영, 162/163 순서), remaining-tasks 갱신, CLAUDE.md 실측 반영·`SCHEDULER_SCOPE`·plans 이력 참조 제거, eslint-disable 사유

## 하지 않는 것

- 메리츠 토큰 만료 직전 재발급·잔량/빈 문자열 파싱, 키움 rate limit이 200으로 오는지, KIS 기간손익 연속키, 키움 신형 영숫자 종목코드: 실응답 확인 전 → remaining-tasks P1
- 환전 대기 진입 알림 재발송·AUTO 매도 승인 링크 재발급: 앱의 "지금 할 일"·인증 승인 경로가 대체
- 전술 저장 중 외부 조회·잡의 순차 커넥션 보유: 동시 1개, 실패를 삼켜 최종 상태 정상

## 변경 파일

- 백엔드: `core/config.py`, `scheduler.py`, `main.py`, `jobs/asset_sync.py`, `services/accounts/broker_api_gate.py`, `jobs/rebalancing_auto_execution.py`, `services/dip_buy_reserve.py`, `services/dip_buy_service.py`, `toss/balance.py`, `api/v1/positions.py`, `services/alerts/_dispatch.py`, `jobs/dca_dip_buy_notice.py`·`dca_cash_shortfall.py`·`dca_missed_notice.py`, `.env.example`
- 테스트: `test_scheduler.py`, `test_rebalancing_auto_execution.py`, `test_dip_buy_reserve.py`, `test_toss_balance.py`, `test_positions_api.py`, `test_dca_missed_notice.py`, `test_broker_token_issue.py`(신규)

마이그레이션 없음.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4707 통과, 커버리지 94.21%
- 새 토스 테스트는 수정 전 코드에서 실패 확인
- 남은 확인(사용자): 로컬 `SCHEDULER_SCOPE=broker`로 기동 → 로그 `scheduler_started scope=broker jobs=8`
