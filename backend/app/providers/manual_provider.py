"""수동 입력 브로커 프로바이더."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select

from app.exceptions import BadRequestError
from app.models.asset import Position as DBPosition
from app.providers.base import BalanceResult, BrokerProvider
from app.providers.base import Position as ProviderPosition
from app.utils.currency import fetch_usd_krw, sync_usd_krw_rate
from app.utils.kst import today_kst
from app.utils.pnl import calc_net_asset_amount as _calc_net_asset_amount
from app.utils.pnl import reprice_positions_krw

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache_store import CacheStore
    from app.models.asset import AssetAccount


class ManualProvider(BrokerProvider):
    PROVIDER_ID = "MANUAL"
    PROVIDER_NAME = "수동 입력"

    async def sync(self, account: AssetAccount, db: AsyncSession, cache: CacheStore | None) -> BalanceResult:
        from app.kis.constants import OVERSEAS_MARKETS

        # 현재 포지션을 positions 테이블에서 로드
        pos_result = await db.execute(
            select(DBPosition).where(
                DBPosition.account_id == account.id,
                DBPosition.snapshot_id.is_(None),
            )
        )
        db_positions = pos_result.scalars().all()

        if db_positions and cache is not None:
            from app.services.market_data.price_service import fetch_prices_batch

            tickers = [(p.ticker, p.market) for p in db_positions]
            price_map = await fetch_prices_batch(account.user_id, tickers, db, cache)

            has_overseas = any(p.market in OVERSEAS_MARKETS for p in db_positions)
            usd_rate: float | None = None
            if has_overseas:
                # 환율이 없으면 해외 종목은 기존 현재가를 유지한다(reprice_positions_krw)
                usd_rate = await fetch_usd_krw(cache, force_refresh=True, allow_fallback=False) or None

            # 시세 재평가는 manual_updated_at을 찍지 않는다 — 정기 동기화마다 찍히면 낙폭 추매 여윳돈이 예수금에 아직
            # 안 뺀 추매를 반영된 것으로 본다(사용자가 금액을 고친 시각만, plans/177 A1)
            reprice_positions_krw(db_positions, price_map, usd_rate)

        positions = [_db_to_provider_position(p) for p in db_positions]
        invested = sum(p.avg_price * p.qty for p in positions)
        value = sum((p.current_price or p.avg_price) * p.qty for p in positions)
        pnl = value - invested if positions else 0.0
        # 합계에 실제로 쓴 환율 — 채우지 않으면 BalanceResult 기본값(fallback 1300)이 남는다(plans/133·135)
        used_usd_rate: float | None = None

        if positions:
            usd_rate_val = await sync_usd_krw_rate(cache, needs_usd=bool(account.deposit_usd))
            used_usd_rate = usd_rate_val
            deposit = float(account.deposit_krw or 0) + float(account.deposit_usd or 0) * usd_rate_val
            amount_krw = (value if value else invested) + deposit
            account.manual_amount = amount_krw
        elif account.asset_type == "REAL_ESTATE":
            if not account.manual_amount:
                raise BadRequestError("부동산 시세(manual_amount)가 설정되지 않았습니다")
            amount_krw = _calc_net_asset_amount(account.manual_amount, account.asset_type, account.real_estate_details)
        elif account.deposit_krw is not None or account.deposit_usd is not None:
            usd_rate2 = await sync_usd_krw_rate(cache, needs_usd=bool(account.deposit_usd))
            used_usd_rate = usd_rate2
            amount_krw = float(account.deposit_krw or 0) + float(account.deposit_usd or 0) * usd_rate2
        else:
            # 미설정(None)만 거부한다 — 입력 스키마는 0을 받지 않지만 nestlio 출금이 잔액을 정확히 0으로
            # 만들 수 있고, 그 0은 실제 잔액이다(거부하면 매일 동기화가 실패하고 스냅샷이 끊긴다, plans/117 A1).
            if account.manual_amount is None:
                raise BadRequestError("수동 금액이 설정되지 않았습니다")
            amount_krw = float(account.manual_amount)

        result = BalanceResult(
            positions=positions,
            total_value_krw=amount_krw,
            deposit_krw=float(account.deposit_krw or 0),
            # deposit_foreign은 세팅하지 않음(기본 None) — 수동계좌의 USD 예수금은 사용자가
            # 직접 입력한 account.deposit_usd이므로 sync가 덮어쓰면 안 된다. 합계엔 이미 들어 있다.
            usd_deposit_in_total=True,
            invested_krw=invested if positions else 0.0,
            pnl_krw=pnl,
            extra={"source": "MANUAL", "snapshot_date": today_kst()},
        )
        if used_usd_rate:
            result.usd_krw_rate = used_usd_rate
        return result


def _db_to_provider_position(p: DBPosition) -> ProviderPosition:
    return ProviderPosition(
        ticker=p.ticker,
        name=p.name or "",
        market=p.market,
        qty=float(p.qty or 0),
        avg_price=float(p.avg_price or 0),
        current_price=float(p.current_price or p.avg_price or 0),
        currency=p.currency or "KRW",
        value_krw=float(p.value_krw or 0),
        avg_price_usd=float(p.avg_price_usd) if p.avg_price_usd else None,
        usd_rate=float(p.usd_rate) if p.usd_rate else None,
    )
