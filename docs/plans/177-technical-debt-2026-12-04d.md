# 계획177 — 기술부채(175·176 감사)

## Context

175(APPROVED 매수 대기·실시간 재분석 delta)와 176(낙폭 추매 여윳돈을 계좌 잔액에서 계산) 머지 후 첫 감사. 175는 결함을 찾지 못했다. 176은 **"잔액 기준 시각(`as_of`)보다 늦은 추매만 여윳돈에서 뺀다"는 핵심 장치가, 기준 시각이 잘못 찍히는 경로 때문에 무너져 여윳돈이 실제보다 크게 나오는** 실버그 2건과 그로 인한 화면 문제 1건이 있었다. 여윳돈이 실제보다 크면 이미 쓴 돈으로 또 추매하라는 안내가 나간다.

## A. 실버그 — 계좌 여윳돈 과대 (176)

### A1. 수기 계좌 기준 시각이 현금을 고치지 않은 경로에서도 찍힘

- `dip_buy_reserve._as_of`는 수기 계좌 기준 시각으로 `manual_updated_at`을 쓰는데, 이 값은 사용자가 잔액을 고칠 때 말고도 찍혔다
  - `providers/manual_provider.py` — **정기 잡(15:30·18:00 `asset_sync`)이 수기 계좌도 동기화**하고, 보유종목이 있으면 시세 재평가 때마다
  - `api/v1/positions.py` 보유종목 저장·현재가 갱신 — 현금은 그대로
  - `api/v1/external.py` nestlio 입출금 — 잔액을 차액만큼만 옮긴다(추매 지출은 반영 안 됨)
- `manual_updated_at`이 없는(만든 뒤 한 번도 안 고친) 계좌는 **최신 스냅샷 `created_at`**(매일 새로 생김)으로 대체 — 176 계획서가 금지한 바로 그 값
- 결과: 수기 계좌로 추매를 기록하면 그날 저녁 동기화에서 "반영 전 추매"가 사라지는데 예수금은 그대로 → 여윳돈이 추매액만큼 부풀어 사이클 리셋까지 유지
- **수정**: 위 4곳의 `manual_updated_at` 기록 제거. 의미를 "사용자가 금액·예수금·부동산 정보를 고친 시각(계좌 수정 PUT만)"으로 고정하고 `models/asset.py` 주석에 적음. 다른 독자는 nestlio 부동산 `as_of`뿐인데 부동산은 보유종목·nestlio 차액 경로를 타지 않아 영향 없음(프론트는 타입에만 있고 표시 안 함). `_as_of` 대체값은 `account.created_at`. **마이그레이션 없음**
- 알려진 한계: nestlio가 관리하는 은행 계좌는 차액 반영이 확정이 아니므로 사용자가 잔액을 고치거나 사이클이 리셋될 때까지 "반영 전 추매"가 남는다(과소 쪽 — 안전). A3 안내로 보이게 함

### A2. 브로커 계좌 달러 예수금이 옛 값인데 기준 시각은 새로 찍힘

- 브로커 `as_of = last_synced_at`. 해외 잔고 조회가 실패하면 `deposit_usd`·`deposit_usd_synced_at`은 그대로인데 `last_synced_at`만 새로 찍힌다(`accounts/asset_service.py`). 추매 대상이 QQQ·SPY라 달러로 산 추매가 흔하다 → 옛(매수 전) 달러 + "반영 전 추매" 소멸로 과대
- **수정**: 여윳돈에 달러를 넣은 계좌(여행 달러 차감 후 > 0)는 `as_of = min(last_synced_at, deposit_usd_synced_at)`, `deposit_usd_synced_at`이 없으면 `None`(모두 반영 전, 보수적). 달러 0인 계좌는 `last_synced_at` 그대로

### A3. "잔액이 오래됐어요"가 수기 계좌에 상시 뜸

- `DipBuyCard`가 모든 계좌에 3일 기준으로 "계좌관리에서 동기화"를 안내했는데 수기 계좌는 동기화가 없고, A1 뒤엔 `as_of`가 마지막 수정 시각이라 거의 늘 3일을 넘는다
- **수정**: 응답 계좌에 `is_manual`(176 계획서에 있던 `source` 필드가 구현에서 빠진 것) 추가. 오래됨 안내는 연동 계좌만, 수기 계좌가 있고 `pending_spent_krw > 0`이면 "추매한 금액을 계좌관리에서 수기 계좌 잔액에 반영하면 여윳돈이 맞춰져요"

## B. 운영 확인 (코드 아님)

- **`db3` 마이그레이션 적용 여부** — 176은 머지됐고 Render는 CI 통과 시 자동 배포된다. 미적용이면 `dip_buy_settings` 새 컬럼이 없어 `GET /invest/dip-buy`와 추매 알림 잡이 깨진다. 확인 후 미적용이면 `cd backend && uv run python scripts/bootstrap_alembic.py && uv run alembic upgrade head`(`MIGRATION_DATABASE_URL`=운영)
- 175 B의 `deposit_krw_override`는 옛 Android 앱 호환으로 유지

## 변경 파일

- 백엔드: `providers/manual_provider.py`, `api/v1/positions.py`, `api/v1/external.py`, `models/asset.py`(주석), `services/dip_buy_reserve.py`, `schemas/dip_buy.py`
- 프론트: `api/dipBuy.ts`, `components/invest/DipBuyCard.tsx`
- 테스트: `test_dip_buy_reserve.py`(수기 미수정 계좌 → 계좌 생성 시각, 달러 미확정 → 반영 전 유지·없으면 None, 달러 0 → `last_synced_at`, `is_manual` 직렬화), `test_manual_provider.py`·`test_positions_api.py`·`test_external_api.py`(`manual_updated_at` 안 찍음), `test_assets_api_extended.py`(계좌 수정은 찍음), `components.dipBuyCard.test.tsx`(수기 계좌 안내)

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4659 통과
- 프론트 tsc(앱·테스트)·eslint·prettier 통과, vitest 2457 통과
- 수동(남음): 계좌 여윳돈 모드에서 수기 증권 계좌로 추매 기록 → 현재가 갱신(또는 수기 계좌 동기화) 뒤에도 "반영 전 추매"가 남는지, 계좌관리에서 예수금을 고치면 사라지고 여윳돈이 한 번만 줄었는지
