# 리밸런싱 서비스

> 공통 규칙은 `backend/app/services/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

**리밸런싱 (`rebalancing/`)**
- `service.py` — 리밸런싱 추천. 지수 그룹은 그룹 행 하나(`shares_to_trade=None`, 종목별은 `members`). 항목 접근(`_item_attr`)·그룹 행 조립·현재 보유 맵은 `analysis_items.py`
- `group_expansion.py` — 그룹 행 → 종목 단위 매매 전개. 그룹 차이는 **노출 단위**(멤버 `leverage` 배수). **그룹 행은 수량이 없으므로 수량 기반 소비처를 새로 만들면 반드시 `expand_group_items`/`iter_trade_items`로 펼칠 것**
- `order_builder.py` — 주문 생성 공용(AUTO·원클릭·플랜). 시장 게이트 단일 판정 `is_market_signal_blocking_auto_mode`(CAUTIOUS=RED, STRICT=YELLOW·RED, TACTICAL=같은 포트폴리오 확정 국면 RISK_OFF면 매수 보류 — 호출부는 `tactical_regime_for_gate()` 결과를 함께 넘긴다). `clamp_orders_to_max_value()` 1건당 상한, `drop_orders_below_min_value()` 알림 최소 거래액(**정액 적립에는 적용 안 함**, 알림 메일 미리보기도 플랜과 같은 순서로 경계·최소액 반영). 방법론 `docs/plans/21-market-signal-methodology.md`
- `plan_service.py` — AUTO 2단계 플랜 진입점, 하위 3모듈 심볼 재노출. **테스트 patch는 `plan_service.X`가 아니라 실제 호출부 서브모듈 경로로**
  - `plan_generation.py` — 플랜 생성. 게이트 차단 시 `TaxGateBlocked`/`MarketSignalGateBlocked`/`DailyValueCapBlocked` sentinel(플랜 미생성) — sentinel·세금·스냅샷 신선도 게이트는 `plan_gates.py`(plan_generation이 import해 쓰므로 patch는 `plan_generation.X`). **정액 적립 매수 leg만** 장 밖·대기 중 마감·기한이 서버 새벽 휴식(`in_nightly_rest`)이면 기한을 다음 개장(`next_korean_market_open`/`next_us_market_open`)+대기(최대 60분)로 미룬다 — 일반 AUTO에 넣으면 밤사이 시세로 리밸런싱 매수가 나간다
  - `plan_execution.py` — leg 실행/취소/만료. 매수는 대기 후 자동, 매도는 이메일 승인(토큰은 SHA-256 해시만 저장). **세션에 이미 읽은 행을 `FOR UPDATE`로 다시 읽을 땐 `populate_existing=True` 필수** — 없으면 락 대기 후에도 옛 값으로 판정해 주문이 두 번 나간다. 해외 매수 달러 부족은 `WAITING_FX`(`plan_fx_wait.py`), 정리 잡은 `plan_sweeps.py` — 둘 다 leg 헬퍼를 `_pe.X`로 불러 **patch 경로는 `plan_execution.X` 하나**. **달러 조회(토큰 발급 commit)는 락이 풀리므로 조회 뒤 다시 잠그고 재확인**. `WAITING_FX`도 대기 중으로 센다(`OPEN_LEG_STATUSES`). 이 서버가 부르지 않는 계좌(운영의 키움) leg는 **장 마감 만료 분기 뒤에서** 건너뛰어 로컬 서버에 맡긴다(앞에 두면 로컬 PC가 꺼진 날 만료·알림도 안 된다). 그런 leg의 즉시 승인은 선점하지 않고 `APPROVED`로만 기록하고 로컬 서버의 `execute_approved_legs`가 장중 실행한다 — `APPROVED`도 대기 중 상태다(대기 집합·거부·유실 마감에 함께)
  - `dca_allocation.py` — 정액 적립 분할(순수). 알림 `dca_amount_krw`가 있으면(`is_dca_amount_mode`) 드리프트 대신 금액을 목표 비중대로 나눈다(`dca_allocation_mode=GAP_FIRST`면 모자란 종목부터 — 지수 그룹은 `dca_row_current_values`로 **그룹 합계** 기준). **`refresh_live_prices`가 `shares_to_trade`를 재계산하므로 분할은 반드시 시세 갱신 뒤**
  - `usd_buying_power.py` — 실행 계좌 실시간 달러 예수금과 필요 달러. 조회 실패는 None(확인 없이 주문). 키움 원화주문 계좌(`constants.uses_krw_overseas_order` — 주문 API에 결제통화 필드가 없어 사용자가 표시)는 원화 여력÷(실환율×1.03)을 더하고, 부족 알림·환전 계획·WAITING_FX 상쇄도 원화 기준. 한 잡 안에선 `UsdLedger` — 판정 통과는 `hold`, 주문이 나갔거나 재개됐을 때만 `confirm`(빠뜨리면 거짓 환전 대기). 예수금은 경량 `get_overseas_deposit_usd`, 포지션이 필요한 곳만 `get_overseas_balance`
  - `plan_notifications.py` — 플랜 알림 (차단 안내는 하루 1회 durable dedup)
- `quick_execute_service.py` — "지금 계획 생성". 상태 enum만 반환, 문구는 라우터가 조립. 계좌 소유권 검증은 콜백 주입(**서비스→API 계층 import 금지**)
- `execution_service.py` — 주문 조율. 브로커별 `_kis_order_executor.py`/`_kiwoom_order_executor.py`/`_meritz_order_executor.py`(달러로만 판정, **NYSE Arca ETF는 거래소 코드가 AMEX 0066** — 잔고 코드 우선, 없으면 KIS 아멕스 마스터), 공용 `_order_executor_common.py`(국내 호가 보정), `_order_quantity_guard.py`(매도→보유수량, 매수→예산 — 모자라면 계획 금액 **비례**로 줄이고 `fill_leftover_shares`로 보충. TWO_PHASE 1단계는 순서대로가 설계), `_broker_order_flow.py`(clamp 흐름, 브로커 차이는 `BrokerOrderOps`). 키움 해외 매수는 **결제통화 필드가 없어** 달러 우선 → 원화주문 계좌만 원화 → 그 외 달러 부족은 SKIPPED. 결제 전 해외 매도 대금(`pending_sell_usd` — 같은 실행 + 직전 미국장 마감 이후 이전 실행)을 여력에 더한다(없으면 매도→매수가 거짓 SKIPPED, AUTO 매수 leg는 매도 leg와 별도 실행)
- `order_cancel_service.py` — 미체결분 취소. **KIS 국내 취소는 주문 응답의 `KRX_FWDG_ORD_ORGNO`(`order_org_no`) 저장이 필수**. 증권사 거부는 `BrokerOrderRejectedError`가 아니라 `KisApiError`/`KiwoomApiError`/`MeritzApiError`로 먼저 온다. 취소 가능 판정은 `order_cancel_rules.py` 하나. **토큰 발급은 DB commit을 하므로 주문 행 `FOR UPDATE` 전에** 받고 잠근 뒤 재확인
- `krx_tick.py` — 국내 지정가 호가단위 보정(ETF·ETN 5원, 매수 내림·매도 올림)
- `alert_check.py` — 드리프트 알림(10분 job). 복합신호 on/off는 **유저 단위**
- `portfolio_analysis_service.py` — analyze 파이프라인(overview→배당·수익률→현재가 보강→분석→진단, 계좌범위·예수금별 캐시). 라우터는 소유 확인만
- `drift_summary_service.py` — 이탈 요약(drift-summary·action-items 공유, 같은 세션이라 순차) + 시점 필드(마지막 실행·다음 예정일·매도 비용·`timing`). 확정 등급은 `get_last_composite_level`로 **읽기만** — `get_confirmed_composite_level`은 확정 후보를 기록하므로 조회 경로에서 부르지 않는다
- `drift_rule.py` — 이탈 판정 단일 규칙(절대 %p **또는** 상대 `relative_threshold_pct`). 프론트 `utils/portfolio.isDriftingItem`과 **같아야 함**. `shrink_to_band`(알림 `trade_to_band`)는 **그룹 펼침·시세 갱신 전에** — 수량이 `target_value_krw`에서 파생된다. 상대 기준은 `alert_relative_threshold`로 읽는다(MagicMock 속성이 `float()`로 1.0이 되는 것 방지)
- `timing_verdict.py` — 진단 행 시점 판정(순수). 보류(HOLD)는 호출부가 `is_market_signal_blocking_auto_mode` 결과를 넘긴다 — 자동 실행과 같은 판정이어야 화면과 동작이 어긋나지 않는다
- `strategy_service.py` · `alert_scope.py`(계좌 범위 + 알림용 overview·분석 `load_alert_overview`·`analyze_alert_overview`) · `alert_test.py` · `diagnosis_service.py`(설명 전용, alert 아님) · `overview_enrichment.py` · `_alert_queries.py`
- `broker_balance_service.py` — 4사 실시간 잔고(+달러 예수금 `deposit_usd` — 원화주문 여부는 응답에 없고 화면이 계좌 목록 값을 쓴다). **주문 실행은 KIS/키움/메리츠**(토스 주문 API 미구현), 자동 실행 계좌는 `AUTO_EXECUTABLE_ASSET_TYPES`
