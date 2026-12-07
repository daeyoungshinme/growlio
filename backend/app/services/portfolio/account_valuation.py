"""계좌 하나의 금액 산정 — 총자산 엔진 두 곳(`composition_calculator.build_asset_totals`·
`portfolio_service.build_portfolio_overview`)이 같은 규칙을 쓰게 하는 단일 정의(plans/193).

예전엔 두 엔진이 계좌 금액을 각자 계산해, 스냅샷 없는 증권 계좌를 한쪽은 보유종목+예수금으로, 다른 쪽은 0원으로
봤다. 합계·버킷 누적은 각 엔진이 하고, 계좌 한 개의 숫자는 여기서만 낸다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.constants import POSITION_STOCK_ASSET_TYPES
from app.utils.pnl import calc_net_asset_amount, eval_value, invested_value


@dataclass(frozen=True)
class AccountValuation:
    """계좌 한 개의 금액. 모두 원화.

    - `amount_krw`: 총자산에 들어가는 계좌 금액(부동산은 대출 차감 순자산)
    - `invested_krw`·`unrealized_pnl`: 매입원가와 평가손익(스냅샷 저장값 우선 — 브로커 값)
    - `stock_equity`·`cash_krw`: 증권 계좌의 보유종목 평가액과 나머지(예수금) — 자산 배분 버킷 분리용.
      증권 계좌가 아니면 둘 다 0
    """

    amount_krw: float
    invested_krw: float
    unrealized_pnl: float
    stock_equity: float
    cash_krw: float
    positions: list[Any] = field(default_factory=list)


def _snapshot_cost_basis(snap: Any, positions: list[Any]) -> tuple[float, float]:
    """(매입원가, 평가손익). 스냅샷 저장값이 있으면 그 값 — 단 0원이 저장됐는데 보유종목이 있으면 누락으로 보고
    보유종목으로 다시 계산한다."""
    stored = snap.invested_amount
    if stored is not None and (float(stored) > 0 or not positions):
        return float(stored), float(snap.unrealized_pnl or 0)
    invested = invested_value(positions)
    return invested, (eval_value(positions) - invested if positions else 0.0)


def value_account(acc: Any, snap: Any | None, positions: list[Any], usd_rate: float = 0.0) -> AccountValuation:
    """계좌 금액을 산정한다.

    `positions`는 호출부가 고른 목록(스냅샷 포지션, 없으면 현재 포지션). `usd_rate`는 스냅샷 없는 증권 계좌의
    달러 예수금 환산에만 쓴다 — 그런 계좌가 없으면 0이어도 된다.
    """
    is_equity = acc.asset_type in POSITION_STOCK_ASSET_TYPES

    if snap is not None:
        amount = float(snap.amount_krw)
        invested, pnl = _snapshot_cost_basis(snap, positions)
        if not is_equity:
            return AccountValuation(amount, invested, pnl, 0.0, 0.0, positions)
        # 보유종목 행이 없으면 잔액 전체가 예수금(매입원가·손익은 스냅샷 저장값 그대로)
        equity = eval_value(positions) if positions else 0.0
        return AccountValuation(amount, invested, pnl, equity, amount - equity, positions)

    if is_equity:
        # 스냅샷이 아직 없는 증권 계좌(첫 동기화 전 등): 보유종목 + 예수금. 둘 다 없으면 수기 금액을 주식으로 본다
        equity = eval_value(positions) if positions else 0.0
        deposit = float(acc.deposit_krw or 0) + float(acc.deposit_usd or 0) * usd_rate
        computed = equity + deposit
        if computed > 0:
            invested = invested_value(positions) if positions else 0.0
            pnl = equity - invested if positions else 0.0
            return AccountValuation(computed, invested, pnl, equity, deposit, positions)
        manual = float(acc.manual_amount or 0)
        return AccountValuation(manual, manual, 0.0, manual, 0.0, positions)

    amount = calc_net_asset_amount(acc.manual_amount, acc.asset_type, acc.real_estate_details)
    invested = invested_value(positions) if positions else 0.0
    pnl = eval_value(positions) - invested if positions else 0.0
    return AccountValuation(amount, invested, pnl, 0.0, 0.0, positions)


def needs_usd_rate(acc: Any, snap: Any | None) -> bool:
    """`value_account`가 환율을 쓰는 계좌인지 — 스냅샷 없는 증권 계좌의 달러 예수금."""
    return snap is None and acc.asset_type in POSITION_STOCK_ASSET_TYPES and float(acc.deposit_usd or 0) > 0
