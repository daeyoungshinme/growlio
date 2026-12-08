# 계획 208 — 계좌별 직접 매수/매도 주문

## Context

증권사 주문은 지금 리밸런싱 탭의 "리밸런싱 실행"(`POST /rebalancing/portfolios/{portfolio_id}/execute`)으로만 낼 수 있다. 그래서 포트폴리오 없이 특정 계좌에서 종목 하나를 사고팔 수 없다.

다만 주문 엔진은 이미 이 용도를 지원한다. `execute_rebalancing`(`backend/app/services/rebalancing/execution_service.py`)은 `portfolio_id=None`, 임의의 종목·수량·계좌를 받는다. `RebalancingExecution.portfolio_id`도 nullable이다. 계좌별로 증권사를 나누고, 실시간 잔고로 매도 수량을 줄이고, 예수금으로 매수 수량을 줄이고, 운영 서버에서는 키움 주문을 409로 막는다. 이 처리들이 모두 이 함수 안에 있다.

막혀 있는 건 두 가지다.
1. API가 포트폴리오를 필수로 받는다.
2. 주문 UI가 리밸런싱 탭에만 있다.

**목표**: 자산 › 투자현황에서 계좌를 고른 뒤 보유 종목 행의 매수·매도 버튼, 또는 새 종목 검색 매수로 바로 주문한다.

사용자가 정한 범위:
- 진입 위치: 투자현황 보유종목 행
- 신규 종목 검색 매수: 포함
- 주문 방식: 시장가+지정가 (해외는 지정가가 기본값)

**마이그레이션 없음.**

## 백엔드

### 1. 새 엔드포인트 `POST /api/v1/orders/direct`
- 파일: `backend/app/api/v1/direct_order.py` (신규 라우터), `main`/라우터 등록, `backend/app/api/CLAUDE.md` 라우터 목록 갱신.
- `frontend/vercel.json` rewrites 확인: 이미 `/api/*` 전체를 넘기면 변경 없음.
- 요청 스키마 `DirectOrderRequest`는 `backend/app/schemas/rebalancing/execution.py`에 둔다(또는 `schemas/order.py`).
  - `account_id: uuid.UUID` (필수)
  - `order: ExecutionOrderItem` 단건. 기존 스키마를 재사용하고 `account_id`는 서버가 body 값으로 덮어쓴다.
  - `idempotency_key: str`
- 흐름은 `execute_portfolio_rebalancing`(`rebalancing_execution.py:102`)과 같다.
  - `get_owned_account`로 소유를 확인한다.
  - 계좌가 `ORDER_EXECUTABLE_ASSET_TYPES`가 아니면 400을 낸다(토스·수기 계좌).
  - `claim_durable(rebalancing_execute_claim_key(...))`로 중복을 막는다.
  - `execute_rebalancing(..., portfolio_id=None, triggered_by="DIRECT", strategy="FULL")`을 부르고 `list[ExecutionResult]`를 그대로 돌려준다.
- `triggered_by="DIRECT"`(String(20)에 들어감)를 새로 둔다. 실행 이력에서 리밸런싱 수동 실행과 구분하려는 것이다.
  - 이 값을 가정하는 곳(`== "MANUAL"` 분기, `_RECENT_ORDER` 게이트, 이력 필터, 사용 계측)을 grep해서 DIRECT도 "수동 주문"으로 취급되는지 확인한다.
  - 특히 `needs_sync_after_order`는 DIRECT 주문 뒤에도 동기화를 요구해야 한다.
- rate limit은 `5/minute`로 한다. 단건이라 리밸런싱 2/분보다 여유를 둔다.
- 서버 검증:
  - `quantity >= 1`
  - SELL은 보유 종목만 허용한다. 실행기가 실시간 잔고로 줄이므로 0주면 SKIPPED가 된다.
  - LIMIT이면 `limit_price` 필수다.

### 2. 장 시간 확인
- 리밸런싱 수동 `/execute`는 장 시간을 확인하지 않는다(현 동작 유지).
- 단건 주문 화면에서는 `is_korean_market_open`/`is_us_market_open`(`utils/market_hours.py`) 결과를 응답 전에 경고로만 보여 준다.
  - 백엔드는 막지 않는다. 장 밖 예약 접수 처리는 증권사에 맡긴다.
  - 프론트는 계좌 정보 API의 장 상태(없으면 `GET /orders/market-status` 경량 엔드포인트 추가)로 모달 상단에 "장 마감 — 증권사 처리 방식에 따름" 안내를 띄운다.

### 3. 테스트 (`backend/tests/`)
- 소유하지 않은 계좌 → 404
- 주문 불가 계좌(토스·MANUAL) → 400
- idempotency 중복 → 409
- 키움 계좌 + `KIWOOM_SYNC_ENABLED=false` → 409(기존 게이트가 그대로 동작하는지)
- 정상 호출 시 `execute_rebalancing`에 `portfolio_id=None`, `triggered_by="DIRECT"`, `account_id` 강제가 전달되는지
- 이력 저장 행의 `portfolio_id IS NULL`
- patch 경로는 실제 서브모듈 경로를 쓴다(`services/rebalancing/CLAUDE.md`).

## 프론트엔드

### 4. API·훅
- `frontend/src/api/orders.ts`(신규): `placeDirectOrder(body)`
- `frontend/src/hooks/useDirectOrder.ts`(신규): mutation. `hooks/CLAUDE.md` 목록에 추가한다.
  - idempotency key는 `randomId()`로 만든다. 409는 "이미 접수됨"으로 표시하고 키를 유지한다. 그 밖의 4xx는 키를 새로 만든다. `hooks/rebalancingExecution/index.ts`의 `handleExecute` 패턴을 따른다.
  - 성공하면 `invalidateRebalancingHistoryData`를 부르고, 보유·예수금을 바로 반영하도록 그 계좌 동기화를 안내한다(자동 동기화 버튼 또는 토스트 액션).

### 5. 주문 모달 `components/assets/order/DirectOrderModal.tsx`(신규)
- 입력:
  - 매수/매도 토글
  - 종목: 보유 행에서 열면 고정, 신규 매수는 `useStockSearch`(`hooks/useStockSearch.ts`) 재사용
  - 수량
  - 시장가/지정가
  - 지정가 입력: `RebalancingPriceInput` 재사용 가능성 확인. 국내는 원 정수, 해외는 USD. 해외는 LIMIT이 기본값이고 현재가로 미리 채운다.
- 표시:
  - 현재가
  - 예상 금액(해외는 KRW 환산 병기)
  - 매도 시 보유 수량과 "전량" 버튼
  - 모의/실계좌 배지: `uses_mock_trading`과 같은 기준이어야 한다. `is_mock_mode`를 그대로 쓰지 말고 백엔드 판정값이나 기존 유틸을 쓴다.
- 실주문이라 `ConfirmModal`로 한 번 더 확인한다(`components/CLAUDE.md` 규칙).
- 결과는 `OrderResultList`(+`OrderCancelAction`)를 재사용해 SUCCESS/FAILED/SKIPPED와 사유, 미체결 취소를 보여 준다.

### 6. 진입점
- `components/assets/StockHoldingsTable.tsx` → `StockHoldingsDesktopTable.tsx`, `stockHoldings/StockHoldingMobileCard.tsx`
  - 계좌가 선택돼 있고 `isOrderExecutableAccount(assetType)`일 때만 행에 "매수"·"매도" 버튼을 보인다.
  - 전체 계좌 보기에서는 버튼을 숨긴다. 어느 계좌 주문인지 모호하기 때문이다.
  - 표가 `memo`라 콜백은 `useCallback`으로 안정화한다(PortfolioPage.tsx:189 주석).
- `pages/PortfolioPage.tsx`: 선택 계좌 헤더(동기화 버튼 옆)에 "종목 매수" 버튼과 모달 상태를 둔다.
- 해외 종목 행: 그룹/합산 행(여러 계좌 합)이 아닌 단일 계좌 보유일 때만 버튼을 보인다.

### 7. 테스트 (`frontend/src/__tests__/`)
- 모달: 매도 수량 상한, LIMIT 필수 가격, 해외 기본 LIMIT, 확인 모달을 거쳐야 호출되는지
- 훅: 409 시 키 유지, 4xx 시 키 재생성
- 표: 계좌 미선택·주문 불가 계좌에서 버튼이 숨겨지는지

## 문서
- `docs/plans/208-direct-account-order-2026-12-08.md`(이 계획서), `docs/plans/README.md` 인덱스에 추가
- 하위 CLAUDE.md 목록 갱신: api 라우터, hooks, components

## 함정 (구현 시 확인)
- 운영 서버는 키움 주문을 409로 막는다. 키움 계좌 버튼은 보이되 409 문구(`BROKER_ORDER_PAUSED_MESSAGE`)를 그대로 보여 준다. 숨기지 않는다.
- 메리츠 `warn_cls_code` 미접수와 주문 API 무재시도는 실행기가 이미 처리하므로 새 코드에서 재시도하지 않는다.
- ISA·연금 계좌 해외 매수는 실행기가 SKIPPED로 뺀다. 모달에서 미리 비활성화하고 사유를 표시한다.
- 오류 문구는 `public_error_message(e)` 결과만 노출한다(계좌번호 유출 방지).
- 주문 뒤 동기화 전에는 리밸런싱 플랜 생성이 막힌다(`needs_sync_after_order`). DIRECT도 이 게이트에 걸리는 게 맞다.

## 검증
1. `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest tests/<새 테스트>`, 그다음 `make test-backend-cov`(91%)
2. `cd D:\project\growlio\frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test`
3. 로컬 수동 확인(`bash dev.sh`):
   - KIS **모의계좌**로 국내 1주 시장가 매수 → 매도
   - 해외 1주 지정가 매수 → 미체결 취소
   - 리밸런싱 › 이력에 DIRECT로 남는지
4. 실계좌는 사용자가 1주로 직접 확인한다. 키움은 로컬 서버에서만 확인한다.

## 구현 결과 (2026-12-08)

계획과 달라진 점·추가로 한 것:
- `GET /orders/market-status`를 새로 뒀다(계좌 API에 장 상태가 없음).
- 동기화 게이트(`last_accepted_order_at`)는 `triggered_by`와 상관없이 접수 주문을 모두 세므로 DIRECT도 별도 수정 없이 걸린다.
- 보유 행 버튼: 데스크톱은 "주문" 열, 모바일은 카드를 펼친 영역에 둔다. "종목 매수"는 보유 종목 목록 머리.
- 409는 둘로 나뉜다. "이미 접수된 주문"(멱등 키 중복)만 접수 불명으로 보고 키를 유지한다. 운영 서버의 키움 차단 409는 주문이 나가지 않았으므로 새 키를 쓴다.
- 절세 계좌 판정 `isTaxDeferredTaxType`, 모의 판정 `usesMockTrading`을 `utils/accounts.ts`로 올렸다. `rebalancingTradeMath`의 로컬 집합도 이것으로 바꿨다.
- 리밸런싱 › 이력에 `DIRECT` 라벨("직접 주문")을 붙이고, 실행 전략 표시는 숨겼다.

남은 확인:
- 실계좌 1주 매수→매도, 해외 지정가 미체결 취소(사용자). 키움은 로컬 서버에서만.
