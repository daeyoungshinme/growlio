"""리밸런싱 실행/실행 이력 스키마."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.constants import ORDER_ROUTABLE_MARKETS

UNROUTABLE_MARKET_MSG = "국내·미국(NYSE·NASDAQ·AMEX) 상장 종목만 주문할 수 있습니다."


class ExecutionOrderItem(BaseModel):
    ticker: str
    name: str
    market: str
    # str이면 오타("buy")가 통과한 뒤 SELL/BUY 필터에서 조용히 빠졌다(계획 57 C5)
    side: Literal["BUY", "SELL"]
    quantity: int  # 양수 (방향은 side로)
    account_id: str | None = None  # 실행할 KIS 계좌 ID (None이면 default_account_id 사용)
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_price: float | None = None  # 국내=KRW 정수, 해외=USD 소수점 2자리
    reference_price: float | None = None  # 주문 생성 시점 조회한 참고 시세(표시 전용, 브로커 API에는 전달 안 됨)

    @model_validator(mode="after")
    def validate_limit_price(self) -> "ExecutionOrderItem":
        if self.order_type == "LIMIT" and (self.limit_price is None or self.limit_price <= 0):
            raise ValueError("지정가 주문에는 양수의 limit_price가 필요합니다.")
        return self


class ExecutionRequest(BaseModel):
    account_id: uuid.UUID | None = None  # 기본 KIS 계좌 (order에 account_id 없을 때 폴백)
    orders: list[ExecutionOrderItem] = Field(max_length=200)
    strategy: Literal["FULL", "BUY_ONLY", "TWO_PHASE"] = "FULL"
    # 확인 화면 1회당 하나 — 응답을 못 받고 다시 눌러도 주문이 두 번 나가지 않게 한다(구버전 APK는 안 보내므로 선택)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("orders")
    @classmethod
    def validate_orders(cls, v: list[ExecutionOrderItem]) -> list[ExecutionOrderItem]:
        if not v:
            raise ValueError("주문 항목이 최소 1개 이상이어야 합니다.")
        return v

    @model_validator(mode="after")
    def validate_buy_only(self) -> "ExecutionRequest":
        # 실행기는 strategy를 TWO_PHASE 분기에만 쓰므로, 매수만인데 SELL이 섞이면 그대로 매도된다(plans/63 P0-1)
        if self.strategy == "BUY_ONLY" and any(o.side == "SELL" for o in self.orders):
            raise ValueError("매수만(BUY_ONLY) 전략에는 매도 주문을 포함할 수 없습니다.")
        return self


class DirectOrderRequest(BaseModel):
    """계좌별 직접 주문(`POST /orders/direct`, plans/208) — 포트폴리오 없이 계좌 하나·종목 하나."""

    account_id: uuid.UUID
    order: ExecutionOrderItem
    # 리밸런싱 실행과 달리 구버전 앱 호환이 필요 없어 필수
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

    @model_validator(mode="after")
    def validate_order(self) -> "DirectOrderRequest":
        if self.order.quantity < 1:
            raise ValueError("주문 수량은 1주 이상이어야 합니다.")
        if self.order.market.upper() not in ORDER_ROUTABLE_MARKETS:
            raise ValueError(UNROUTABLE_MARKET_MSG)
        # 주문 계좌는 본문 account_id 하나 — 항목의 account_id로 다른 계좌를 가리키지 못하게 덮어쓴다
        self.order.account_id = str(self.account_id)
        return self


class MarketStatus(BaseModel):
    kr_open: bool
    us_open: bool


class ExecutionPlanOverride(BaseModel):
    """대기 계획 생성(`/quick-execute`) 시 저장된 알림 설정 대신 사용할 화면 값 override."""

    account_id: uuid.UUID | None = None
    strategy: Literal["FULL", "BUY_ONLY", "TWO_PHASE"] | None = None
    order_type: Literal["MARKET", "LIMIT"] | None = None


class ExecutionPlanResult(BaseModel):
    """ "지금 테스트 실행" 결과 — AUTO와 동일하게 대기 플랜을 생성하고 이메일로 안내한다 (즉시 체결 아님)."""

    status: Literal[
        "PLAN_GENERATED",
        "NO_DRIFT",
        "ALREADY_PENDING",
        "MARKET_BLOCKED",
        "TAX_BLOCKED",
        "DAILY_CAP_BLOCKED",
        "GENERATION_IN_PROGRESS",
        "USD_RATE_UNAVAILABLE",
    ]
    message: str
    email_sent: bool = False
    plan_id: uuid.UUID | None = None
    buy_count: int = 0
    sell_count: int = 0


class KisBalancePosition(BaseModel):
    ticker: str
    name: str
    market: str
    quantity: float  # 토스·수동 계좌는 소수점 주식(0.5주)이 있다
    avg_price: float
    current_price: float
    value_krw: float


class KisBalanceResponse(BaseModel):
    account_id: str
    account_name: str
    is_mock: bool
    positions: list[KisBalancePosition]
    deposit_krw: float
    orderable_krw: float | None = None  # KIS만 지원 (nrcvb_buy_amt), 키움=None
    # False면 해외 잔고 조회가 실패해 positions에 해외 보유분이 빠져 있다 — 해외 매도 수량을 0으로 오인하지 않게
    overseas_known: bool = True
    # 달러 예수금(원화 환산 전). None = 해외 조회 실패·미지원(미확인)
    deposit_usd: float | None = None
    error: str | None = None  # 일괄 조회 시 계좌별 오류 메시지


class OrderResult(BaseModel):
    ticker: str
    name: str
    market: str
    side: str
    quantity: int
    status: str  # "SUCCESS" | "FAILED" | "SKIPPED"
    order_no: str | None = None
    error_msg: str | None = None
    order_type: str = "MARKET"
    price: float | None = None  # 지정가 또는 주문 생성 시점 참고 시세 (국내=KRW, 해외=USD)
    # KIS 국내 취소용 주문 조직번호 — 저장만 하고 응답에는 내보내지 않는다
    order_org_no: str | None = Field(default=None, exclude=True)
    # 미체결 취소(plans/89) — result_id는 저장된 RebalancingExecutionResult.id
    result_id: uuid.UUID | None = None
    cancel_status: str | None = None  # "CANCELED" | "CANCEL_FAILED"
    cancel_message: str | None = None
    cancelable: bool = False
    # 키움 해외 매수의 예상 결제 통화(plans/140) — 달러로 충분하면 USD, 원화주문 계좌가 부족분을 원화로 내면 KRW.
    # 응답 전용(이력에 저장하지 않음). 판정하지 않은 주문은 None
    settlement_currency: Literal["USD", "KRW"] | None = None

    @classmethod
    def for_order(cls, order: ExecutionOrderItem, status: str, **fields: Any) -> "OrderResult":
        """주문 하나의 실행 결과 — 종목·방향·수량·주문유형·가격(지정가, 없으면 참고 시세)을 주문에서 옮긴다.

        `fields`로 error_msg·order_no 등을 덧붙인다(같은 이름이면 덮어쓴다).
        """
        base = {
            "ticker": order.ticker,
            "name": order.name,
            "market": order.market,
            "side": order.side,
            "quantity": order.quantity,
            "order_type": order.order_type,
            "price": order.limit_price or order.reference_price,
        }
        return cls(**base, status=status, **fields)


class OrderCancelResponse(BaseModel):
    result_id: uuid.UUID
    cancel_status: str  # "CANCELED" | "CANCEL_FAILED"
    cancel_message: str | None = None  # 실패 사유 원문 — 이력 상세의 cancel_message와 같은 형태
    message: str  # 토스트용 안내 문장


class ExecutionResult(BaseModel):
    account_id: str
    account_name: str
    is_mock: bool
    orders: list[OrderResult]
    success_count: int
    fail_count: int
    executed_at: str  # ISO timestamp


ExecutionTrigger = Literal["MANUAL", "AUTO", "DIRECT"]


class DirectOrderLine(BaseModel):
    """직접 주문 이력 행 요약 — 펼치지 않아도 무슨 주문인지 보이게(plans/212 D2)."""

    ticker: str | None
    name: str | None
    action: str  # BUY | SELL | SKIPPED
    quantity: int | None


class RebalancingExecutionSummary(BaseModel):
    id: uuid.UUID
    portfolio_id: uuid.UUID | None
    triggered_by: str  # "MANUAL" | "AUTO" | "DIRECT"(계좌별 직접 주문)
    strategy: str  # "FULL" | "BUY_ONLY" | "TWO_PHASE"
    total_success: int
    total_fail: int
    total_skipped: int
    executed_at: datetime
    direct_order: DirectOrderLine | None = None  # DIRECT 행만

    model_config = {"from_attributes": True}


class RebalancingExecutionDetail(RebalancingExecutionSummary):
    results: list[ExecutionResult] | None = None
