"""계좌 수정·삭제의 판정과 기록 — 예수금 변화 판정·실환율·수기 예수금 스냅샷과 입출금 기록·자동화 중단.

라우터(`api/v1/assets.py`)는 소유 확인·요청 반영·commit·캐시 무효화만 한다. commit은 모두 호출자가 한다.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import release_read_connection
from app.models.alert import RebalancingAlert
from app.models.asset import AssetAccount, AssetSnapshot, Position, Transaction
from app.schemas.asset import AssetAccountUpdate
from app.services.accounts.snapshot_service import write_manual_deposit_snapshot
from app.utils.cache_keys import CacheStoreType
from app.utils.currency import require_live_usd_krw
from app.utils.kst import today_kst
from app.utils.pnl import calc_net_asset_amount

# 시장가 변동이 없는 순수 현금성 계좌 — 잔액 변경은 전액 입출금으로 간주
CASH_ASSET_TYPES: set[str] = {"BANK_ACCOUNT", "DEPOSIT", "CASH_OTHER"}

BALANCE_FIELDS = ("deposit_krw", "deposit_usd", "manual_amount", "real_estate_details")


def money_changed(before: Any, after: Any) -> bool:
    """금액 두 개가 원 단위(소수 2자리)에서 다른지. None은 0과 다르게 본다."""
    if before is None or after is None:
        return before is not after
    return round(float(before), 2) != round(float(after), 2)


def balance_changed(before: dict[str, Any], account: AssetAccount, req: AssetAccountUpdate) -> bool:
    """계좌 수정이 잔액·시세를 실제로 바꿨는지 — `manual_updated_at`(낙폭 추매 여윳돈 기준 시각)을 찍을지 판정.

    수정 모달은 금액을 안 고쳐도 예수금을 함께 보낸다. 요청에 있다는 것만으로 찍으면 이름만 바꾼 저장도 아직 안 뺀
    추매를 반영된 것으로 보이게 한다(plans/178 A1). `manual_amount`는 예수금을 함께 보내는 계좌에선 달러를 실시간
    환율로 환산한 합계라 저장마다 달라진다 — 예수금이 없는 요청(부동산·옛 클라이언트)에서만 본다.
    """
    if money_changed(before["deposit_krw"], account.deposit_krw):
        return True
    if money_changed(before["deposit_usd"], account.deposit_usd):
        return True
    if before["real_estate_details"] != account.real_estate_details:
        return True
    sends_deposit = req.deposit_krw is not None or req.deposit_usd is not None
    return not sends_deposit and money_changed(before["manual_amount"], account.manual_amount)


def _cash_krw(account: AssetAccount, usd_rate: float) -> float:
    return float(account.deposit_krw or 0) + float(account.deposit_usd or 0) * usd_rate


def _cash_krw_before(before: dict[str, Any], usd_rate: float) -> float:
    """수정 전 현금(같은 환율). 예수금 칸 없이 manual_amount만 있던 옛 계좌는 그 금액 — 0으로 보면 처음 예수금을
    적을 때 잔액 전체가 입금으로 잡힌다."""
    if before["deposit_krw"] is None and before["deposit_usd"] is None:
        return float(before["manual_amount"] or 0)
    return float(before["deposit_krw"] or 0) + float(before["deposit_usd"] or 0) * usd_rate


async def live_rate_for_deposit_change(
    db: AsyncSession, cache: CacheStoreType, account: AssetAccount, req: AssetAccountUpdate
) -> float:
    """달러가 걸린 예수금 변경이면 실환율(없으면 503), 아니면 1.0 — 계좌를 바꾸기 전에 부른다.

    커밋 뒤에 받다 503이 나면 예수금만 저장되고 스냅샷·입출금은 빠진다. 같은 값으로 다시 저장하면 "그대로"라
    처리하지 않으므로 그 입출금은 끝내 기록되지 않고, 다음 동기화가 잔액 변화를 수익으로 잡는다(plans/180 A).
    """
    changing = (req.deposit_krw is not None and money_changed(account.deposit_krw, req.deposit_krw)) or (
        req.deposit_usd is not None and money_changed(account.deposit_usd, req.deposit_usd)
    )
    usd_after = req.deposit_usd if req.deposit_usd is not None else account.deposit_usd
    if not changing or not (usd_after or account.deposit_usd):
        return 1.0
    await release_read_connection(db)  # 외부 환율 조회 동안 커넥션을 쥐지 않는다(변경 전이라 반납해도 안전)
    return await require_live_usd_krw(cache)


def manual_snap_amount(account: AssetAccount) -> float:
    """manual_amount에서 부동산 모기지를 차감한 스냅샷 저장용 금액을 반환한다."""
    return calc_net_asset_amount(account.manual_amount, account.asset_type, account.real_estate_details)


def deposit_actually_changed(before: dict[str, Any], account: AssetAccount, req: AssetAccountUpdate) -> bool:
    """예수금이 요청에 있고 값도 바뀌었는지 — 옛 앱은 이름만 바꿔도 같은 예수금을 다시 보낸다(plans/179 A)."""
    sent = req.deposit_krw is not None or req.deposit_usd is not None
    return sent and (
        money_changed(before["deposit_krw"], account.deposit_krw)
        or money_changed(before["deposit_usd"], account.deposit_usd)
    )


async def record_manual_deposit_change(
    db: AsyncSession,
    account: AssetAccount,
    before: dict[str, Any],
    *,
    latest_snap: AssetSnapshot | None,
    positions: list[Position],
    usd_rate: float,
) -> None:
    """바뀐 예수금으로 오늘 스냅샷을 다시 쓰고, 현금성 계좌면 그 차이를 입출금으로 남긴다. commit은 호출자가 한다.

    `usd_rate`는 변경 전에 받은 실환율 — 차액이 영구 입출금 행이 되므로 fallback 환율로 쓰지 않는다.
    """
    await write_manual_deposit_snapshot(db, account, latest_snap=latest_snap, positions=positions, usd_rate=usd_rate)
    if latest_snap is None or account.asset_type not in CASH_ASSET_TYPES:
        return
    # 현금성 계좌는 시장가 변동이 없으므로 잔액 변화 = 순수 입출금.
    # 거래내역으로 기록하지 않으면 이 변화분이 통째로 "투자 수익"으로 오인되어
    # 홈탭 누적 수익률(Modified Dietz)이 왜곡된다. 최초 스냅샷(latest_snap is None)은
    # 기준값(base) 자체이므로 거래로 잡지 않는다 — 이중계산 방지.
    # 입출금은 이번 수정 전후 예수금 차이를 같은 환율로 잰다 — 직전 스냅샷과 비교하면 그 뒤의 달러 환율
    # 변동(정기 동기화가 매일 재평가)이 입출금으로 섞여 환차익이 원금 취급된다(plans/179 A)
    delta = round(_cash_krw(account, usd_rate) - _cash_krw_before(before, usd_rate), 2)
    if delta == 0:
        return
    db.add(
        Transaction(
            user_id=account.user_id,
            account_id=account.id,
            transaction_type="DEPOSIT" if delta > 0 else "WITHDRAWAL",
            amount=abs(delta),
            transaction_date=today_kst(),
        )
    )


async def stop_automation_for_account(account_id: UUID, db: AsyncSession) -> None:
    """이 계좌로 주문하는 알림을 끄고 대기 매수를 취소한다. commit은 호출자가 한다."""
    from app.services.rebalancing.plan_execution import cancel_pending_buy_legs

    alerts = await db.scalars(
        select(RebalancingAlert).where(
            RebalancingAlert.account_id == account_id,
            or_(RebalancingAlert.mode == "AUTO", RebalancingAlert.alert_scope == "PER_ACCOUNT"),
        )
    )
    for alert in alerts.all():
        alert.is_active = False
        await cancel_pending_buy_legs(db, alert_id=alert.id)
