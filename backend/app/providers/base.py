"""금융 데이터 제공자 추상 인터페이스."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from app.core.config import settings
from app.utils.kst import today_kst

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache_store import CacheStore
    from app.models.asset import AssetAccount

# 계좌 1건 동기화(잔고+포지션 조회)의 전체 상한 — 초과 시 ProviderNetworkError.
# 브로커 API 다중 왕복(토큰 갱신·국내/해외 분리 조회 등)을 감안한 값.
SYNC_TIMEOUT_SECONDS = 50.0


@dataclass
class Position:
    ticker: str
    name: str
    market: str
    qty: float  # 토스·수동 계좌는 소수점 주식(0.5주 등)이 있다 — int로 자르면 평가액이 0이 된다
    avg_price: float  # 항상 KRW
    current_price: float  # 항상 KRW
    currency: str  # KRW | USD (원본 통화)
    value_krw: float = 0.0
    pnl: float = 0.0
    pnl_pct: float = 0.0
    avg_price_usd: float | None = None  # 해외 종목 원본 USD 평단가 (표시용)
    usd_rate: float | None = None  # 평단가 환산에 사용한 환율 (표시용)


@dataclass
class BalanceResult:
    positions: list[Position] = field(default_factory=list)
    total_value_krw: float = 0.0
    deposit_krw: float = 0.0  # 예수금 (KRW)
    # 해외 예수금 (원화 환산 전). None = 미확인(해외 조회 실패/미조회 → 기존 DB 값 유지),
    # 숫자 = 확정값(0도 그대로 반영해 stale 값을 지움)
    deposit_foreign: float | None = None
    # 미수 없는 현재 주문가능 현금(KRW). 리밸런싱 FULL 매수 예산 clamp 전용 —
    # KIS get_orderable_cash()와 대칭. 미제공 시 None (호출부가 deposit_krw로 폴백)
    orderable_krw: float | None = None
    # False = 해외 잔고 조회 실패(미확인). positions에 해외 종목이 빠져 있으므로 asset_service가
    # 기존 해외(비KRW) 포지션을 지우지 않고 보존한다. 해외 조회가 없는 소스는 기본 True.
    overseas_known: bool = True
    # True = total_value_krw에 account.deposit_usd 환산분이 이미 들어 있다(수기 계좌 — deposit_foreign을 일부러
    # None으로 두지만 미확인이 아니다). False면 deposit_foreign=None일 때 asset_service가 유지한 달러 예수금을 더한다
    usd_deposit_in_total: bool = False
    invested_krw: float = 0.0  # 매입금액
    pnl_krw: float = 0.0  # 평가손익
    usd_krw_rate: float = field(default_factory=lambda: settings.usd_krw_fallback_rate)
    extra: dict[str, Any] = field(default_factory=dict)


def raw_krw_to_position(p: dict[str, Any]) -> Position:
    """원화(KRW) 원본 포지션 dict를 Position으로 변환하는 공용 헬퍼.

    KIS/Kiwoom 모두 원화 종목 변환 로직이 거의 동일했던 것을 공용화한 것.
    """
    qty = float(p.get("qty", 0))
    current_price = float(p.get("current_price", 0))
    return Position(
        ticker=p["ticker"],
        name=p["name"],
        market=p["market"],
        qty=qty,
        avg_price=float(p.get("avg_price", 0)),
        current_price=current_price,
        currency="KRW",
        value_krw=float(p.get("value_krw", 0)) or current_price * qty,
    )


def raw_usd_to_position(p: dict[str, Any], usd_krw_rate: float) -> Position:
    """USD 원본 해외 포지션 dict를 KRW 환산 Position으로 변환하는 공용 헬퍼.

    avg_price/current_price는 KRW로 환산해 저장하되, avg_price_usd/usd_rate에
    원본 USD 값과 환산에 사용한 환율을 표시용으로 보존한다. KIS/Kiwoom 공용.
    """
    avg_usd = float(p.get("avg_price", 0))
    cur_usd = float(p.get("current_price", 0))
    qty = float(p.get("qty", 0))
    return Position(
        ticker=p["ticker"],
        name=p["name"],
        market=p["market"],
        qty=qty,
        avg_price=avg_usd * usd_krw_rate,
        current_price=cur_usd * usd_krw_rate,
        currency="USD",
        value_krw=float(p.get("value_krw", cur_usd * usd_krw_rate * qty)),
        avg_price_usd=avg_usd,
        usd_rate=usd_krw_rate,
    )


def raw_to_position(p: dict[str, Any], usd_krw_rate: float) -> Position:
    """원본 포지션 dict(KRW/USD)를 Position으로 변환하는 공용 진입점.

    ticker/market을 정규화(strip+upper)한다 — 수동입력(schemas/asset.py의
    ManualPosition.ticker_not_empty)과 동일한 규칙. 브로커 원본 응답은 이 정규화가
    없으면(특히 키움처럼 고정폭 필드를 쓰는 API) 트레일링 공백이 섞여 들어와
    position_aggregator.py의 "{ticker}-{market}" 매칭 키가 수동입력/타 계좌 포지션과
    어긋난다.

    p["currency"]로 KRW/USD를 분기해 raw_krw_to_position/raw_usd_to_position을 호출한다.
    """
    p = {**p, "ticker": str(p["ticker"]).strip().upper(), "market": str(p["market"]).strip().upper()}
    if p.get("currency") == "USD":
        return raw_usd_to_position(p, usd_krw_rate)
    return raw_krw_to_position(p)


@dataclass(frozen=True)
class BrokerCashEvent:
    """증권사 거래내역에서 고른 입출금·배당·이자 한 건(plans/203). amount는 원래 통화, 항상 양수.

    broker_key는 증권사 행의 안정 필드 해시 — 같은 거래를 다시 받아도 같은 값이라 장부가 중복을 막는다.
    """

    kind: str  # DEPOSIT | WITHDRAWAL | DIVIDEND | INTEREST
    day: date
    amount: float
    currency: str  # KRW | USD
    broker_key: str
    ticker: str | None = None
    ticker_name: str | None = None
    fx_rate: float | None = None  # 증권사가 준 환율(달러 행). 없으면 그날 종가 환율로 환산한다
    is_cancellation: bool = False


@dataclass(frozen=True)
class FxConversion:
    """원화↔달러 환전 한 건(plans/228). 금액은 항상 양수."""

    side: str  # BUY(원화→달러) | SELL(달러→원화) | CANCEL
    usd: float
    krw: float


class BrokerProvider(ABC):
    """증권사 동기화 공통 인터페이스.

    구현체는 SyncError 계층 예외만 raise해야 한다. 증권사별 내부 예외는 내부에서 변환.
    """

    PROVIDER_ID: str = ""
    PROVIDER_NAME: str = ""

    @abstractmethod
    async def sync(
        self,
        account: AssetAccount,
        db: AsyncSession,
        cache: CacheStore | None,
    ) -> BalanceResult:
        """잔고·보유종목을 조회해 BalanceResult를 반환한다."""

    async def fetch_cash_events(
        self,
        account: AssetAccount,
        db: AsyncSession,
        cache: CacheStore | None,
        start: date,
        end: date,
    ) -> list[BrokerCashEvent]:
        """기간(양끝 포함, KST) 안의 입출금·배당·이자. `constants.TX_IMPORT_DATA_SOURCES`에 든 증권사만 구현한다."""
        raise NotImplementedError

    async def fetch_fx_conversions(
        self, account: AssetAccount, db: AsyncSession, cache: CacheStore | None
    ) -> list[FxConversion]:
        """계좌 전체 환전 내역(시간순). `constants.FX_HISTORY_DATA_SOURCES`에 든 증권사만 구현한다."""
        raise NotImplementedError


def combine_domestic_overseas(
    domestic: dict[str, Any],
    overseas: dict[str, Any],
    enriched_overseas_positions: list[dict[str, Any]],
    usd_krw_rate: float,
    source: str,
    **extra_fields: Any,
) -> BalanceResult:
    """KIS·키움·메리츠 공용 — 국내 잔고 + 해외 잔고(USD)를 원화로 합산한 BalanceResult.

    `enriched_overseas_positions`는 `enrich_overseas_positions`를 거친 해외 포지션(value_usd 포함).
    해외 조회가 실패(`overseas["ok"] is False`)하면 deposit_foreign=None·overseas_known=False라
    asset_service가 기존 deposit_usd를 유지한다. 해외 수량은 소수일 수 있다(메리츠 소수점 보유) —
    int로 자르지 않는다. `extra_fields`는 BalanceResult에 그대로 넘긴다(키움 orderable_krw 등).
    """
    overseas_value_krw = overseas["total_value_usd"] * usd_krw_rate
    overseas_deposit_krw = (overseas["deposit_usd"] or 0.0) * usd_krw_rate
    overseas_invested_krw = sum(
        float(p.get("avg_price", 0)) * float(p.get("qty", 0)) * usd_krw_rate for p in overseas["positions"]
    )
    all_raw = domestic["positions"] + [
        {**p, "value_krw": p["value_usd"] * usd_krw_rate} for p in enriched_overseas_positions
    ]
    stock_value_krw = domestic["total_value_krw"] + overseas_value_krw
    total_invested = domestic["invested_krw"] + overseas_invested_krw
    overseas_known = overseas.get("ok") is not False
    return BalanceResult(
        positions=[raw_to_position(p, usd_krw_rate) for p in all_raw],
        total_value_krw=stock_value_krw + domestic["deposit_krw"] + overseas_deposit_krw,
        deposit_krw=domestic["deposit_krw"],
        deposit_foreign=overseas["deposit_usd"] if overseas_known else None,
        overseas_known=overseas_known,
        invested_krw=total_invested,
        pnl_krw=stock_value_krw - total_invested,
        usd_krw_rate=usd_krw_rate,
        extra={"source": source, "snapshot_date": today_kst()},
        **extra_fields,
    )
