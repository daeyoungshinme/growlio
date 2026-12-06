# 계획182 — 기술부채(181 감사)

## Context

181(#400~#402 머지) 첫 감사. 181이 만든 회귀 1건이 있었다(운영 영향 없음). 머지 뒤 `main` CI는 통과했고, 열린 PR은 없다.

## A. 회귀 — 로컬 개발 화면에 "자동 실행 중단"이 상시 뜸 (181 A1)

- 181부터 `SCHEDULER_SCOPE=broker` 로컬 서버는 하트비트 잡을 돌리지 않는다. 그런데 `scheduler_health_service.state_keys()`는 운영이 아니면 `:development` 키를 읽었다 → 마지막 기록이 갈수록 오래돼 로컬 화면의 자동화 상태 카드에 중단이 계속 늘고, 홈 "지금 할 일"에 `AUTOMATION_PAUSED`가 뜬다
- 환경별 키는 공유 DB를 가리키는 로컬이 **하트비트를 쓸 때** 운영 슬립을 가리지 않게 하려던 것이다. 쓰지 않는 로컬이 운영 기록을 읽어도 그 문제는 다시 생기지 않는다
- **수정**: `reads_production_record()` — 운영이거나 범위가 `all`이 아니면 운영 키를 읽는다. `/settings/automation-health`의 `is_production`(프론트의 "로컬 서버 기록" 안내·예정된 휴식 제외)도 같은 판정
- 테스트: `tests/test_scheduler_health.py` — broker·off면 운영 키, 비운영 all이면 접미사 키, 엔드포인트 broker → 운영 기록 표시

## 감사 결과 문제없음

- 로컬이 AUTO 플랜 생성을 멈춘 영향: `plan_generation`은 DB 스냅샷만 쓰고 증권사를 부르지 않아 운영이 키움 포트폴리오 플랜도 만든다. 실행만 로컬(174 설계)
- 181 B2: `claim_durable`이 선점을 즉시 커밋하므로 이력 커밋 실패 롤백 뒤에도 선점이 남는다
- 181 A3: 커넥션 반납은 변경 전(또는 변경이 있으면 no-op)에만, `FOR UPDATE` 경로는 반납을 끈다
- 181 A4: 토큰 만료(401)는 그전에 `TossTokenExpiredError`로 갈라져 재발급 경로 유지
- 181 A1 동기화 필터: `all`에서 전체 연동 방식 그대로, `broker`는 키움만

## 하지 않는 것

- 로컬 서버 매수 실행의 시장 신호 확정 상태(환경별 키)는 운영과 따로 쌓인다 — 181 이전부터 그랬고, 매분 갱신돼 금방 맞춰진다

## 변경 파일

- 백엔드: `services/scheduler_health_service.py`, `api/v1/settings.py`
- 테스트: `tests/test_scheduler_health.py`

마이그레이션 없음.
