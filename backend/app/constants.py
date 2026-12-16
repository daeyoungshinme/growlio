"""도메인 공통 상수.

서비스 레이어 전역에서 공유되는 불변 상수를 정의한다.
"""

from __future__ import annotations

DOMESTIC_MARKETS: frozenset[str] = frozenset({"KOSPI", "KOSDAQ", "KRX"})
"""국내 주식 시장 코드. 해외 vs 국내 분류 및 Yahoo Finance 심볼 변환에 사용."""

# 프론트 `frontend/src/constants/markets.ts::OVERSEAS_MARKETS`와 동기화할 것(빠지면 프론트가 국내로 판정)
OVERSEAS_MARKETS: frozenset[str] = frozenset({"NYSE", "NASDAQ", "AMEX", "TSE", "HKEX", "SSE", "SGX", "LSE"})
"""해외 상장 시장 코드 — 해외주식 양도세 대상 판정, 절세 계좌(ISA·연금) 해외 매수 차단에 사용."""

ORDER_ROUTABLE_MARKETS: frozenset[str] = DOMESTIC_MARKETS | frozenset({"NYSE", "NASDAQ", "AMEX"})
"""증권사 주문을 낼 수 있는 시장(대문자). 실행기는 `kis.order.is_overseas_market`(NYSE·NASDAQ·AMEX)으로 국내/해외를
가르므로 이 밖의 시장(도쿄·홍콩·`_US` 변형 등)은 국내(KRX) 주문으로 나간다 — 실행기가 SKIPPED로 빼고 직접 주문은 422.
미국 3개는 `kis.constants.OVERSEAS_MARKETS`와 같아야 한다(테스트가 검사).
프론트 `directOrder.isOrderableMarket`과 같게."""

POSITION_STOCK_ASSET_TYPES: frozenset[str] = frozenset(
    {"STOCK_KIS", "STOCK_KIWOOM", "STOCK_TOSS", "STOCK_MERITZ", "STOCK_OTHER"}
)
"""종목(Position) 단위로 평가금·매입원가를 추적하는 증권 계좌 asset_type. 브로커를 추가하면 여기에만
추가한다 — 서비스마다 로컬 집합을 두던 시절 토스 연동(STOCK_TOSS)이 대시보드 주식평가액·자산구성·
세금·자산추이·추천드리프트 집계에서 전부 누락됐던 사고가 있었다(2026-09-25).
주문 실행 가능 집합은 별개 — ORDER_EXECUTABLE_ASSET_TYPES(토스 제외)."""

BROKER_API_ASSET_TYPES: frozenset[str] = frozenset({"STOCK_KIS", "STOCK_KIWOOM", "STOCK_TOSS", "STOCK_MERITZ"})
"""증권사 API로 잔고를 읽는 계좌 asset_type(실시간 잔고 조회·진단). 수기 STOCK_OTHER 제외."""

BROKER_API_DATA_SOURCES: frozenset[str] = frozenset({"KIS_API", "KIWOOM_API", "TOSS_API", "MERITZ_API"})
"""BROKER_API_ASSET_TYPES에 대응하는 data_source — 잔고 동기화 잡이 고른다."""

ORDER_EXECUTABLE_ASSET_TYPES: frozenset[str] = frozenset({"STOCK_KIS", "STOCK_KIWOOM", "STOCK_MERITZ"})
"""주문 실행·취소 게이트 — 토스는 주문 클라이언트 미구현이라 제외.
읽기 경로(BROKER_API_ASSET_TYPES)와 의도적으로 다르다."""

AUTO_EXECUTABLE_ASSET_TYPES: frozenset[str] = frozenset({"STOCK_KIS", "STOCK_KIWOOM", "STOCK_MERITZ"})
"""사용자 확인 없이 주문을 내는 경로(AUTO 리밸런싱·정액 적립)가 쓸 수 있는 계좌. 새 증권사는
실계좌 검증을 마칠 때까지 ORDER_EXECUTABLE에만 넣는다 — 여기 넣는 순간 이미 켜 둔 AUTO가 그 계좌 보유분도
매도 대상으로 잡는다(plans/166). 프론트 같은 이름 상수와 함께 바꾼다."""

TX_IMPORT_DATA_SOURCES: frozenset[str] = frozenset({"KIWOOM_API", "MERITZ_API", "KIS_API"})
"""증권사 거래내역에서 입출금·배당을 자동으로 가져오는 연동(plans/203). 해당 provider가 `fetch_cash_events`를 구현한다.
토스는 이번 범위에서 제외. KIS는 국내 배당·분배금만(입출금·해외 배당 계좌 조회 없음).
프론트는 계좌 응답 `tx_import_supported`로 판정한다."""

FX_HISTORY_DATA_SOURCES: frozenset[str] = frozenset({"MERITZ_API", "KIWOOM_API"})
"""환전 내역으로 평균 환전 환율을 자동 계산하는 연동(plans/228·229). 토스는 거래내역 API(`/api/v1/transactions`,
EXCHANGE_IN/OUT)가 있지만 아직 붙이지 않았고, KIS는 환전 내역 API를 찾지 못했다.
해당 provider가 `fetch_fx_conversions`를 구현한다.
그 밖의 계좌는 사용자가 직접 입력한다. 프론트는 계좌 응답 `fx_history_supported`로 판정한다."""

KRW_OVERSEAS_ORDER_ASSET_TYPES: frozenset[str] = frozenset({"STOCK_KIWOOM"})
"""해외 매수를 원화 예수금으로 결제(자동 환전)하는 서비스를 표시할 수 있는 계좌 — 키움 "원화주문"."""


MOCK_CAPABLE_ASSET_TYPES: frozenset[str] = frozenset({"STOCK_KIS", "STOCK_KIWOOM"})
"""모의투자 환경이 있는 증권사 계좌 asset_type."""


def uses_mock_trading(account: object) -> bool:
    """모의투자로 동작하는 계좌인지. `is_mock_mode` 컬럼 기본값이 True라 수기·토스 계좌도 True로 저장돼 있다 —
    컬럼만 보면 실계좌가 "모의"로 표시·기록된다(plans/167 B)."""
    return (
        getattr(account, "is_mock_mode", False) is True
        and getattr(account, "asset_type", None) in MOCK_CAPABLE_ASSET_TYPES
    )


KRW_ORDER_FX_MARGIN = 1.03
"""원화주문 계좌의 원화를 달러 매수여력으로 볼 때 환율에 얹는 여유(3%) — 증권사 가환율·결제일 환율 변동 대비.
실행 직전 판정(`usd_buying_power`)과 사전 부족 알림(`dca_cash_shortfall_service`)이 같은 값을 쓴다."""


def uses_krw_overseas_order(account: object) -> bool:
    """해외 매수가 원화로 결제되는 계좌인지 — 키움 계좌 + 사용자가 원화주문 신청을 표시(`krw_overseas_order`)."""
    return getattr(account, "asset_type", None) in KRW_OVERSEAS_ORDER_ASSET_TYPES and bool(
        getattr(account, "krw_overseas_order", False)
    )


MAX_GOAL_CANDIDATE_TICKERS = 20
# 주가 알림은 10분 잡의 조회 종목 수를 늘린다 — 평범한 사용을 넉넉히 넘는 값으로 비용 상한만 건다
MAX_STOCK_PRICE_ALERTS_PER_USER = 100
MAX_EXCHANGE_RATE_ALERTS_PER_USER = 50
"""사용자가 등록 가능한 목표 역산 추천 후보 종목 최대 개수 — 설정 저장 검증(`GoalCandidateTickersUpdate`)·
중복 점검 요청 검증(`CandidateOverlapRequest`)·추천 서비스의 잔여 슬롯 계산이 공유한다."""
FX_PLAN_ALERT_SOURCE = "FX_PLAN"
"""환율 알림 출처 — 달러 환전 계획 구간(plans/121). 그 외는 "MANUAL"."""
FX_PLAN_ACTION_DAYS = 3
"""발동한 환전 계획 알림이 홈 "지금 할 일"에 보이는 일수(KST, 오늘 포함).
계획 맞추기는 이보다 오래된 발동 알림을 지운다."""
MAX_FX_EXTRA_NEEDS_PER_USER = 10
"""추가 환전 항목(여행 등, plans/123) 사용자당 상한."""
FX_EXTRA_URGENT_DAYS = 14
"""추가 환전 필요일까지 이 일수 이하로 남으면 목표 환율을 기다리지 않고 남은 금액을 전부 "지금" 구간으로 둔다.
프론트 `FxExtraNeedsSection`의 같은 이름 상수(강조 색)와 함께 바꾼다."""

DEFAULT_GOAL_MAX_WEIGHT_PCT = 40.0
"""목표 추천 종목당 최대 비중(%) 기본값 — `UserSettings.goal_max_weight_pct`가 NULL일 때.
설정 응답·옵션 기본값·최적화 상한이 공유한다."""

DEFAULT_GOAL_CAGR_LOOKBACK_YEARS = 10
"""목표 추천 기대수익률(CAGR) 산출 기간(년) 기본값 — `UserSettings.goal_cagr_lookback_years`가 NULL일 때."""

DEFAULT_GOAL_SHORT_TERM_EQUITY_FLOOR_PCT = 80.0
"""단기 목표 추천의 최소 주식 비중(%) 기본값 — `UserSettings.goal_short_term_equity_floor_pct`가 NULL일 때."""

PENSION_TAX_TYPES: frozenset[str] = frozenset({"PENSION_SAVINGS", "IRP"})
"""연금저축·IRP — 세법/퇴직급여법상 매수 가능 상품이 제한되고 납입액이 세액공제 대상인 계좌 tax_type."""

TAX_DEFERRED_TAX_TYPES: frozenset[str] = PENSION_TAX_TYPES | {"ISA"}
"""계좌 내 매도 시 즉시 양도세가 발생하지 않는 과세이연 계좌 tax_type(ISA·연금저축·IRP)."""

COMPREHENSIVE_TAX_THRESHOLD_KRW: int = 20_000_000
"""금융소득(이자+배당) 종합과세 기준 — 연 2,000만원 초과분이 다른 소득과 합산된다."""

CASH_EQUIVALENT_TICKER: str = "CASH_EQUIVALENT"
CASH_EQUIVALENT_NAME: str = "현금성 자산 (CMA·파킹통장 등)"
CASH_EQUIVALENT_MARKET: str = "CASH"
"""실제 시세 없는 현금성 자산 합성 sentinel. 목표 역산 추천(goal_recommendation_service)과
포트폴리오 목표 항목(rebalancing/service.py) 양쪽에서 동일 문자열을 공유해야 하므로 여기서 단일 정의."""

NON_TRADABLE_TICKERS: frozenset[str] = frozenset({"CASH", "REAL_ESTATE", CASH_EQUIVALENT_TICKER})
NON_TRADABLE_MARKETS: frozenset[str] = frozenset({"KR_PROPERTY", CASH_EQUIVALENT_MARKET})


def is_non_tradable(ticker: str | None, market: str | None) -> bool:
    """시세·주문이 없는 합성 항목(예수금·현금성 자산·부동산)인지 — 가격 조회·배당·수익률·주문 대상에서 뺀다.

    곳곳에 따로 적혀 있던 규칙(일부는 CASH_EQUIVALENT 누락)을 단일화했다(plans/78 A1).
    """
    return (ticker or "") in NON_TRADABLE_TICKERS or (market or "").upper() in NON_TRADABLE_MARKETS


def is_real_estate(ticker: str | None, market: str | None) -> bool:
    """시세 없는 합성 항목 중 부동산 — 나머지(예수금·현금성 자산)와 달리 수익 0 현금으로 볼 수 없다."""
    return (ticker or "") == "REAL_ESTATE" or (market or "").upper() == "KR_PROPERTY"


CASH_EQUIVALENT_ACCOUNT_TYPES: frozenset[str] = frozenset({"BANK_ACCOUNT", "DEPOSIT"})
"""CASH_EQUIVALENT 포트폴리오 항목의 현재가치를 집계할 때 합산 대상이 되는 계좌 asset_type
(CMA·파킹통장·예적금 등 은행성 계좌). CASH_OTHER는 제외 — 개별 종목(Position)을 보유할 수 있는
브로커성 계좌이므로 portfolio_service.STOCK_TYPES 쪽에서 종목 단위로 추적된다."""

TOKEN_CACHE_TTL_BUFFER: int = 300  # 만료 5분 전 갱신 — KIS/키움 토큰 갱신 공용(app/kis/auth.py, app/kiwoom/auth.py)
