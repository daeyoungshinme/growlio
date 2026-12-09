"""KIS 리밸런싱 주문 실행 — 단건·TWO_PHASE 전략."""

from __future__ import annotations

import structlog

from app.kis.balance import get_domestic_balance, get_orderable_cash, get_overseas_balance
from app.kis.order import is_overseas_market, place_domestic_order, place_overseas_order
from app.schemas.rebalancing import ExecutionOrderItem, OrderResult
from app.services.rebalancing._broker_order_flow import (
    BrokerOrderOps,
    execute_buys_with_cash_check,
    execute_sells_with_clamp,
)
from app.services.rebalancing._order_executor_common import (
    OVERSEAS_MARKET_NO_PRICE_MSG,
    execute_single_order,
    overseas_market_to_limit,
    snap_domestic_limit_price,
)
from app.services.rebalancing._order_quantity_guard import (
    budget_skipped_result,
    budget_unit_price,
    fit_buy_to_budget,
)
from app.utils.masking import mask_account_no

logger = structlog.get_logger()


async def _execute_single_order(
    order: ExecutionOrderItem,
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    is_mock: bool,
) -> OrderResult:
    order = snap_domestic_limit_price(order)
    if not is_mock:
        converted = overseas_market_to_limit(order)
        if converted is None:
            return OrderResult.for_order(order, "SKIPPED", error_msg=OVERSEAS_MARKET_NO_PRICE_MSG)
        order = converted

    async def _place() -> dict:
        if is_overseas_market(order.market):
            return await place_overseas_order(
                app_key,
                app_secret,
                access_token,
                account_no,
                side=order.side,
                ticker=order.ticker,
                market=order.market,
                quantity=order.quantity,
                is_mock=is_mock,
                order_type=order.order_type,
                limit_price=order.limit_price,
            )
        return await place_domestic_order(
            app_key,
            app_secret,
            access_token,
            account_no,
            side=order.side,
            ticker=order.ticker,
            quantity=order.quantity,
            is_mock=is_mock,
            order_type=order.order_type,
            limit_price=order.limit_price,
        )

    return await execute_single_order(order, _place, is_mock, log_prefix="order")


def _kis_ops(app_key: str, app_secret: str, access_token: str, account_no: str, is_mock: bool) -> BrokerOrderOps:
    async def _budget() -> float:
        return await get_orderable_cash(app_key, app_secret, access_token, account_no, is_mock=is_mock)

    return BrokerOrderOps(
        place=lambda order: _execute_single_order(order, app_key, app_secret, access_token, account_no, is_mock),
        domestic_balance=lambda: get_domestic_balance(app_key, app_secret, access_token, account_no, is_mock=is_mock),
        overseas_balance=lambda: get_overseas_balance(app_key, app_secret, access_token, account_no, is_mock=is_mock),
        domestic_buy_budget=_budget,
        # KIS 해외잔고는 실제 거래소명을 준다 — 같은 티커가 다른 거래소에 있으면 따로 센다
        overseas_position_key=lambda p: f"{p['ticker']}:{str(p.get('market', '')).upper()}",
        overseas_order_key=lambda o: f"{o.ticker}:{o.market.upper()}",
    )


async def _execute_sells_with_clamp(
    sells: list[ExecutionOrderItem],
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    is_mock: bool,
) -> list[OrderResult]:
    """매도 주문을 실행 계좌의 실제 보유수량으로 clamp한 뒤 실행한다(`execute_sells_with_clamp`)."""
    return await execute_sells_with_clamp(_kis_ops(app_key, app_secret, access_token, account_no, is_mock), sells)


async def _execute_buys_with_cash_check(
    buys: list[ExecutionOrderItem],
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    is_mock: bool,
) -> list[OrderResult]:
    """FULL 전략 매수 — 주문가능금액(`get_orderable_cash`)으로 clamp한다(`execute_buys_with_cash_check`)."""
    return await execute_buys_with_cash_check(_kis_ops(app_key, app_secret, access_token, account_no, is_mock), buys)


async def _execute_two_phase_orders(
    group_orders: list[ExecutionOrderItem],
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    is_mock: bool,
) -> list[OrderResult]:
    """TWO_PHASE 전략 실행: 예수금 매수 → 매도 → 매도금 추가 매수.

    Phase 1: KIS 주문가능금액 조회 → 예수금 범위 내 BUY 실행
    Phase 2: SELL 전체 실행
    Phase 3: 주문가능금액 재조회(매도예정금 포함) → 나머지 BUY 실행
    """
    sells = [o for o in group_orders if o.side == "SELL"]
    buys = [o for o in group_orders if o.side == "BUY"]

    if not buys and not sells:
        return []

    # 해외 주식 포함 시 get_orderable_cash()가 국내 전용이므로 FULL 방식으로 폴백
    has_overseas = any(is_overseas_market(o.market) for o in buys)
    if has_overseas:
        logger.info("two_phase_fallback_overseas_detected", account_no=mask_account_no(account_no))
        sell_results = await _execute_sells_with_clamp(sells, app_key, app_secret, access_token, account_no, is_mock)
        buy_results: list[OrderResult] = []
        for order in buys:
            buy_results.append(
                await _execute_single_order(order, app_key, app_secret, access_token, account_no, is_mock)
            )
        return sell_results + buy_results

    # Phase 1: 예수금으로 매수 가능한 만큼 실행
    try:
        orderable_cash = await get_orderable_cash(app_key, app_secret, access_token, account_no, is_mock=is_mock)
    except Exception as exc:
        logger.warning("two_phase_orderable_cash_failed_p1", error=str(exc))
        orderable_cash = 0.0

    logger.info("two_phase_phase1_start", orderable_cash=orderable_cash, buy_count=len(buys))

    # 가격을 모르는 시장가는 1단계에서 내지 않는다 — 매도 대금이 필요하면 거부되고 3단계 재시도에서도 빠진다
    phase1_results, remaining_buys, _ = await _execute_buys_within_budget(
        buys, orderable_cash, app_key, app_secret, access_token, account_no, is_mock, defer_unpriced=True
    )

    # Phase 2: 매도 전체 실행 (실행 계좌의 실제 보유수량으로 clamp)
    logger.info("two_phase_phase2_sells", sell_count=len(sells))
    sell_results = await _execute_sells_with_clamp(sells, app_key, app_secret, access_token, account_no, is_mock)

    # Phase 3: 매도 후 주문가능금액 재조회 → 나머지 BUY 실행
    phase3_results: list[OrderResult] = []
    if remaining_buys:
        try:
            new_orderable_cash = await get_orderable_cash(
                app_key, app_secret, access_token, account_no, is_mock=is_mock
            )
        except Exception as exc:
            logger.warning("two_phase_orderable_cash_failed_p3", error=str(exc))
            new_orderable_cash = 0.0

        logger.info(
            "two_phase_phase3_start",
            new_orderable_cash=new_orderable_cash,
            remaining_buy_count=len(remaining_buys),
        )
        phase3_results, unaffordable, _ = await _execute_buys_within_budget(
            remaining_buys, new_orderable_cash, app_key, app_secret, access_token, account_no, is_mock
        )
        # 매도 후에도 살 수 없는 분량은 결과·이력에 SKIPPED로 남긴다 — 버리면 계획의 매수가
        # 어디에도 기록되지 않아 사용자가 미체결 사실을 알 수 없다(plans/62 A6)
        phase3_results += [budget_skipped_result(o) for o in unaffordable]

    return phase1_results + sell_results + phase3_results


async def _execute_buys_within_budget(
    buy_orders: list[ExecutionOrderItem],
    budget: float,
    app_key: str,
    app_secret: str,
    access_token: str,
    account_no: str,
    is_mock: bool,
    *,
    defer_unpriced: bool = False,
) -> tuple[list[OrderResult], list[ExecutionOrderItem], float]:
    """예산(budget) 범위 내에서 매수 주문을 실행한다.

    예산 단가(지정가, 시장가는 참고 시세+여유)로 초과분은 수량을 줄이고 나머지를 remaining에 추가한다.
    단가를 모르는 주문은 `defer_unpriced`면 remaining으로 넘기고, 아니면 그대로 시도한다(브로커 거부가 최종 안전장치).
    Returns: (실행 결과 목록, 예산 부족으로 남은 주문 목록, 사용된 예산)
    """
    results: list[OrderResult] = []
    remaining: list[ExecutionOrderItem] = []
    remaining_budget = budget

    for order in buy_orders:
        if defer_unpriced and budget_unit_price(order) is None:
            remaining.append(order)
            continue
        fitted, leftover_qty = fit_buy_to_budget(order, remaining_budget)
        if fitted is None:
            remaining.append(order)
            continue
        if leftover_qty > 0:
            remaining.append(order.model_copy(update={"quantity": leftover_qty}))

        result = await _execute_single_order(fitted, app_key, app_secret, access_token, account_no, is_mock)
        results.append(result)

        # FULL과 달리 체결에 성공한 금액만 뺀다 — 실패분 예산은 다음 주문이 쓴다
        if result.status == "SUCCESS" and (price := budget_unit_price(fitted)) is not None:
            remaining_budget -= fitted.quantity * price

    return results, remaining, budget - remaining_budget
