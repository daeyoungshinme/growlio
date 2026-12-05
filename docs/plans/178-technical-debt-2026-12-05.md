# 계획178 — 기술부채(177 감사)

## Context

177(#393 머지) 첫 감사. 177은 "`manual_updated_at`은 사용자가 계좌 금액을 고칠 때만 찍는다"로 고쳤고 그 범위(정기 동기화·보유종목 저장·nestlio 차액 경로 제거, 달러 기준 시각 `min`, `is_manual` 안내)는 코드와 일치했다. 그러나 **계좌 수정 모달이 금액을 고치지 않아도 예수금을 늘 보낸다.** 서버는 "요청에 금액이 있으면" 찍었기 때문에 이름·세제유형·메모만 고친 저장도 금액 수정으로 판정돼 177 A1과 같은 증상(반영 전 추매가 사라져 낙폭 추매 여윳돈 과대)이 남아 있었다. 같은 원인으로 연동 계좌 수정은 모달을 연 시점의 예수금을 다시 써, 그 사이 동기화된 값을 옛 값으로 되돌릴 수 있었다.

TODO/FIXME 없음, 열린 PR 없음.

## A. 실버그 — 계좌 수정이 금액을 안 바꿔도 "금액 수정"으로 처리됨

### A1. 서버: 값이 실제로 바뀔 때만 `manual_updated_at` (`api/v1/assets.py`)

- 이전: `manual_amount`·`deposit_krw`·`deposit_usd`·`real_estate_details` 중 하나라도 요청에 있으면 찍었다
- `StockAccountModal`(수정 시 `deposit_krw`·`deposit_usd`), `BankAccountModal`(+ 달러를 **지금 환율**로 환산한 `manual_amount` — 저장마다 값이 달라짐), 부동산 수정 모달이 모두 늘 보낸다
- 결과: 수기 계좌로 추매 기록 → 잔액은 그대로 둔 채 계좌 이름만 수정 → "반영 전 추매"가 사라져 여윳돈이 추매액만큼 부풀어 사이클 리셋까지 유지. nestlio 부동산 `as_of`도 시세를 안 고친 저장으로 갱신
- **수정**: 수정 전 값을 잡아 두고 `_balance_changed`가 원화·달러 예수금, 부동산 상세가 바뀌었을 때만 찍는다. `manual_amount`는 예수금을 함께 보내지 않는 요청(부동산·옛 클라이언트)에서만 비교 — 예수금과 함께 오면 환율 환산 합계라 노이즈다. 금액은 소수 2자리로 비교(`_money_changed`). `deposit_usd_synced_at`도 같은 비교로 찍는다(plans/132 B4 패턴 유지)
- 부동산 상세는 `model_dump(exclude_none=True)` 결과를 그대로 저장·비교하므로 같은 입력이면 같은 dict다

### A2. 프론트: 수정 모달은 바꾼 예수금만 보낸다

- 연동 계좌도 수정 모달에 예수금 칸이 있어 모달을 연 사이 정기 동기화가 새 예수금을 쓰면 저장이 옛 값으로 되돌렸다. 달러는 `deposit_usd_synced_at`까지 새로 찍혀 옛 달러가 "방금 확정"으로 보였다(환전 계획 보유 달러·여윳돈). 동기화된 `deposit_usd`가 `null`인 계좌는 `0`으로 확정 저장됐다
- **수정**: `useCurrencyInput`이 초기값 대비 `krwChanged`·`usdChanged`를 낸다. `StockAccountModal` 수정은 둘 중 하나라도 바뀌었을 때만 `deposit_krw`·`deposit_usd`를 보내고, `BankAccountModal` 수정은 그때만 원화·달러·`manual_amount`를 함께 보낸다(예수금 없이 `manual_amount`만 있던 옛 계좌는 원화 칸이 `manual_amount`로 채워져 하나만 보내면 나머지가 0으로 계산된다). 생성은 그대로
- 옛 Android 앱은 A1로 기준 시각만 보호된다(덮어쓴 예수금은 다음 동기화가 바로잡는다)

## B. 문서

- README 177 → 머지(#393), 178 행 추가. `docs/remaining-tasks.md` 기준일·완료 줄(175~178)·P1 실기기 확인 항목 추가
- `services/CLAUDE.md` 낙폭 추매 항목, `hooks/CLAUDE.md` `useCurrencyInput` 한 줄
- 머지된 원격 브랜치(`docs/split-claude-md`, `feat/176-dip-buy-reserve-accounts`, `fix/173~177-tech-debt`) 정리는 사용자 실행

## 변경 파일

- 백엔드: `app/api/v1/assets.py`
- 프론트: `hooks/useCurrencyInput.ts`, `components/assets/StockAccountModal.tsx`, `components/assets/BankAccountModal.tsx`
- 테스트: `tests/test_assets_api_extended.py`(`TestManualUpdatedAtOnlyOnBalanceChange` — 같은 예수금 재전송·환율로만 달라진 합계 → 안 찍음, 원화·달러 변경 → 찍음(달러는 `deposit_usd_synced_at`도), 부동산 시세·상세 변경 → 찍음. 기존 같은 예수금 재전송 테스트의 기대값을 "안 찍음"으로), `components.stockAccountModal.credentials.test.tsx`(안 고친 예수금 키 생략·고치면 둘 다 전송), `components.bankAccountModal.test.tsx`(신규)

마이그레이션 없음.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4664 통과
- 프론트 eslint·prettier·tsc(앱·테스트) 통과, vitest 2461 통과
- 수동(남음): 계좌 여윳돈 모드에서 수기 계좌로 추매 기록 → 계좌 이름만 수정 → "반영 전 추매"가 그대로인지. 연동 계좌 수정 모달을 연 채 동기화 → 이름만 저장 → 예수금이 동기화 값 그대로인지
