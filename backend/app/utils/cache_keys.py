"""캐시 키 빌더 및 TTL 상수 — 키 형식을 한 곳에서 관리한다."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from datetime import date
from typing import TYPE_CHECKING, Any

from app.utils.kst import today_kst

if TYPE_CHECKING:
    from app.core.cache_store import CacheStore

type CacheStoreType = CacheStore | None


def _env_prefix() -> str:
    """app_env를 키 네임스페이스 prefix로 반환한다 (dev/staging/prod 캐시 공유 시 충돌 방지)."""
    from app.core.config import settings  # lazy — 순환 임포트 방지

    return f"{settings.app_env}:"


# ---------------------------------------------------------------------------
# TTL 상수 (초)
# ---------------------------------------------------------------------------
TTL_PRICE_CURRENT = 900  # 현재가 15분
# 공개 소스가 전부 실패한 현재가·기간 수익률 10분 — 상장폐지·비상장 코드가 매 요청 폴백 체인을 다시 돌지 않게
TTL_PRICE_MISS = 600
# 묶음 전체 실패(서킷은 닫힘) 첫 회의 의심 표식 — 이 안에 또 실패하면 미스로 기록한다. 성공한 종목은 현재가
# 캐시(15분)로 그동안 다시 조회되지 않으므로 같은 길이로 둔다
TTL_PRICE_MISS_SUSPECT = 900
TTL_MONTHLY_TREND = 300  # 월별 추이 5분
# 연간 결산(plans/261 E) — 월별 추이처럼 무효화 없이 짧은 수명으로 둔다. 지난해는 입출금 소급 입력 정도만 바뀐다
TTL_ANNUAL_REPORT_CURRENT = 300
TTL_ANNUAL_REPORT_PAST = 3600
TTL_DASHBOARD_SUMMARY = 900  # 대시보드 전체 응답 15분 (sync 후 수동 무효화가 primary)
TTL_DASHBOARD_HOME_EXTRAS = 900  # 홈 전용 부가 필드(주식 평가손익·달성 예상월) — 요약과 같은 수명·무효화
TTL_DASHBOARD_HOME_EXTRAS_FAILED = 60  # 부가 필드 계산 실패 — 빈 값을 15분 굳히지 않게 짧게
TTL_DCA_ANALYSIS = 900  # DCA 분석 응답 15분 (대시보드와 동일 무효화 트리거 공유)
TTL_PRICE_RETURN = 86400  # 기간 수익률 1일
TTL_WEEKLY_RETURNS = 86400  # 원화 주간 수익률 1일
TTL_BACKTEST = 86400  # 백테스트 결과 1일
TTL_BACKTEST_DEGRADED = 600  # 가격을 못 받았거나 근사치로 채운 종목이 있는 결과 — 하루 굳히지 않게
TTL_ALLOC_HISTORY = 86400  # 포트폴리오 배분 이력 1일
TTL_DIVIDEND_INFO = 86400  # 배당 정보 1일
TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN = 600  # 후속 소스 장애 중 "배당 없음" — 장애를 하루 동안 0으로 굳히지 않게
TTL_DIVIDEND_FALLBACK_FX = 300  # 환율 fallback으로 계산된 배당 요약 5분 — 1300원 고정값이 24h 굳는 것 방지
TTL_DART = 3600  # DART 공시 1시간
TTL_DIVIDEND_MONTHS = 604800  # 배당 월별 데이터 7일
TTL_HAS_OVERSEAS_TRUE = 21600  # 해외 보유 중 6시간
TTL_MARKET_SIGNAL_CHANGE_SENT = 6 * 3600  # 등급 변경 알림 재시도 구간(3회, 시간당 1회)보다 길게
TTL_TAX_OVERSEAS_REALIZED_FAILED = 120  # 조회 실패 결과 — 장애 중 홈을 열 때마다 계좌별 20초씩 재시도하지 않게
TTL_HAS_OVERSEAS_FALSE = 900  # 해외 없음 15분 (신규 매수 시 빠른 반영)
TTL_DIVIDEND_SUMMARY = 3600  # 배당 집계 1시간
TTL_PORTFOLIO_OVERVIEW = 1800  # 포트폴리오 overview 30분
TTL_PORTFOLIO_LIST = 300  # 포트폴리오 목록 5분
TTL_EXCHANGE_RATE_ALERTS = 300  # 환율 알림 목록 5분
TTL_INDICATOR_HISTORY = 21600  # 경제지표 시계열 6시간
TTL_INDICATOR_CALENDAR = 86400  # 경제지표 발표 일정 24시간
TTL_MARKET_SIGNAL = 3600  # 복합 시장 신호 1시간 (전체 신호 정상 조회 시)
TTL_MARKET_SIGNAL_DEGRADED = 60  # 일부/전체 신호 조회 실패(PARTIAL·STALE) 시 1분 — 일시적 장애가
# 1시간짜리 캐시에 고착되어 사용자가 오래 빈 신호를 보는 것을 방지, 빠르게 재시도되도록 함
TTL_FACTOR_ANALYSIS = 3600  # 팩터 분석 1시간
TTL_EFFICIENCY_DEGRADED = 300  # 시세를 못 받은 팩터·효율 분석 결과 — 일시 장애를 1시간 굳히지 않게
TTL_RISK_ANALYSIS = 3600  # 위험 분석 1시간
TTL_RISK_ANALYSIS_DEGRADED = 300  # 시세 부족·지수 분류 실패 결과 — 일시 장애를 1시간 굳히지 않게
TTL_INSIGHTS = 3600  # 스마트 인사이트 & 포트폴리오 진단 1시간
TTL_INSIGHTS_DEGRADED = 60  # 체커 일부가 실패·조회 실패로 빠진 인사이트 목록은 1분만 — 빠진 채 1시간 고정 방지
TTL_REBALANCING_STRATEGY = 3600  # 리밸런싱 전략 1시간
TTL_JOB_LOCK_REBALANCING_AUTO = 3600  # 리밸런싱 자동 실행 분산 락 (중복 실행 방지)
TTL_REBALANCING_EXECUTE_CLAIM = 86400  # 수동 실행 멱등 키 — 확인 화면을 다시 열면 새 키라 하루면 충분
TTL_REBALANCING_AUTO_CLAIM = 2 * 86400  # AUTO 플랜 생성 claim — 일자 키라 하루만 지나면 다시 읽히지 않음(sweep이 정리)
TTL_JOB_LOCK_REBALANCING_PLAN_BUY = 300  # 리밸런싱 매수 대기 플랜 실행 분산 락 (1분 간격 job, 중복 실행 방지)
TTL_DIVIDENDS_POSITIONS = 3600  # 종목별 배당수익률 1시간
TTL_TAX_OVERSEAS = 86400  # 해외 미실현 손익 24시간
# 홈 "지금 할 일"의 세금 소스(액션 플랜 + 세금 요약) — DB 왕복 수십 번. 입력(거래·매매기록·sync·계좌·소득 구간)
# 변경은 모두 무효화가 걸려 있어 TTL은 안전망이다 — 2분이면 홈 재진입마다 다시 계산했다(plans/125 B1, 151 A3)
TTL_TAX_ACTION_ITEMS = 900
TTL_TAX_OVERSEAS_REALIZED = 3600  # 해외 실현손익(KIS 기간손익 API) 1시간 — sync 시 무효화가 primary
TTL_MARKET_SIGNAL_LAST_LEVEL = 7 * 24 * 3600  # 시장 신호 등급 변화 감지 마지막 값 (job이 계속 갱신, 만료는 안전망)
TTL_COMPOSITE_ALERT_SENT = 86400  # 복합 리스크/시장 신호 알림 유저당 1일 1회 제한 플래그
TTL_TAX_IMPACT_GATE_ALERT_SENT = 86400  # 세금영향 게이트로 AUTO 계획 생성이 보류됐다는 알림, 알림당 1일 1회 제한 플래그
TTL_MARKET_SIGNAL_GATE_ALERT_SENT = 86400  # 시장신호 게이트로 AUTO 계획 생성 보류 알림, 알림당 1일 1회 제한 플래그
TTL_STALE_SNAPSHOT_ALERT_SENT = 86400  # 동기화 끊김으로 AUTO 계획 생성 보류 알림, 알림당 1일 1회 제한 플래그
TTL_DRIFT_ALERT_SENT = 30 * 86400  # 마지막으로 보낸 드리프트 내용(반복 억제, plans/248) — 7일 재알림보다 넉넉히
TTL_DAILY_VALUE_CAP_ALERT_SENT = 86400  # 하루 합산 거래한도 게이트로 AUTO 계획 생성 보류 알림, 유저당 1일 1회
TTL_MONTHLY_REPORT_SENT = 45 * 24 * 3600  # 월간 리포트 유저+대상월 1회 발송 플래그 (다음 달 실행 전까지 유지)
TTL_ANNUAL_GOAL_ACHIEVED_SENT = 400 * 24 * 3600  # 연간 입금·배당 목표 달성 알림 연도별 1회 플래그
TTL_SYNC_ALL_STATUS = 600  # "전체 갱신" 백그라운드 진행 상태 (폴링 종료 후에도 잠시 조회 가능하도록 여유)
TTL_ETF_INDEX_REGION = 7 * 24 * 3600  # ETF 추종지수 지역(국내/해외) 7일 — 사실상 불변 데이터
TTL_ETF_PROFILE = 7 * 24 * 3600  # ETF 총보수·기초지수·운용사 7일 — 보수 인하는 드물고 참고 정보라 허용
TTL_ETF_PROFILE_MISSING = 86400  # ETF 아님/데이터 없음 확정 1일 — 신규 상장 ETF가 데이터 생기면 다음날 반영
# Yahoo가 quoteType으로 "ETF 아님"(개별주 등)을 명시한 해외 종목은 바뀔 일이 없어
# 프로필과 같은 7일(TTL_ETF_PROFILE)을 쓴다
TTL_CANDIDATE_OVERLAP = 86400  # 후보·보유 ETF 중복 분석 1일 — 입력 목록 해시가 키라 목록이 바뀌면 자동으로 새 키
TTL_GOAL_RECOMMENDATION_INCOMPLETE = 600  # 일부 후보 시세를 못 가져온 추천 — 복구되면 곧 다시 계산
TTL_GOAL_RECOMMENDATION = 3600  # 목표 역산 추천(전체/기간별) 1시간 — 프론트 staleTime과 정합, 설정 변경 시 무효화됨
TTL_GOAL_RECOMMENDATION_STALE = (
    86400  # 추천(전체/기간별/연령대) 마지막 정상 결과 1일 — 1시간 키 만료 시 즉시 응답+백그라운드 재계산
)
TTL_GOAL_RECOMMENDATION_GEN = 7 * 24 * 3600  # 추천 캐시 세대 토큰 7일 — 결과 키(최대 1일)보다 길게
TTL_GOAL_CANDIDATE_DIVIDEND_YIELD = 86400  # 목표 역산 추천 후보 배당수익률 1일 — ticker+market 전역 공유(유저 무관)
TTL_REBALANCING_ANALYSIS = 90  # 리밸런싱 진단(analyze) 응답 90초 — 포트폴리오 선택 시 자동 실행되어 재방문마다
# 전체 파이프라인(배당·수익률·현재가 다중 조회)이 재실행되는 것을 막기 위한 단기 캐시
TTL_OVERSEAS_STOCK_META = 7 * 24 * 3600  # 해외 종목 영문 캐노니컬 이름 + 상장 시장 7일 — 사실상 불변
# 이름만 찾고 상장 시장은 못 찾은 부분 결과 1시간 — 7일 캐싱하면 NASDAQ 폴백(키움 주문 거래소 라우팅)이 1주일 고정된다
TTL_OVERSEAS_STOCK_META_PARTIAL = 3600
TTL_CHALLENGE_PROGRESS = 300  # 적립 챌린지 진행률(진행률/스트릭) 5분 — 목표/거래내역 변경 시 수동 무효화가 primary
TTL_KIS_AMEX_MASTER = 86400  # KIS 공식 아멕스(AMS) 종목마스터 티커 집합 1일 — KIS가 매일 갱신
TTL_TECHNICAL_SIGNAL = 6 * 3600  # QQQ/SPY 일봉 기술적 지표 6시간 — 장중 변화 없음, 미국 장 마감 후 반나절 내 갱신
TTL_TACTICAL_BACKTEST = 86400  # 전술 배분 백테스트 1일 — 과거 일봉 기반, 비중표 해시+기간이 키
# 매크로·국채·실질금리 중 쓰려던 입력을 못 받은 결과 10분 — 사용자 간 공유 키라 1일 두면 모두가 하루 동안
# "매크로 없이 계산" 결과를 본다. 계산이 수 초라 1분(신호 축소 TTL)보다는 길게(plans/212 B2)
TTL_TACTICAL_BACKTEST_DEGRADED = 600
TTL_USD_KRW_HISTORY = 6 * 3600  # USD/KRW 1년 일봉(환전 계획 통계용) 6시간 — 유저 무관 전역 공유
TTL_FX_MACRO = 6 * 3600  # 환전 판정의 거시 참고값(달러인덱스·한미 금리차, plans/253) — 일간·월간 지표라 길게
TTL_FX_MACRO_DEGRADED = 600  # 하나라도 못 받은 거시 참고값 — 일시 장애를 6시간 굳히지 않게
TTL_USD_KRW_ON_DATE = 7 * 86400  # 지난 날짜의 USD/KRW 종가 — 확정값이라 길게(수기 해외 거래 기록 환산, plans/156)
TTL_USD_KRW_ON_DATE_RECENT = 3600  # 최근 며칠은 일봉이 장중이거나 Yahoo가 하루 늦어 값이 바뀔 수 있다(plans/157 A3)
TTL_TECHNICAL_SIGNAL_DEGRADED = 600  # 일부 종목 종가 조회 실패 결과는 10분만 — Yahoo 일시 장애 후 빠른 복구

# ---------------------------------------------------------------------------
# 캐시 스키마 버전 상수
# ---------------------------------------------------------------------------
# 캐시 값의 필드 구성이나 산출 로직이 바뀌어 기존 캐시가 새 코드와 호환되지 않을 때,
# 아래처럼 `_XXX_VERSION` 상수를 올려 키를 분리한다(구버전 캐시가 TTL 만료 전까지
# 잘못된 값을 계속 서빙하는 것을 방지). **값 자체(문자열)는 여기서만 바꾸고,
# 키 빌더 함수의 f-string 포맷은 그대로 유지할 것 — 무단으로 포맷을 바꾸면 캐시 미스가 폭증한다.**
_ALLOC_HISTORY_VERSION = "v4"  # v4: 전체 보기에서 합산 제외 계좌 제외(plans/144), v3: 예수금을 CASH_STOCK으로 보존
_ETF_PROFILE_VERSION = "v1"  # v1: 첫 버전 태깅 — EtfProfile TypedDict 필드가 바뀌면 올릴 것
_TECHNICAL_SIGNAL_VERSION = "v5"  # 버전 이력은 technical_signal_key docstring
_TACTICAL_BACKTEST_VERSION = "v6"  # 버전 이력은 tactical_backtest_key docstring
_USD_KRW_HISTORY_VERSION = "v1"
_TACTICAL_TILT_VERSION = "v2"  # 버전 이력은 tactical_tilt_key docstring
_MARKET_SIGNAL_VERSION = "v7"
"""v4: exchange_rate.value 산출 소스를 FRED 지연값 → 실시간 캐시(get_usd_krw_rate)로 변경
(필드 구성은 동일하나 값 자체가 달라지므로, 기존 v3 캐시가 최대 1시간 TTL 동안
잘못된 값을 계속 서빙하지 않도록 키를 분리)
v6: Fear & Greed Index 완전 제거 + 장단기금리차/금리인하기대를 us_rate_curve 단일 신호로 병합,
composite_score_max 26→20 — 필드 구성 자체가 바뀌므로 구버전 캐시와 섞이지 않도록 키 분리
v7: 인플레이션(CPI+PCE 병합)·고용(실업률) 신호 추가, composite_score_max 20→27 —
signals 딕셔너리에 새 키 추가로 필드 구성이 바뀌므로 키 분리"""

# ---------------------------------------------------------------------------
# 단순 상수 키
# ---------------------------------------------------------------------------
USD_KRW_RATE = "usd_krw_rate"

# ---------------------------------------------------------------------------
# 동적 키 빌더
# ---------------------------------------------------------------------------


def current_price_key(ticker: str, market: str) -> str:
    """`fetch_prices_batch`의 원시 시세(해외는 USD) plain float 문자열 캐시 — 내부 호출과 `/stocks` 라우터가 공유한다.
    시장은 대문자로 넘긴다(라우터가 정규화)."""
    return f"{_env_prefix()}price:current:{ticker}:{market}"


def daily_change_key(ticker: str, market: str) -> str:
    """종목 전일 대비 등락률(%) plain float 문자열 캐시(`market_data/daily_change`). 시장은 대문자."""
    return f"{_env_prefix()}price:daychg:{ticker}:{market}"


def daily_change_miss_key(ticker: str, market: str) -> str:
    """등락률을 Naver·Yahoo 모두 못 받은 표식(값 무관) — 요청마다 그 종목만 Yahoo로 다시 불러 공용 서킷에
    실패가 쌓이지 않게 한다(plans/201)."""
    return f"{_env_prefix()}price:daychg_miss:{ticker}:{market}"


def price_miss_key(ticker: str, market: str) -> str:
    """Naver·pykrx·Yahoo가 모두 실패한 현재가 표식(값 무관).

    현재가 키와 분리해 그 키를 읽는 쪽이 표식을 가격으로 오해하지 않게 한다."""
    return f"{_env_prefix()}price:miss:{ticker}:{market}"


def price_miss_suspect_key(scope: str, ticker: str, market: str) -> str:
    """묶음 전체가 실패한 첫 회 표식(값 무관) — `scope`는 현재가 "current" / 기간 수익률 "return{N}y"."""
    return f"{_env_prefix()}price:miss_suspect:{scope}:{ticker}:{market}"


def price_return_key(years: int, ticker: str, market: str) -> str:
    """값이 `PRICE_RETURN_MISS`면 조회 실패 표식(TTL_PRICE_MISS) — `get_historical_returns`만 읽는다."""
    return f"{_env_prefix()}return:{years}y:{ticker}:{market}"


PRICE_RETURN_MISS = "null"


def weekly_krw_returns_key(symbol: str) -> str:
    """심볼별 원화 주간 수익률(`krw_series.fetch_weekly_krw_returns`) — 유저 무관 전역 캐시."""
    return f"{_env_prefix()}weekly_krw_returns:{symbol}"


def etf_index_region_key(ticker: str) -> str:
    return f"{_env_prefix()}etf:index_region:{ticker}"


def etf_profile_key(ticker: str, market: str) -> str:
    return f"{_env_prefix()}etf:profile:{_ETF_PROFILE_VERSION}:{ticker}:{market}"


def candidate_overlap_key(digest: str) -> str:
    """후보·보유 ETF 중복 분석 결과 — 입력(종목 목록+보유 여부)의 해시 단위 전역 캐시(유저 무관).
    목록이 바뀌면 다른 키가 되므로 별도 무효화가 필요 없다."""
    return f"{_env_prefix()}candidate_overlap:{digest}"


def dashboard_summary_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}dashboard_summary:{user_id}"


def dashboard_home_extras_key(user_id: uuid.UUID) -> str:
    """`/dashboard` 전용 부가 필드 — 요약(`dashboard_summary_key`)을 지우는 곳은 이것도 함께 지운다."""
    return f"{_env_prefix()}dashboard_home_extras:{user_id}"


def monthly_trend_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}monthly_trend:{user_id}"


def annual_report_key(user_id: uuid.UUID, year: int) -> str:
    return f"{_env_prefix()}annual_report:{user_id}:{year}"


def dca_analysis_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}dca_analysis:{user_id}"


def challenge_progress_key(user_id: uuid.UUID) -> str:
    """적립 챌린지 목록+진행률 응답(JSON) 캐시 키 — 이번 달(KST)을 넣어 월이 바뀌면 지난달 진행률을 내지 않는다.

    무효화는 이번 달 키만 지우면 된다(지난달 키는 다시 읽히지 않고 TTL로 사라진다).
    """
    return f"{_env_prefix()}challenge_progress:{user_id}:{today_kst().strftime('%Y-%m')}"


def dividend_ticker_summary_key(user_id: uuid.UUID, year: int, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}dividend:by-ticker:{user_id}:{year}:{acct_suffix}"


def dividend_months_key(ticker: str, market: str) -> str:
    return f"{_env_prefix()}dividend:months:v3:{ticker}:{market}"


def dividend_info_key(ticker: str, market: str) -> str:
    return f"{_env_prefix()}dividend:info:v2:{ticker}:{market}"


_BACKTEST_VERSION = "v4"


def backtest_key(user_id: uuid.UUID, param_hash: str) -> str:
    """포트폴리오 백테스트 결과 캐시 키(사용자별). 버전은 무효화 패턴 `backtest:{user_id}:*` 안쪽에 둔다.
    v2: 중간 상장 종목은 상장 전 현금·응답에 계산 품질 안내 필드(plans/212).
    v3: 원화 환산·현금 몫 유지(plans/215).
    v4: 환율을 연준 공표값으로, 목표에 현금이 있으면 현재 보유에도 예수금(plans/216)."""
    return f"{_env_prefix()}backtest:{user_id}:{_BACKTEST_VERSION}:{param_hash}"


def alloc_history_key(user_id: uuid.UUID, months: int, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}alloc_history_{_ALLOC_HISTORY_VERSION}:{user_id}:{months}:{acct_suffix}"


def has_overseas_key(account_id: uuid.UUID) -> str:
    return f"{_env_prefix()}has_overseas:{account_id}"


def overseas_stock_meta_key(ticker: str) -> str:
    """해외 종목 티커 → {name, market} JSON 캐시 키 (동기화 시점 Yahoo 조회 결과 재사용)."""
    return f"{_env_prefix()}overseas_stock_meta:{ticker}"


def technical_signal_key(tickers: tuple[str, ...], session: date) -> str:
    """차트 기술적 지표 스냅샷(일봉) 캐시 키 — 유저 무관 전역 공유. v2: 추세 히스테리시스 밴드 도입.
    v3: 20/60/120일선·웅덩이 단계 추가(스냅샷 모양 변경). v4: 추세 밴드 1%→2%(같은 모양, 추세 값이 달라짐).
    v5: 마지막으로 끝난 미국 거래일(`session`)을 키에 넣는다 — 장 마감 뒤 첫 조회가 새 종가로 다시 계산한다."""
    tickers_part = ",".join(sorted(tickers))
    return f"{_env_prefix()}technical_signal:{_TECHNICAL_SIGNAL_VERSION}:{session.isoformat()}:{tickers_part}"


def usd_krw_on_date_key(day: date) -> str:
    """특정 날짜(또는 직전 거래일) USD/KRW 종가 캐시 키 — 유저 무관 전역 공유."""
    return f"{_env_prefix()}usd_krw_on:{day.isoformat()}"


def usd_krw_history_key() -> str:
    """USD/KRW 1년 일봉 종가 캐시 키 — 유저 무관 전역 공유(환전 계획 위치·변동성 계산용)."""
    return f"{_env_prefix()}usd_krw_history:{_USD_KRW_HISTORY_VERSION}"


def fx_macro_key() -> str:
    """환전 판정 거시 참고값(달러인덱스 이격도·한미 단기 금리차) 캐시 키 — 유저 무관 전역 공유(plans/253)."""
    return f"{_env_prefix()}fx_macro:v1"


def tactical_tilt_key(session: date) -> str:
    """QQQ/SPY 틸트 입력(실질금리·상대강도) 캐시 키 — 유저 무관 전역 공유.
    v2: 마지막으로 끝난 미국 거래일(`session`)을 키에 넣는다 — 장중에 만든 값이 마감 뒤 6시간 남지 않게
    (`technical_signal_key` v5와 같은 이유, plans/129 B4)."""
    return f"{_env_prefix()}tactical_tilt:{_TACTICAL_TILT_VERSION}:{session.isoformat()}"


def tactical_backtest_key(settings_hash: str, years: int) -> str:
    """전술 배분 백테스트 결과 캐시 키 — 비중표+틸트·웅덩이 이동폭 해시가 같으면 유저 간 공유.
    v2: 공격 국면 유지·틸트. v3: 웅덩이 투입·레버리지 자산. v4: 현금 이자·거래비용·평균 비중 고정(plans/69),
    추세 밴드 2%·매크로 반영 옵션(plans/70). v5: 샤프·소르티노를 국채 이자 대비 초과수익으로(plans/212).
    v6: SCHD 선택 자산(상장 전은 VYM 대체, plans/214)."""
    return f"{_env_prefix()}tactical_backtest:{_TACTICAL_BACKTEST_VERSION}:{settings_hash}:{years}"


def kis_amex_master_key() -> str:
    """KIS 아멕스(AMS) 종목마스터 티커 목록 JSON 캐시 키 — 유저 무관 전역 공유."""
    return f"{_env_prefix()}kis_amex_master"


def dividend_summary_key(user_id: uuid.UUID, acct_suffix: str = "all", year: int | None = None) -> str:
    """연간 배당 요약 — 연도(KST)를 키에 넣어 새해 첫 조회가 작년 집계 캐시를 받지 않게 한다."""
    return f"{_env_prefix()}dividend_summary:{user_id}:{acct_suffix}:{year or today_kst().year}"


def portfolio_overview_key(user_id: uuid.UUID, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}portfolio_overview:{user_id}:{acct_suffix}"


def portfolio_overview_lite_key(user_id: uuid.UUID, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}portfolio_overview_lite:{user_id}:{acct_suffix}"


def account_ids_suffix(account_ids: Iterable[uuid.UUID | str] | None) -> str:
    """팩터·프론티어·전략 캐시 키의 계좌 조합 suffix — 정렬해 순서와 무관하게 같은 키를 쓴다(plans/119 B6).

    `portfolio_overview_acct_suffix`와 구분자(`_` vs `-`)가 다르다 — 기존 캐시 키를 그대로 두려고 맞추지 않았다.
    """
    ids = sorted(str(a) for a in account_ids) if account_ids else []
    return "_".join(ids) if ids else "all"


def portfolio_overview_acct_suffix(account_ids: list[uuid.UUID] | None) -> str:
    """계좌 조합을 캐시 키 suffix로 정규화한다 (정렬해 조합 순서와 무관하게 동일 키를 사용)."""
    if not account_ids:
        return "all"
    return "-".join(sorted(str(a) for a in account_ids))


def portfolio_list_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}portfolio_list:{user_id}"


def sync_all_status_key(user_id: uuid.UUID) -> str:
    """ "전체 갱신" 백그라운드 진행 상태(JSON) 저장 키."""
    return f"{_env_prefix()}sync_all:status:{user_id}"


def sync_lock_key(account_id: uuid.UUID) -> str:
    """계좌 동시 sync 방지 분산 락 키 (assets.py/positions.py sync 엔드포인트 공용)."""
    return f"{_env_prefix()}sync_lock:{account_id}"


def exchange_rate_alerts_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}alerts:exchange_rate:{user_id}"


def dividends_positions_key(user_id: uuid.UUID, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}dividends:positions:{user_id}:{acct_suffix}"


def goal_candidate_dividend_yield_key(ticker: str, market: str) -> str:
    """목표 역산 추천 후보 종목의 배당수익률 — ticker+market 단위 전역 캐시(유저 무관).
    큐레이션 유니버스가 유저 간 대부분 겹치므로, 첫 유저의 콜드 계산 이후에는 모든 유저·
    추천 경로(전체/기간별/연령대별)가 재사용해 Naver/Yahoo 실시간 스크래핑 호출을 건너뛴다."""
    return f"{_env_prefix()}goal_candidate_dividend_yield:v2:{ticker}:{market}"


def rebalancing_strategy_key(user_id: uuid.UUID, portfolio_id: uuid.UUID | str, acct_suffix: str) -> str:
    return f"{_env_prefix()}rebalancing_strategy:{user_id}:{portfolio_id}:{acct_suffix}"


def rebalancing_analysis_key(
    user_id: uuid.UUID,
    portfolio_id: uuid.UUID | str,
    acct_suffix: str,
    deposit_override: float | None,
    deposit_delta: float | None = None,
) -> str:
    if deposit_override is not None:
        override_part = str(deposit_override)
    elif deposit_delta is not None:
        override_part = f"delta{deposit_delta}"
    else:
        override_part = "none"
    return f"{_env_prefix()}rebalancing_analysis:{user_id}:{portfolio_id}:{acct_suffix}:{override_part}"


def tax_overseas_key(user_id: uuid.UUID, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}tax:overseas:{user_id}:{acct_suffix}"


def tax_action_items_key(user_id: uuid.UUID, year: int) -> str:
    return f"{_env_prefix()}tax:action_items:{user_id}:{year}"


def tax_overseas_realized_key(user_id: uuid.UUID, year: int, acct_suffix: str = "all") -> str:
    return f"{_env_prefix()}tax:overseas_realized:{user_id}:{year}:{acct_suffix}"


def goal_recommendation_gen_key(user_id: uuid.UUID) -> str:
    """추천 캐시 세대 토큰 — 아래 결과 키들이 이 값을 포함한다(`get_goal_recommendation_generation` 참고)."""
    return f"{_env_prefix()}goal_recommendation_gen:{user_id}"


def goal_recommendation_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation:{user_id}:{gen}"


def goal_recommendation_stale_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation_stale:{user_id}:{gen}"


def goal_recommendation_horizon_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation_horizon:{user_id}:{gen}"


def goal_recommendation_horizon_stale_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation_horizon_stale:{user_id}:{gen}"


def goal_recommendation_age_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation_age:{user_id}:{gen}"


def goal_recommendation_age_stale_key(user_id: uuid.UUID, gen: str) -> str:
    return f"{_env_prefix()}goal_recommendation_age_stale:{user_id}:{gen}"


def economic_indicator_history_key(code: str, months: int) -> str:
    return f"{_env_prefix()}economic:history:{code}:{months}"


def economic_indicator_calendar_key() -> str:
    return f"{_env_prefix()}economic:calendar:upcoming"


def market_signal_latest_key() -> str:
    return f"{_env_prefix()}market:signal:latest:{_MARKET_SIGNAL_VERSION}"


def market_signal_last_level_key() -> str:
    """마지막으로 확정(confirmed)된 composite_level을 저장하는 키.

    등급전환 즉시알림(`check_market_signal_level_change`)과 AUTO 게이트 hysteresis
    (`market_signal_service.get_confirmed_composite_level`)가 공유 — 연속 확인 없이는
    이 값이 바뀌지 않아 두 소비처 모두 flapping을 피한다."""
    return f"{_env_prefix()}market:signal:last_level"


def market_signal_last_notified_level_key() -> str:
    """사용자에게 마지막으로 알린 등급. 확정 등급(`market_signal_last_level_key`)은 5~10분 주기 잡이 먼저 갱신하므로
    그 값과 비교하면 시간당 알림 잡이 변화를 보지 못한다(plans/110 D1)."""
    return f"{_env_prefix()}market:signal:last_notified_level"


def market_signal_change_attempts_key() -> str:
    """등급 변경 알림 재시도 횟수 — "등급:횟수". 수신 채널이 없는 사용자 때문에 끝없이 재시도하지 않게 한다."""
    return f"{_env_prefix()}market:signal:change_attempts"


def market_signal_change_sent_key(user_id: uuid.UUID, old_level: str, new_level: str) -> str:
    """이 등급 변경을 이미 받은 사용자 — 일부만 실패해 재시도할 때 받은 사람에게 다시 보내지 않는다."""
    return f"{_env_prefix()}market:signal:change_sent:{user_id}:{old_level}:{new_level}"


def market_signal_pending_confirmation_key() -> str:
    """raw 레벨이 confirmed와 다를 때, 연속 관측 스트릭(candidate/streak/last_observed_at)을 저장하는 키.

    `CONFIRM_STREAK_REQUIRED`회 연속 관측되면 `market_signal_last_level_key()`로 승격되고 이 키는 삭제된다."""
    return f"{_env_prefix()}market:signal:pending_confirmation"


def factor_analysis_key(user_id: uuid.UUID, acct_suffix: str) -> str:
    return f"{_env_prefix()}factor_analysis:{user_id}:{acct_suffix}"


def factor_analysis_portfolio_key(portfolio_id: uuid.UUID | str) -> str:
    """저장된 포트폴리오 단위 팩터 분석 캐시 — user_id를 포함하지 않으므로
    `invalidate_all_user_caches`의 user_id 패턴 매칭 대상이 아니다(기존부터 그랬음, 이번 변경으로 달라지지 않음)."""
    return f"{_env_prefix()}factor_analysis:portfolio:{portfolio_id}"


def risk_key(user_id: uuid.UUID) -> str:
    # 전체 계좌 기준만 있다 — 접미사 'all'은 기존 키·무효화 패턴과의 호환을 위해 유지
    return f"{_env_prefix()}risk:{user_id}:all"


def insights_key(user_id: uuid.UUID) -> str:
    return f"{_env_prefix()}insights:{user_id}"


def composite_alert_sent_key(user_id: uuid.UUID, day: str) -> str:
    """복합 리스크/시장 신호만으로 리밸런싱 알림이 발송된 유저+일자를 기록하는 키(중복 발송 억제).

    이 신호는 포트폴리오와 무관하게 유저 단위로 동일하게 평가되므로, 유저가 여러
    포트폴리오 알림을 갖고 있어도 하루 1건만 발송하도록 제한한다.
    """
    return f"{_env_prefix()}rebalancing:composite_sent:{user_id}:{day}"


def drift_alert_sent_key(alert_id: uuid.UUID) -> str:
    """리밸런싱 알림이 마지막으로 보낸 이탈 내용(종목별 비중 차이·발송일) — 같은 내용 반복 억제(plans/248)."""
    return f"{_env_prefix()}rebalancing:drift_sent:{alert_id}"


def rebalancing_execute_claim_key(user_id: uuid.UUID, idempotency_key: str) -> str:
    """수동 실행 요청을 선점했음을 기록하는 durable 키 — 사용자별로 분리한다."""
    return f"rebalancing_execute_claim:{user_id}:{idempotency_key}"


def rebalancing_auto_claim_key(alert_id: uuid.UUID, day: str) -> str:
    """AUTO 잡이 알림+KST 일자의 플랜 생성을 선점했음을 기록하는 durable claim 키(`claim_durable`).

    플랜을 실제로 만든 경우에만 유지하고, 게이트 차단·생성 없음·락 경합이면 해제해 기존 재시도 의미를 지킨다.
    단 `auto_execution_time`이 없는 알림은 게이트 차단·생성 없음에도 유지해 "그날 평가 완료" 표시로 쓴다(plans/78 D1).
    배포가 겹친 두 인스턴스가 같은 알림으로 하루 두 번 플랜을 만들지 못하게 한다(plans/61 C1).
    """
    return f"{_env_prefix()}rebalancing:auto_claim:{alert_id}:{day}"


def tax_impact_gate_alert_sent_key(alert_id: uuid.UUID, day: str) -> str:
    """세금영향 게이트로 AUTO 계획 생성이 보류됐다는 알림이 발송된 알림+일자를 기록하는 키(중복 발송 억제).

    5분 간격 job이 매 tick마다 같은 사유로 계속 차단할 수 있어, 알림당 하루 1건만 발송하도록 제한한다.
    """
    return f"{_env_prefix()}rebalancing:tax_gate_sent:{alert_id}:{day}"


def market_signal_gate_alert_sent_key(alert_id: uuid.UUID, day: str) -> str:
    """시장신호 게이트로 AUTO 계획 생성이 보류됐다는 알림이 발송된 알림+일자를 기록하는 키(중복 발송 억제).

    `tax_impact_gate_alert_sent_key`와 동일한 이유(5분 간격 job의 매 tick 재차단) — 알림당 하루 1건만 발송한다.
    """
    return f"{_env_prefix()}rebalancing:market_gate_sent:{alert_id}:{day}"


def stale_snapshot_alert_sent_key(alert_id: uuid.UUID, day: str) -> str:
    """동기화 끊김으로 AUTO 계획 생성이 보류됐다는 알림이 발송된 알림+일자를 기록하는 키(중복 발송 억제)."""
    return f"{_env_prefix()}rebalancing:stale_snapshot_sent:{alert_id}:{day}"


def daily_value_cap_gate_alert_sent_key(user_id: uuid.UUID, day: str) -> str:
    """하루 합산 거래한도 게이트로 AUTO 계획 생성이 보류됐다는 알림이 발송된 유저+일자를 기록하는 키(중복 발송 억제).

    이 게이트는 알림 단위가 아닌 유저 단위로 평가되므로(여러 PER_ACCOUNT 알림이 같은 날 같은 상한에
    걸릴 수 있음), `tax_impact_gate_alert_sent_key`/`market_signal_gate_alert_sent_key`와 달리
    alert_id가 아닌 user_id로 dedup한다 — 유저당 하루 1건만 발송한다.
    """
    return f"{_env_prefix()}rebalancing:daily_cap_gate_sent:{user_id}:{day}"


def monthly_report_sent_key(user_id: uuid.UUID, report_month: str) -> str:
    """월간 리포트가 발송된 유저+대상월(YYYY-MM)을 기록하는 키 — 재시작·misfire 재실행 시 중복 발송 억제."""
    return f"{_env_prefix()}monthly_report:sent:{user_id}:{report_month}"


def goal_achieved_sent_key(user_id: uuid.UUID, alert_type: str, scope: str) -> str:
    """목표 달성 알림을 보낸 유저+목표를 기록하는 키 — scope는 목표 금액(연간 목표는 `연도:금액`).

    목표 금액을 바꾸면 키가 달라져 새 목표 달성 시 다시 알린다."""
    return f"{_env_prefix()}goal_achieved:sent:{user_id}:{alert_type}:{scope}"


def fx_history_key(broker: str, user_id: uuid.UUID, account_id: uuid.UUID, linked: str | None) -> str:
    """확정 저장한 환전 내역(`app_state`). 연결한 증권사 계좌가 바뀌면 다시 읽게 그 식별값(`linked`)의 해시를 넣는다.

    user_id가 들어가야 탈퇴 때 함께 지워진다(auth.py).
    """
    digest = hashlib.sha256((linked or "").encode()).hexdigest()[:12]
    return f"{broker}_fx_history:{user_id}:{account_id}:{digest}"


async def get_cached_json(cache: CacheStoreType, key: str) -> Any:
    """캐시에서 JSON을 조회한다. 캐시 미스나 파싱 오류 시 None 반환."""
    if cache is None:
        return None
    import contextlib
    import json

    with contextlib.suppress(json.JSONDecodeError, TypeError):
        cached = await cache.get(key)
        if cached:
            return json.loads(cached)
    return None


async def set_cached_json(cache: CacheStoreType, key: str, value: object, ttl: int) -> None:
    """캐시에 JSON으로 직렬화해 저장한다."""
    if cache is None:
        return
    import json

    await cache.setex(key, ttl, json.dumps(value, ensure_ascii=False, allow_nan=False))


async def get_goal_recommendation_generation(cache: CacheStoreType, user_id: uuid.UUID) -> str:
    """현재 추천 캐시 세대를 반환한다(없으면 새로 만든다).

    추천 계산은 수십 초 걸리므로, 계산 도중 설정이 저장돼 키를 지워도 끝난 옛 계산이 옛 설정 결과를
    다시 써 넣었다(저장 직후 재요청은 그 계산의 single-flight 락을 기다려 옛 결과를 받기도 함).
    결과 키에 세대를 넣고 무효화는 세대를 바꾸게 해, 옛 계산은 아무도 읽지 않는 옛 세대 키에만 쓰게 한다.
    호출부는 **설정을 읽기 전에** 세대를 잡아야 한다 — 설정 읽기 뒤에 잡으면 그 사이 저장된 새 세대 키에
    옛 설정 결과가 들어간다. 축출·재시작 후 옛 세대와 겹치지 않도록 고정 기본값 대신 랜덤 값을 쓴다.
    """
    candidate = uuid.uuid4().hex
    if cache is None:
        return candidate
    key = goal_recommendation_gen_key(user_id)
    gen = await cache.get(key)
    if gen:
        return gen
    await cache.set(key, candidate, nx=True, ex=TTL_GOAL_RECOMMENDATION_GEN)
    return await cache.get(key) or candidate
