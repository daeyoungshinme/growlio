"""KIS/Kiwoom 단건 주문 실행 공용 헬퍼 — 결과 판정·OrderResult 생성·로깅."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import structlog

from app.core.logging import public_error_message, redact_secrets
from app.kis.order import is_overseas_market
from app.schemas.rebalancing import ExecutionOrderItem, OrderResult
from app.services.rebalancing._order_quantity_guard import MARKET_BUY_PRICE_BUFFER
from app.services.rebalancing.krx_tick import domestic_limit_price

logger = structlog.get_logger()

PlaceOrderFn = Callable[[], Awaitable[dict]]

# 실계좌 해외 시장가를 지정가로 바꿀 때 참고 시세에 곱하는 여유 — 매수는 위, 매도는 아래로 걸어 체결 확률을 유지한다.
# 매수는 예산 계산과 같은 여유(`MARKET_BUY_PRICE_BUFFER`)라 주문가가 예산 판정 단가를 넘지 않는다.
OVERSEAS_MARKET_SELL_LIMIT_BUFFER = 0.98
OVERSEAS_MARKET_NO_PRICE_MSG = (
    "현재가를 몰라 해외 시장가 주문을 지정가로 바꿀 수 없어 건너뜁니다. 지정가로 다시 주문해주세요."
)


def overseas_market_to_limit(order: ExecutionOrderItem) -> ExecutionOrderItem | None:
    """해외 시장가 주문을 참고 시세 ± 여유의 지정가 사본으로 바꾼다. 해외 시장가가 아니면 그대로, 시세를 모르면 None.

    KIS 해외 주문 API는 실계좌 시장가 코드가 거래소마다 달라 `place_overseas_order`가 지정가 코드에 가격 "0"을
    보낸다(모의에서만 안정). AUTO 플랜은 생성 때 이미 지정가로 바꾸므로(`plan_generation`), 여기에 오는 해외
    시장가는 수동 실행·직접 주문뿐이고 그 `reference_price`는 현지 통화(달러)다(plans/212 A1).
    """
    if order.order_type != "MARKET" or not is_overseas_market(order.market):
        return order
    if not order.reference_price or order.reference_price <= 0:
        return None
    buffer = MARKET_BUY_PRICE_BUFFER if order.side == "BUY" else OVERSEAS_MARKET_SELL_LIMIT_BUFFER
    return order.model_copy(update={"order_type": "LIMIT", "limit_price": round(order.reference_price * buffer, 2)})


def snap_domestic_limit_price(order: ExecutionOrderItem) -> ExecutionOrderItem:
    """국내 지정가를 호가 격자에 맞춘 사본을 돌려준다(시장가·해외는 그대로).

    수동 입력 지정가가 호가 격자에서 벗어나면 broker가 거부한다 — 주문 전에 맞추고, 결과(OrderResult.price)에도
    실제 주문가가 남도록 사본을 쓴다(plans/61 C2). 실시간 현재가는 이미 격자 위라 값이 바뀌지 않는다.
    """
    if order.order_type != "LIMIT" or is_overseas_market(order.market):
        return order
    return order.model_copy(update={"limit_price": domestic_limit_price(order.limit_price, order.side, order.name)})


async def execute_single_order(
    order: ExecutionOrderItem,
    place_order: PlaceOrderFn,
    is_mock: bool,
    log_prefix: str,
) -> OrderResult:
    """주문 배치를 실행하고 결과를 OrderResult로 변환한다.

    `place_order`는 브로커별 실제 주문 API 호출을 캡슐화한 콜백(인자 없이 호출)이다.
    수량<=0 skip, 성공/실패 로깅과 OrderResult 필드 구성은 KIS/Kiwoom이 동일했던 부분.
    """
    if order.quantity <= 0:
        return OrderResult.for_order(
            order,
            "SKIPPED",
            error_msg="주문 수량이 0 이하입니다.",
        )

    try:
        result = await place_order()
        logger.info(
            f"{log_prefix}_placed",
            ticker=order.ticker,
            side=order.side,
            quantity=order.quantity,
            order_no=result.get("order_no"),
            is_mock=is_mock,
            order_type=order.order_type,
        )
        return OrderResult.for_order(
            order,
            "SUCCESS",
            order_no=result.get("order_no"),
            order_org_no=result.get("order_org_no"),
        )
    except Exception as e:
        logger.warning(
            f"{log_prefix}_failed",
            ticker=order.ticker,
            side=order.side,
            quantity=order.quantity,
            error=redact_secrets(str(e)),
            error_type=type(e).__name__,
        )
        return OrderResult.for_order(
            order,
            "FAILED",
            error_msg=public_error_message(e),
        )
