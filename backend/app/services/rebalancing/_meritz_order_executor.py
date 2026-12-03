"""메리츠 리밸런싱 주문 실행 — 국내주식·미국주식 (plans/166 배치 B). 수동 실행 전용(`AUTO_EXECUTABLE_ASSET_TYPES`)."""

from __future__ import annotations

from app.core.job_runner import report_handled_failure
from app.kis.exchange_master import resolve_kis_overseas_market
from app.kis.order import is_overseas_market
from app.meritz.balance import get_domestic_balance as meritz_get_domestic_balance
from app.meritz.balance import get_overseas_balance as meritz_get_overseas_balance
from app.meritz.balance import get_overseas_orderable_usd as meritz_get_overseas_orderable_usd
from app.meritz.constants import OVERSEAS_ORDER_VENDORS
from app.meritz.order import place_domestic_order, place_overseas_order
from app.schemas.rebalancing import ExecutionOrderItem, OrderResult
from app.services.rebalancing._broker_order_flow import BrokerOrderOps, OverseasFunding
from app.services.rebalancing._order_executor_common import execute_single_order, snap_domestic_limit_price


async def load_exchange_vendors(
    orders: list[ExecutionOrderItem], access_token: str, cache
) -> dict[tuple[str, str], str]:
    """해외 주문 (티커, 저장된 시장) → 메리츠 거래소 벤더 코드.

    NYSE Arca ETF(VOO·SCHD 등)는 앱에 "NYSE"로 저장되지만 메리츠는 AMEX(0066)로 분류한다(실측). 이미 보유한 종목은
    잔고가 준 코드를 쓰고, 없으면 KIS 아멕스 마스터로 보정한다. 매핑이 없는 거래소는 빠진다(주문 거부).
    """
    overseas = [o for o in orders if is_overseas_market(o.market)]
    if not overseas:
        return {}
    held: dict[str, str] = {}
    try:
        balance = await meritz_get_overseas_balance(access_token)
        held = {p["ticker"]: p["exchange_vendor"] for p in balance["positions"]}
    except Exception as exc:
        report_handled_failure("meritz_exchange_vendor_balance_failed", exc)
    vendors: dict[tuple[str, str], str] = {}
    for order in overseas:
        vendor = held.get(order.ticker)
        if vendor is None:
            market = await resolve_kis_overseas_market(order.ticker, order.market, cache)
            vendor = OVERSEAS_ORDER_VENDORS.get(market.upper())
        if vendor is not None:
            vendors[(order.ticker, order.market)] = vendor
    return vendors


async def _execute_meritz_single_order(
    order: ExecutionOrderItem, access_token: str, vendors: dict[tuple[str, str], str]
) -> OrderResult:
    order = snap_domestic_limit_price(order)

    async def _place() -> dict:
        if is_overseas_market(order.market):
            return await place_overseas_order(
                access_token,
                side=order.side,
                ticker=order.ticker,
                exchange_vendor=vendors.get((order.ticker, order.market)),
                quantity=order.quantity,
                order_type=order.order_type,
                limit_price=order.limit_price,
            )
        return await place_domestic_order(
            access_token,
            side=order.side,
            ticker=order.ticker,
            quantity=order.quantity,
            order_type=order.order_type,
            limit_price=order.limit_price,
        )

    return await execute_single_order(order, _place, False, log_prefix="meritz_order")


def meritz_ops(
    access_token: str, vendors: dict[tuple[str, str], str], *, pending_sell_usd: float = 0.0
) -> BrokerOrderOps:
    async def _overseas_funding() -> OverseasFunding:
        # 달러로만 판정한다(사용자 결정) — 통합증거금 계좌의 원화 여력은 세지 않는다. 결제 전 해외 매도 대금은 더한다
        usd = float(await meritz_get_overseas_orderable_usd(access_token)) + max(0.0, pending_sell_usd)
        return OverseasFunding(usd=usd, krw_order=False)

    async def _budget() -> float:
        balance = await meritz_get_domestic_balance(access_token)
        return float(balance.get("orderable_krw") or balance.get("deposit_krw") or 0.0)

    return BrokerOrderOps(
        place=lambda order: _execute_meritz_single_order(order, access_token, vendors),
        domestic_balance=lambda: meritz_get_domestic_balance(access_token),
        overseas_balance=lambda: meritz_get_overseas_balance(access_token),
        domestic_buy_budget=_budget,
        # 잔고의 AMEX가 "US" 센티널이라(meritz/constants.py) 시장까지 키에 넣으면 보유 0으로 오판한다
        overseas_position_key=lambda p: p["ticker"],
        overseas_order_key=lambda o: o.ticker,
        log_prefix="meritz_",
        overseas_buy_funding=_overseas_funding,
        usd_short_hint="환전한 뒤 다시 실행하세요.",
    )
