"""도메인 상수 Enum — 모델/서비스 전반의 매직 스트링을 중앙화."""

from enum import StrEnum


class AssetType(StrEnum):
    BANK_ACCOUNT = "BANK_ACCOUNT"
    DEPOSIT = "DEPOSIT"
    STOCK_KIS = "STOCK_KIS"
    STOCK_KIWOOM = "STOCK_KIWOOM"
    STOCK_TOSS = "STOCK_TOSS"
    STOCK_MERITZ = "STOCK_MERITZ"
    STOCK_OTHER = "STOCK_OTHER"
    CASH_OTHER = "CASH_OTHER"
    CASH_STOCK = "CASH_STOCK"
    OTHER = "OTHER"
    REAL_ESTATE = "REAL_ESTATE"


class DataSource(StrEnum):
    MANUAL = "MANUAL"
    KIS_API = "KIS_API"
    KIWOOM_API = "KIWOOM_API"
    TOSS_API = "TOSS_API"
    MERITZ_API = "MERITZ_API"


class TransactionType(StrEnum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    DIVIDEND = "DIVIDEND"
    # 예금·적금·CMA·발행어음 등 이자 수령 — 금융소득 종합과세(2,000만) 판정용.
    # 입출금 흐름(수익률 계산)에는 포함되지 않는다
    INTEREST = "INTEREST"


class TradeSide(StrEnum):
    """수기 매매 기록(TradeRecord) 방향 — 현금흐름 TransactionType과 별개."""

    BUY = "BUY"
    SELL = "SELL"


class PortfolioBaseType(StrEnum):
    STOCK_ONLY = "STOCK_ONLY"
    TOTAL_ASSETS = "TOTAL_ASSETS"


class GoalRiskTolerance(StrEnum):
    CONSERVATIVE = "CONSERVATIVE"
    BALANCED = "BALANCED"
    AGGRESSIVE = "AGGRESSIVE"


class AgeGroup(StrEnum):
    """연령대별 목표 역산 추천 전용 — 사용자가 정확한 생년월일 대신 10년 단위 연령대를 직접 선택한다."""

    TWENTIES = "TWENTIES"
    THIRTIES = "THIRTIES"
    FORTIES = "FORTIES"
    FIFTIES = "FIFTIES"
    SIXTIES_PLUS = "SIXTIES_PLUS"


class AccountTaxType(StrEnum):
    GENERAL = "GENERAL"
    ISA = "ISA"
    PENSION_SAVINGS = "PENSION_SAVINGS"
    IRP = "IRP"
    OVERSEAS_DEDICATED = "OVERSEAS_DEDICATED"


class IsaType(StrEnum):
    GENERAL = "GENERAL"  # 일반형 — 비과세 한도 200만원
    PREFERENTIAL = "PREFERENTIAL"  # 서민형·농어민형 통합 — 비과세 한도 400만원


class IncomeBracket(StrEnum):
    """연금저축/IRP 세액공제율 분기용 소득 구간 — 금액 자체는 저장하지 않는다(민감정보 최소화).

    총급여 5,500만원(종합소득 4,500만원) 이하 16.5%, 초과 13.2% (조세특례제한법 §59의3, 2023년 귀속~).
    """

    UNDER_55M = "UNDER_55M"
    OVER_55M = "OVER_55M"


class InvestmentHorizon(StrEnum):
    SHORT_TERM = "SHORT_TERM"
    MID_TERM = "MID_TERM"
    LONG_TERM = "LONG_TERM"


class AssetClass(StrEnum):
    """목표 역산 추천 후보 종목의 자산군 — 기간별(단기/중기/장기) 추천 시 후보 필터링에 사용."""

    EQUITY = "EQUITY"
    BOND = "BOND"
    CASH = "CASH"


class IndexRegion(StrEnum):
    """목표 역산 추천 후보 ETF/주식이 추종하는 지수의 지역 — 상장거래소와는 별개 개념.

    예: `133690 TIGER 미국나스닥100`은 KRX(국내) 상장이지만 나스닥100(해외) 지수를 추종한다.
    세제유형별(ISA/연금저축/IRP는 해외지수, 일반은 국내지수) 후보 선호도 필터링에 사용된다.
    """

    DOMESTIC = "DOMESTIC"
    OVERSEAS = "OVERSEAS"
