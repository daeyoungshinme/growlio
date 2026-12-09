# 계획 212 — 개선·고도화 점검 (직접 주문 후속·숫자 정확성·백테스트·품질)

## Context

`docs/remaining-tasks.md`의 남은 항목은 거의 전부 실계좌·운영 확인이나 사용자 결정 대기라 지금 코드로 할 일이 없다. 그래서 최근 감사(184~211)가 덜 닿은 영역을 새로 점검했다(직접 주문 208 후속 / 백테스트·전술·추천·알림·nestlio / 코드 품질·CI). 코드에서 직접 확인한 결함:

- KIS 해외 "시장가"가 `ORD_DVSN="00"` + 가격 `"0"`으로 나간다(`backend/app/kis/order.py:122-127`, 주석상 모의에서만 안정) — 리밸런싱·AUTO·직접 주문 공통 경로
- 백테스트에서 중간 상장 종목이 들어오는 날 가짜 낙폭(`backtest_metrics.py:101-134` — 종목별 첫 가격일을 기준가 1.0으로 두고 재정규화)
- 월간 리포트 메일 손익 색이 앱(한국 관례 `utils/colors.pnlColor`)과 반대(`email_templates/reports.py:44,54,61`)
- 전술 백테스트가 VIX·국채·실질금리 조회 실패 결과도 정상과 같은 1일 TTL로 사용자 간 공유 캐시(`tactical_backtest.py:427`)
- nestlio 응답 `ExternalAccountBalance`에 `include_in_total`이 없어 합산 제외 계좌가 nestlio 순자산에 더해짐(`schemas/external.py:12`)

사용자 결정(2026-12-09): A~D 전 배치 포함 / 해외 시장가는 **지정가로 변환** / nestlio는 **growlio만 필드 추가**(nestlio 반영은 그 저장소에서).

산출물: `docs/plans/212-improvement-review-2026-12-09.md`(이 내용 정리) + README 행 + 배치별 PR 스택(A→B→C→D). 마이그레이션 없음.

## 배치 A — 직접 주문 후속 + 해외 시장가 (PR 1)

1. **KIS 실계좌 해외 시장가 → 지정가 변환**: `services/rebalancing/_order_executor_common.py`(`snap_domestic_limit_price` 옆)에 `overseas_market_to_limit(order, is_mock)` 추가 — 실계좌(`uses_mock_trading` 아님)·해외·MARKET이면 `reference_price × MARKET_BUY_PRICE_BUFFER`(매수, `_order_quantity_guard.py:24` 재사용) / `× 0.98`(매도)를 소수 2자리로 LIMIT. 기준가 없으면 SKIPPED(사유 문구). `_kis_order_executor.py:34` 경로에서 호출. 모의는 기존 동작 유지. `kis/order.py` docstring 정정
2. **주문 뒤 계좌 갱신**: `hooks/useDirectOrder.ts:40` 성공 시 `invalidateSyncData`도, 결과 화면(`DirectOrderModal.tsx:203`)에 "지금 계좌 갱신" 버튼(`syncAccount` + 무효화, 운영 키움은 `SYNC_PAUSED_MESSAGE`) + 이력 링크(`rebalancingUrl()`)
3. **매도 가능 수량**: "새 주문" 후 직전 매도 수량을 빼서 표시, 소수 보유 "전량"은 `Math.floor`(정수 검증 통과) — `DirectOrderModal.tsx:77-81,177-182,350-357`
4. **현재가 조회 실패**: `isError`면 실패 문구·재시도·지정가 직접 입력 안내(`:84-106,301-306`)
5. **접수 불명 상태 유지**: 멱등 키·`uncertain`을 계좌·종목 단위로 세션 동안 유지(모듈 Map 또는 상위 `PortfolioPage` 상태) — 닫았다 열어도 같은 키
6. **409 판정**: 백엔드 `direct_order.py:56` 409에 오류 코드(`detail.code="ORDER_ALREADY_ACCEPTED"` 형태, 기존 AppError 패턴 확인 후)를 실어 훅이 정규식 대신 코드로 판정. 확인 문구에 예상 금액(해외 USD 병기)
7. **테스트**: `setup_app`으로 `/api/v1/orders/direct` HTTP 경로(인증·5/min·LIMIT 가격 누락 422·미보유 SELL SKIPPED·`portfolio_id=None` 이력 취소 소유 조회), `useDirectOrder` 훅 테스트, 시장가 변환 단위 테스트

### 배치 A 결과 (2026-12-09)

- A1 계획과 다른 점: 변환은 **KIS 실행기에만**(`_kis_order_executor._execute_single_order`, 실계좌) — AUTO·원클릭은 이미 `plan_generation._coerce_overseas_market_orders_to_limit`가 지정가로 바꾸고 실행 직전 현지 통화 시세로 갱신한다(그 경로의 `reference_price`는 원화라 실행기 변환에 쓰면 안 된다). 키움·메리츠 해외 시장가는 손대지 않았다
- A2 주문 성공 시 `invalidateSyncData`는 하지 않았다 — 보유·예수금은 동기화 전엔 안 바뀐다. 대신 결과 화면 "지금 계좌 갱신"(동기화 + 무효화, `sync_paused`면 안내)·이력 링크
- A5 접수 불명은 **계좌 단위** 모듈 상태(종목 단위 아님 — 한 계좌의 불명 주문이 있으면 그 계좌 주문 전체를 막는다), "확인했어요 — 다시 주문하기"로만 풀린다
- A6 `AppError.code`(응답 본문 `code`) 신설, `OrderAlreadyAcceptedError`를 직접 주문·리밸런싱 수동 실행 409가 공유
- A7 HTTP 테스트(인증 401·200·409 `code`·키움 차단 409 코드 없음·LIMIT 가격 누락 422·5/분 429). `portfolio_id=None` 이력 취소 소유 조회 테스트는 하지 않았다(취소 소유 조회는 `user_id` 기준이라 포트폴리오와 무관)

## 배치 B — 숫자 정확성 (PR 2)

1. 월간 리포트 메일 색: `reports.py`의 손익 색을 앱과 같게(수익 빨강·손실 파랑) — `email_templates/_shared`에 `pnl_color()` 하나 두고 같은 파일·다른 템플릿(목표·챌린지)도 grep해 통일
2. 전술 백테스트: 매크로·국채·실질금리 중 하나라도 실패(요청했는데 빈 결과)면 `TTL_MARKET_SIGNAL_DEGRADED`로 저장(`tactical_tilt.py:155-158` 패턴)
3. nestlio: `ExternalAccountBalance.include_in_total: bool = True` 추가(`external.py:83-122`에서 채움), `/external/goal`에 `actual_return_basis: Literal["xirr","annualized","cumulative"] | None` 추가(`external.py:213-226`). 기존 필드 계약 불변
4. 추천 계산 시각: `RecommendationCard`에 `generated_at` 기준 "N시간 전 계산" 표시, 백엔드가 stale 결과를 줄 때 `is_stale: true` → 프론트가 짧은 `staleTime`으로 한 번 더 받기(`api/v1/rebalancing.py:115-118`)

### 배치 B 결과 (2026-12-09)

- B1 손익 부호 색만 바꿨다(`_shared._pnl_color` = 앱 red-500·blue-500). 목표 달성·성공/실패 초록은 의미가 달라 그대로
- B2 축소 결과 TTL은 1분이 아니라 10분(`TTL_TACTICAL_BACKTEST_DEGRADED`) — 계산이 수 초라. 매크로를 끈 설정의 VIX 실패는 축소로 보지 않는다
- B3 `include_in_total`은 기본 True(구버전 nestlio는 그대로 합산), `actual_return_basis`는 xirr·annualized·cumulative
- B4 `is_stale`은 응답 사본에만(캐시 값 불변). 화면은 계산 시각("N시간 전 계산 · 다시 계산 중")을 보이고, `is_stale`인 동안 20초마다 다시 받는다(`staleRecommendationRefetch` — 전체·기간별·연령대 공통)

## 배치 C — 백테스트 정확성 (PR 3)

1. 중간 상장: 상장 전 구간은 그 종목 비중을 **현금(수익 0)**으로 두고 상장일에 그 시점 포트폴리오 가치로 합류(재정규화 제거) — 시작일을 자르는 방식은 "최대" 기간 의미가 바뀌어 채택 안 함. 응답에 `late_listed: [{symbol, first_date}]`, `BacktestTab`에 안내
2. 누락·근사 종목: `BacktestResult`에 `missing_symbols`·`approximated_symbols`(pykrx 보완=배당 재투자 미반영) 추가, 화면 안내
3. "실제 포트폴리오" 라벨 → "현재 보유 비중 그대로" + `InfoTip`(최신 스냅샷 비중 고정·예수금 제외), 합산 제외 계좌는 `include_in_total`로 거름. `backtest_service.py:41-43` 테스트 전용 별칭 정리
4. 전술 백테스트 샤프: 비교 대상(단순 보유)과 같은 무위험 수익률 기준으로 맞춤(`compute_metrics`에 `risk_free` 선택 인자) — 계산 변경이므로 `tactical_backtest_key` 버전 올림

### 배치 C 결과 (2026-12-09)

- C1 상장 전 비중은 첫 가격일까지 현금으로 남겼다가 그날 가격으로 매수(단위 고정 buy-and-hold). 시작일 뒤 7일 이내 첫 가격은 휴장일 차이로 보고 안내하지 않는다(`late_listed_symbols(grace_days=7)`)
- C2 근사 표시는 배당 재투자를 요청한 실행에서 pykrx로 채운 종목만 — 재투자를 끈 실행은 원래 종가 기준이라 근사가 아니다. 안내 목록은 티커 기준 중복 제거
- C3 시리즈 이름도 "현재 보유 비중 그대로"로 바꿨다(프론트는 이름으로 분기하지 않음). 사용자 캐시 `backtest_key`에 버전(v2)을 넣어 옛 결과(옛 이름·안내 필드 없음)를 버린다 — 무효화 패턴 `backtest:{user_id}:*` 안쪽이라 그대로 맞는다
- C4 인자 이름은 `risk_free_daily`(일별 국채 이자 — 전술 시뮬레이션의 `cash_daily`와 같은 값). 변동성은 원래 수익률 기준 그대로, 샤프·소르티노만 초과수익. 일반 백테스트는 무위험 0 유지. `tactical_backtest_key` v5

## 배치 D — 고도화·품질 (PR 4)

1. 직접 주문 주문가능금액: 모달에 `fetchBrokerBalance`(`api/rebalancing.ts:203`)의 `orderable_krw`/`deposit_usd`와 "최대 수량" 버튼
2. 실행 이력: 요약 스키마에 `triggered_by` 필터 파라미터(`rebalancing_execution.py:180`)·DIRECT 행 요약(종목·매수/매도), 빈 화면 문구에 직접 주문 포함
3. 알림 발송 이력: `GET /alerts?alert_type=` 필터 + 화면 유형 선택(`NotificationSettingsPage.tsx:57`), `app/api/CLAUDE.md`의 "읽음" 표기 정정
4. 월간 리포트: "전월 대비"를 순입금과 시장 손익으로 분리 표시(`monthly_report.py:165-185`, 기존 거래 집계 재사용)
5. `/tactical/market` 경량화: 매크로·차트 지표만 계산하는 함수로 분리(`tactical.py:73-78`)
6. CI: 프론트 build 단계를 `vite build`만(`ci.yml:224` — typecheck 중복), `docker-build`에 backend 경로 조건, `pytest -v` → `-q`
7. 테스트: `transaction_import_service`의 `_find_match`·`_cancel`·`forget_deleted_transaction` mock 단위 테스트(현재 실 DB 테스트에만 있어 로컬 skip)

### 배치 D 결과 (2026-12-09)

- D1 매수할 때만 증권사 실시간 잔고를 부른다(매도·운영의 키움 `sync_paused` 계좌는 안 부름). 국내는 `orderable_krw`(없으면 예수금), 해외는 달러 예수금 — 키움 원화주문 계좌는 원화 여력÷(환율×1.03)을 더한다(서버 `KRW_ORDER_FX_MARGIN`과 같게). "최대"는 시장가면 2% 여유, 지정가는 그 가격 그대로(`maxBuyQty`). 주문·계좌 갱신 뒤 다시 받는다
- D2 `GET /rebalancing/history?triggered_by=`(MANUAL·AUTO·DIRECT, 그 밖은 422). 직접 주문 행은 `direct_order`(종목·방향·수량) — DIRECT 행이 있을 때만 결과 테이블을 한 번 더 읽는다. 화면은 이력이 있거나 필터를 고른 동안 유형 선택을 보이고, 필터 결과가 비어도 선택은 남긴다
- D3 `GET /alerts/history?alert_type=`(1~40자). 화면 유형 목록은 라벨 표(`ALERT_TYPE_LABELS`) 그대로. 발송 이력에는 읽음 상태가 없다 — 문서 표기만 고쳤다
- D4 순입금은 리포트 대상 월(1일~말일)·연간 순입금과 같은 계좌 조건(`get_net_deposits_between`). 시장 손익 = 전월 대비 − 순입금 — 월별 추이가 그달 마지막 동기화 값이라 "추정"으로 표시. 순입금 행은 손익 색을 쓰지 않는다
- D5 `evaluate_market_conditions` — 매크로 확정 등급·차트 지표만. 국면 판정·틸트 입력(FRED 실질금리·상대강도)은 전략 화면(`/{portfolio_id}`)만
- D6 PR의 `docker-build`는 `backend/`·`ci.yml` 변경 때만 이미지를 빌드한다(스텝 조건 — 잡은 항상 녹색). main push는 Render 배포 직전이라 항상 빌드. 프론트 build 단계는 `npx vite build`(타입 검사는 Typecheck 단계), pytest `-q`
- D7 `_find_match`(배당 같은 날 우선·수기 창 대조)·`_cancel`(장부 DELETED·원 행 삭제)·`forget_deleted_transaction` mock 단위 테스트 — SQL 자체는 계속 실 DB 테스트가 본다

범위 밖(이관): 대형 파일 분할(`plan_*`·`dip_buy`·`rebalancingExecution`·`cache_keys`), 백엔드 `Any` → TypedDict, 커버리지 몰아넣기 테스트 정리, `/external/net-worth-history` 고아 엔드포인트(nestlio 사용 계획 확인 필요) → `remaining-tasks.md` P4/P3에 기록.

## 문서

- `docs/plans/212-…md` 작성, `docs/plans/README.md` 행 추가, `remaining-tasks.md`에 이관 항목·"해외 시장가 지정가 변환 실계좌 1회 확인"(P1)·nestlio 측 `include_in_total` 반영(P2) 추가
- 하위 CLAUDE.md: `services/rebalancing/CLAUDE.md`에 "KIS 실계좌 해외 시장가는 실행기가 지정가로 변환" 한 줄, 백테스트 응답 필드는 문서 불필요

## 검증

- 배치마다: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest` / `cd D:\project\growlio\frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test` (대문자 드라이브 경로)
- 신규 테스트: 시장가 변환(실/모의·매수/매도·기준가 없음), 직접 주문 HTTP 경로, 전술 백테스트 degraded TTL, 백테스트 중간 상장 곡선(A 50% 상승 뒤 B 상장 시 값 연속), 메일 색, external 신규 필드
- 최종 `make test-backend-cov`(91% 게이트), 프론트 `--coverage`
- 실동작: `bash dev.sh`로 투자현황 직접 주문 모달(모의 계좌) 주문 → 결과 화면 갱신 버튼·이력 링크, 백테스트 탭 안내 문구 확인
- PR은 A→B→C→D 스택, 각 PR 본문에 운영 확인 항목 명시
