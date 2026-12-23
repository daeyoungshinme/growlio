"""외부 소스(Yahoo Finance, Naver)에서 배당 정보를 수집하는 동기 함수들.

모든 함수는 동기(sync)이며 asyncio run_in_executor로 호출한다.
`dividend/fetcher.py`의 비동기 폴백 체인이 이 모듈의 함수들을 소스별로 호출한다.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

import requests
import structlog

from app.utils.circuit_breaker import yahoo_circuit
from app.utils.kst import today_kst
from app.utils.naver_retry import NAVER_FAILURES, log_naver_failure, naver_get_json

logger = structlog.get_logger()


def _zero_div() -> dict:
    return {"dps": 0.0, "dividend_yield": 0.0}


def _failed_div() -> dict:
    """조회 실패 — 값은 0이지만 "배당 없음"과 구분한다(`fetch_failed`). 결과를 캐시하는 호출부가 확인한다."""
    return {**_zero_div(), "fetch_failed": True}


def _zero_div_with_months() -> dict:
    return {"dps": 0.0, "dividend_yield": 0.0, "dividend_months": []}


_CAPITAL_GAIN_OUTLIER_MULTIPLE = 2.5  # 최댓값이 나머지 median의 이 배수 이상이면 자본이득분배로 간주


def _exclude_capital_gain_outlier(ticker: Any) -> float | None:
    """trailing 12개월 분배 이력에서 자본이득분배로 추정되는 이상치 1건을 제외한 합계를 반환.

    레버리지/파생상품 ETF(QLD 등)는 소액 정기배당과 별개로 연 1회 자본이득분배를 지급하는데,
    yfinance는 이를 구분하지 않고 trailingAnnualDividendRate에 합산해 배당수익률을 부풀린다.
    분배 건수가 2건 미만이거나 뚜렷한 이상치가 없으면 None(보정 불필요)을 반환한다.
    """
    try:
        divs = ticker.dividends
        if divs is None or len(divs) == 0:
            return None
        cutoff = today_kst() - timedelta(days=365)
        recent = [float(v) for ts, v in divs.items() if hasattr(ts, "date") and ts.date() >= cutoff and float(v) > 0]
        if len(recent) < 2:
            return None
        med = statistics.median(recent)
        largest = max(recent)
        if med <= 0 or largest < med * _CAPITAL_GAIN_OUTLIER_MULTIPLE:
            return None
        remaining = recent.copy()
        remaining.remove(largest)
        return round(sum(remaining), 4)
    except Exception as e:
        # 보정 실패 시 None(=보정 없이 원본 배당률 사용)으로 폴백 — 배당 동기화 자체는 계속 진행
        logger.debug("capital_gain_outlier_check_failed", error=str(e), exc_type=type(e).__name__)
        return None


def sync_yahoo_dividend_info(yahoo_symbol: str) -> dict:
    """trailingAnnualDividendRate(TTM 주당 배당금)를 DPS로 사용.
    yield는 trailingAnnualDividendYield 우선, forward dividendYield 폴백.
    """
    import yfinance as yf

    if not yahoo_circuit.is_available():
        return {"ex_dividend_date": None, **_failed_div()}

    try:
        ticker = yf.Ticker(yahoo_symbol)
        info = ticker.info
        trailing_yld = float(info.get("trailingAnnualDividendYield") or 0)
        # Yahoo는 forward dividendYield를 퍼센트(0.44 = 0.44%)로 준다(trailing은 소수).
        # 0.3 휴리스틱에 맡기면 0.3% 미만 종목이 100배로 부풀므로 항상 /100.
        forward_yld = float(info.get("dividendYield") or 0) / 100

        # trailing이 한국 종목에서 decimal(0.027) 대신 percentage(2.7)로 오는 사례 보정
        # 현실적인 배당수익률 상한을 30%로 설정 (0.3 초과 = 단위 오류로 판단)
        if trailing_yld > 0.3:
            logger.warning("yahoo_yield_percentage_corrected", symbol=yahoo_symbol, raw_yld=trailing_yld)
            trailing_yld = trailing_yld / 100
        yld = trailing_yld if trailing_yld > 0 else forward_yld

        trailing_dps = float(info.get("trailingAnnualDividendRate") or 0)
        last_price = float(info.get("currentPrice") or info.get("regularMarketPrice") or 0)

        recurring_dps = _exclude_capital_gain_outlier(ticker)
        if recurring_dps is not None and last_price > 0:
            logger.info(
                "yahoo_dividend_outlier_excluded",
                symbol=yahoo_symbol,
                original_dps=trailing_dps,
                recurring_dps=recurring_dps,
            )
            trailing_dps = recurring_dps
            yld = round(recurring_dps / last_price, 6)

        # DPS가 주가 대비 50% 초과이면 단위 오류로 판단
        if trailing_dps > 0 and last_price > 0 and trailing_dps / last_price > 0.5:
            logger.warning(
                "yahoo_dps_unit_corrected",
                symbol=yahoo_symbol,
                raw_dps=trailing_dps,
                price=last_price,
            )
            trailing_dps = trailing_dps / 100

        dps = round(trailing_dps, 2) if trailing_dps > 0 else round(last_price * yld, 2)
        yahoo_circuit.record_success()
        return {"dividend_yield": yld, "dps": dps, "ex_dividend_date": None}
    except Exception as e:
        logger.warning("yahoo_dividend_info_failed", symbol=yahoo_symbol, error=str(e))
        yahoo_circuit.record_failure()
        return {"ex_dividend_date": None, **_failed_div()}


def fetch_naver_etf_analysis(ticker: str) -> dict:
    """Naver Finance 모바일 API(etfAnalysis) 원본 JSON 조회 — 배당·추종지수 판별이 공유하는 소스."""
    return naver_get_json(ticker, "etfAnalysis")


def sync_naver_etf_dividend_info(ticker: str) -> dict:
    """Naver Finance 모바일 API(etfAnalysis)로 국내 ETF TTM 분배율·DPS·배당월 조회.

    ETF 전용 주소라 일반주는 404다 — `not_etf`로 알려 호출부가 종목코드로 ETF를 추측하지 않게 한다.
    """
    try:
        data = fetch_naver_etf_analysis(ticker)
        div = data.get("dividend") or {}
        if not div:
            return _zero_div_with_months()

        yield_pct = float(div.get("dividendYieldTtm") or 0)
        dps = float(div.get("dividendPerShareTtm") or 0)

        months_raw = div.get("dividendMonthThisYear") or ""
        months: list[int] = []
        if months_raw:
            for part in str(months_raw).split(","):
                part = part.strip()
                if part.isdigit():
                    months.append(int(part))

        logger.info("naver_etf_dividend_fetched", ticker=ticker, dps=dps, yield_pct=yield_pct)
        return {
            "dps": dps,
            "dividend_yield": yield_pct / 100.0,
            "dividend_months": months,
        }
    except NAVER_FAILURES as exc:
        if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 404:
            return {**_zero_div_with_months(), "not_etf": True}
        log_naver_failure("naver_etf_dividend", ticker, exc)
        return {**_failed_div(), "dividend_months": []}


def sync_naver_etf_index_region(ticker: str) -> str | None:
    """Naver Finance 모바일 API(etfAnalysis)의 국가별 편입비중(`countryPortfolioList`)으로
    ETF가 추종하는 지수의 지역(DOMESTIC/OVERSEAS)을 판별한다.

    국내(KR) 비중이 50% 미만이면 해외지수 추종으로 본다. 이 API는 ETF 전용이라 개별 종목이거나
    조회에 실패하면 `None`을 반환한다 — 호출측은 `resolve_index_region`의 기존 폴백(시장구분 →
    큐레이션 목록 → 기본값 DOMESTIC)으로 넘어가면 된다.
    """
    try:
        data = fetch_naver_etf_analysis(ticker)
        countries = data.get("countryPortfolioList") or []
        if not countries:
            return None
        kr_weight = next(
            (float(c.get("weight") or 0) for c in countries if c.get("detailTypeCode") == "KR"),
            0.0,
        )
        result = "DOMESTIC" if kr_weight >= 50.0 else "OVERSEAS"
        logger.info("naver_etf_index_region_fetched", ticker=ticker, kr_weight=kr_weight, result=result)
        return result
    except NAVER_FAILURES as exc:
        log_naver_failure("naver_etf_index_region", ticker, exc)
        return None


# 배당락일 → 지급월 규칙(plans/246). Yahoo는 지급일 이력을 주지 않는다 —
# calendar의 다음 지급일이 없으면 이 규칙으로 옮긴다
PAYMENT_RULE_US = "us"  # 배당락 며칠 뒤 같은 달(VOO·SCHD·SPYG·DBC 실측). UIT 구조만 다음 달 말
PAYMENT_RULE_KR_ETF = "kr_etf"  # 월말 기준일 → 다음 달 초 지급
PAYMENT_RULE_KR_STOCK = "kr_stock"  # 결산 4월 · 분기 말 기준 약 50일 뒤 · 개편된 기준일은 다음 달
PAYMENT_RULE_DEFAULT = PAYMENT_RULE_KR_ETF  # 종류를 모를 때(Naver 장애) — 예전 "배당락 + 1개월"과 같다
# 분배가 배당락 다음 달 말인 신탁형(UIT) ETF — 나머지 미국 ETF는 같은 달에 준다
_US_UIT_SYMBOLS = frozenset({"SPY", "DIA", "MDY", "QQQ"})
_RECENT_SCHEDULE_DAYS = 350
_US_MONTH_END_DAY = 29


def _shift_month(month: int, months: int) -> int:
    return (month - 1 + months) % 12 + 1


def payment_months(
    ex_dates: list[date], rule: str, *, symbol: str = "", calendar_offset: int | None = None
) -> list[int]:
    """배당락일 목록 → 지급월(순수). calendar에서 배당락·지급일 차이를 알면(미국 개별주) 그것을 쓴다.

    국내 일반주: 12월 배당락은 결산 배당이라 4월, 3·6·9월은 분기 말 기준이라 약 50일 뒤(+2, 삼성전자 5·8·11월),
    그 밖의 달은 배당 개편으로 기준일을 옮긴 경우라 다음 달(SK하이닉스 8/31 → 9/30). 연 1회이고 1~3월
    배당락이면 주총 뒤 결산 배당이라 4월(대한항공 3/30).
    """
    if not ex_dates:
        return []
    # 최근 배당락일부터 1년 안만 — 2년을 합치면 기준일을 옮긴 종목(SK하이닉스 3·6·9·12월 → 2·5·8·11월)이
    # 두 일정을 다 가져 7개월이 된다. 350일이라 작년 같은 회차는 빠진다
    latest = max(ex_dates)
    ex_dates = [d for d in ex_dates if d > latest - timedelta(days=_RECENT_SCHEDULE_DAYS)]
    if calendar_offset is not None:
        return sorted({_shift_month(d.month, calendar_offset) for d in ex_dates})
    if rule == PAYMENT_RULE_US:
        if symbol.split(".")[0].upper() in _US_UIT_SYMBOLS:
            return sorted({_shift_month(d.month, 1) for d in ex_dates})
        # 며칠 뒤 지급이라 월말 배당락은 다음 달로 넘어간다(JEPI 12/31 → 1월, VOO 2025-06-30 → 7/2)
        return sorted({_shift_month(d.month, 1 if d.day >= _US_MONTH_END_DAY else 0) for d in ex_dates})
    if rule != PAYMENT_RULE_KR_STOCK:
        return sorted({_shift_month(d.month, 1) for d in ex_dates})
    annual = len(ex_dates) <= 1
    months: set[int] = set()
    for d in ex_dates:
        if d.month == 12 or (annual and d.month <= 3):
            months.add(4)
        elif d.month in (3, 6, 9):
            months.add(_shift_month(d.month, 2))
        else:
            months.add(_shift_month(d.month, 1))
    return sorted(months)


def sync_fetch_dividend_months(yahoo_symbol: str, rule: str = PAYMENT_RULE_DEFAULT) -> list[int] | None:
    """과거 2년 배당락일에서 지급월 추출 — calendar의 배당락·지급일 차이, 없으면 `rule`(`payment_months`).

    조회 실패(서킷 차단·예외)는 None — 빈 목록("배당 이력 없음")과 구분해야 호출부가 실패를 7일 동안
    굳히지 않는다(plans/243).
    """
    import yfinance as yf
    from yfinance.exceptions import YFPricesMissingError

    if not yahoo_circuit.is_available():
        return None

    try:
        t = yf.Ticker(yahoo_symbol)

        offset_months: int | None = None  # calendar에 배당락·지급일이 둘 다 있을 때만(미국 개별주)
        try:
            cal = t.calendar or {}
            ex_date = cal.get("Ex-Dividend Date")
            pay_date = cal.get("Dividend Date")
            if ex_date and pay_date:
                ex_m = ex_date.month if hasattr(ex_date, "month") else int(str(ex_date)[5:7])
                pay_m = pay_date.month if hasattr(pay_date, "month") else int(str(pay_date)[5:7])
                offset_months = (pay_m - ex_m) % 12
        except Exception as e:
            logger.warning("yfinance_calendar_parse_failed", symbol=yahoo_symbol, error=str(e))

        # `t.dividends`는 연결 실패·차단을 예외 없이 빈 이력으로 돌려준다(yfinance `raise_errors=False`) — 그러면
        # 실패가 "배당 이력 없음"으로 7일 굳는다. 이력을 직접 받아 연결 실패는 예외로 받는다(plans/245)
        try:
            hist = t.history(period="5y", raise_errors=True)
        except YFPricesMissingError:
            # Yahoo가 응답했는데 시세가 없다(상장폐지·Yahoo에 없는 종목) — 장애가 아니니 "이력 없음"으로 길게 기억한다
            return []
        if hist is None or hist.empty:
            return None  # 예외 없이 빈 응답 — 판단할 수 없어 실패로 둔다
        divs = hist["Dividends"] if "Dividends" in hist.columns else None
        divs = divs[divs != 0] if divs is not None else None
        if divs is None or len(divs) == 0:
            yahoo_circuit.record_success()
            return []
        cutoff_year = today_kst().year - 2
        ex_dates = [
            date(ts.year, ts.month, ts.day) for ts in divs.index if hasattr(ts, "year") and ts.year >= cutoff_year
        ]
        yahoo_circuit.record_success()
        return payment_months(ex_dates, rule, symbol=yahoo_symbol, calendar_offset=offset_months)
    except Exception as e:
        logger.warning("yfinance_dividend_months_failed", symbol=yahoo_symbol, error=str(e))
        yahoo_circuit.record_failure()
        return None
