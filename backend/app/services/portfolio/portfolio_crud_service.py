"""통합 포트폴리오 CRUD — 항목·지수 그룹 행 생성, 연동 계좌와 `AssetAccount.target_portfolio_id` 동기화.

캐시 무효화와 응답 조립은 라우터(`api/v1/portfolios.py`)가 맡는다.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import case, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.constants import FX_PLAN_ALERT_SOURCE
from app.exceptions import BadRequestError, NotFoundError
from app.models.alert import ExchangeRateAlert
from app.models.asset import AssetAccount
from app.models.portfolio import (
    GROUP_ROLE_DOMESTIC_ALT,
    GROUP_ROLE_MEMBER,
    Portfolio,
    PortfolioAccount,
    PortfolioItem,
    PortfolioItemMember,
)
from app.schemas.portfolio import PortfolioCreate, PortfolioReorderItem, PortfolioUpdate
from app.schemas.portfolio import PortfolioItem as PortfolioItemSchema

PORTFOLIO_NOT_FOUND = "포트폴리오를 찾을 수 없습니다"
PORTFOLIO_RELATIONS = (selectinload(Portfolio.items), selectinload(Portfolio.linked_accounts))


async def validate_owned_account_ids(
    db: AsyncSession,
    user_id: uuid.UUID,
    account_ids: list[uuid.UUID] | None,
    *,
    already_linked: Collection[uuid.UUID] = (),
    allow_inactive: bool = False,
) -> None:
    """account_ids가 모두 user_id 소유의 활성 계좌인지 확인한다. 아니면 400.

    삭제(비활성) 계좌는 새로 연결하지 못한다 — 연결되면 `_claim_target`이 목표 포트폴리오를 써 넣고 범위에
    남는다(plans/159 A5). 계좌 삭제는 소프트 삭제라 기존 연결이 남아 있어 편집기가 그 id를 다시 보낸다 —
    이미 연결된 계좌(`already_linked`)는 저장을 막지 않는다(빼면 범위가 "전체 계좌"로 넓어질 수 있다).
    연결을 만들지 않는 읽기 경로(지수 그룹 제안)는 `allow_inactive=True`로 소유만 확인한다 — 편집기가 삭제된
    연결 계좌 id를 그대로 보낸다(plans/160 B1).
    """
    if not account_ids:
        return
    result = await db.execute(
        select(AssetAccount.id, AssetAccount.is_active).where(
            AssetAccount.id.in_(account_ids),
            AssetAccount.user_id == user_id,
        )
    )
    keep = set(already_linked)
    usable = {aid for aid, active in result.all() if active or allow_inactive or aid in keep}
    invalid = [str(aid) for aid in account_ids if aid not in usable]
    if invalid:
        raise BadRequestError(f"유효하지 않은 계좌 ID: {', '.join(invalid)}")


def build_portfolio_item(portfolio_id: uuid.UUID, idx: int, item: PortfolioItemSchema) -> PortfolioItem:
    """요청 항목 → ORM 행. 지수 그룹이면 멤버·국내 대체 종목 행도 함께 만든다(plans/74)."""
    row = PortfolioItem(
        portfolio_id=portfolio_id,
        ticker=item.ticker,
        name=item.name,
        market=item.market,
        weight=item.weight,
        sort_order=idx,
    )
    group = item.group
    if group is None:
        return row
    row.group_key = group.key
    row.group_label = group.label or None
    members = [(m, GROUP_ROLE_MEMBER) for m in group.members]
    if group.domestic_alt is not None:
        members.append((group.domestic_alt, GROUP_ROLE_DOMESTIC_ALT))
    row.members = [
        PortfolioItemMember(ticker=m.ticker, market=m.market, name=m.name, role=role, leverage=m.leverage, sort_order=i)
        for i, (m, role) in enumerate(members)
    ]
    return row


_ItemSignature = frozenset[tuple[object, ...]]


def _weight_key(weight: float | Decimal | None) -> float:
    return round(float(weight or 0), 4)


def _items_signature_from_rows(rows: Sequence[PortfolioItem]) -> _ItemSignature:
    """저장된 항목의 비교 키 — 순서·이름은 무시하고 종목(또는 그룹 구성)과 비중만 본다."""
    return frozenset(
        (
            r.group_key,
            r.ticker,
            r.market,
            _weight_key(r.weight),
            frozenset((m.ticker, m.market, m.role, _weight_key(m.leverage or 1)) for m in (r.members or [])),
        )
        for r in rows
    )


def _items_signature_from_schema(items: Sequence[PortfolioItemSchema]) -> _ItemSignature:
    sig: set[tuple[object, ...]] = set()
    for item in items:
        group = item.group
        members: frozenset[tuple[object, ...]] = frozenset()
        if group is not None:
            pairs = [(m, GROUP_ROLE_MEMBER) for m in group.members]
            if group.domestic_alt is not None:
                pairs.append((group.domestic_alt, GROUP_ROLE_DOMESTIC_ALT))
            members = frozenset((m.ticker, m.market, role, _weight_key(m.leverage)) for m, role in pairs)
        sig.add((group.key if group else None, item.ticker, item.market, _weight_key(item.weight), members))
    return frozenset(sig)


def _add_items(db: AsyncSession, portfolio_id: uuid.UUID, items: Sequence[PortfolioItemSchema]) -> None:
    for idx, item in enumerate(items):
        db.add(build_portfolio_item(portfolio_id, idx, item))


def _link_accounts(db: AsyncSession, portfolio_id: uuid.UUID, account_ids: Collection[uuid.UUID]) -> None:
    for aid in account_ids:
        db.add(PortfolioAccount(portfolio_id=portfolio_id, account_id=aid))


async def _claim_target(db: AsyncSession, portfolio_id: uuid.UUID, account_ids: Collection[uuid.UUID]) -> None:
    """목표 포트폴리오가 비어 있는 계좌만 이 포트폴리오로 채운다(다른 포트폴리오를 목표로 둔 계좌는 그대로)."""
    if not account_ids:
        return
    await db.execute(
        update(AssetAccount)
        .where(
            AssetAccount.id.in_(list(account_ids)),
            AssetAccount.target_portfolio_id.is_(None),
            AssetAccount.is_active == True,
        )
        .values(target_portfolio_id=portfolio_id)
    )


async def _release_target(db: AsyncSession, portfolio_id: uuid.UUID, account_ids: Collection[uuid.UUID]) -> None:
    """연동에서 빠진 계좌 중 이 포트폴리오를 목표로 둔 계좌만 목표를 비운다."""
    if not account_ids:
        return
    await db.execute(
        update(AssetAccount)
        .where(AssetAccount.id.in_(list(account_ids)), AssetAccount.target_portfolio_id == portfolio_id)
        .values(target_portfolio_id=None)
    )


async def load_portfolio_with_relations(db: AsyncSession, portfolio_id: uuid.UUID) -> Portfolio:
    result = await db.execute(select(Portfolio).where(Portfolio.id == portfolio_id).options(*PORTFOLIO_RELATIONS))
    return result.scalar_one()


async def list_portfolios(db: AsyncSession, user_id: uuid.UUID) -> list[Portfolio]:
    rows = await db.execute(
        select(Portfolio)
        .where(Portfolio.user_id == user_id)
        .order_by(Portfolio.sort_order, Portfolio.created_at)
        .options(*PORTFOLIO_RELATIONS)
    )
    return list(rows.scalars().all())


async def create_portfolio(db: AsyncSession, user_id: uuid.UUID, body: PortfolioCreate) -> Portfolio:
    """포트폴리오를 만들고 커밋한 뒤 관계를 로드해 돌려준다."""
    await validate_owned_account_ids(db, user_id, body.account_ids)
    portfolio = Portfolio(
        user_id=user_id,
        name=body.name,
        base_type=body.base_type,
        investment_horizon=body.investment_horizon,
        tax_type=body.tax_type,
        target_source=body.target_source,
        target_source_at=datetime.now(UTC),
    )
    db.add(portfolio)
    await db.flush()  # id 생성

    _add_items(db, portfolio.id, body.items)
    if body.account_ids:
        _link_accounts(db, portfolio.id, body.account_ids)
        await _claim_target(db, portfolio.id, body.account_ids)

    await db.commit()
    return await load_portfolio_with_relations(db, portfolio.id)


async def update_portfolio(
    db: AsyncSession, user_id: uuid.UUID, portfolio_id: uuid.UUID, body: PortfolioUpdate
) -> Portfolio:
    """포트폴리오를 수정하고 커밋한 뒤 관계를 로드해 돌려준다. 소유하지 않았으면 404."""
    result = await db.execute(
        select(Portfolio)
        .where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
        .options(*PORTFOLIO_RELATIONS)
        # 항목을 지우고 다시 넣는다. 동시 저장이 겹치면 서로의 새 행을 못 봐 비중 합이 200%가 된다(plans/110 A4)
        .with_for_update(of=Portfolio)
        .execution_options(populate_existing=True)
    )
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        raise NotFoundError(PORTFOLIO_NOT_FOUND)

    if body.account_ids is not None:
        linked = {pa.account_id for pa in portfolio.linked_accounts}
        await validate_owned_account_ids(db, user_id, body.account_ids, already_linked=linked)
    if body.name is not None:
        portfolio.name = body.name
    if body.base_type is not None:
        portfolio.base_type = body.base_type
    # 명시적으로 null을 보낸 경우(태그 해제)와 필드 미전송(변경 없음)을 구분
    fields_set = body.model_fields_set
    if "investment_horizon" in fields_set:
        portfolio.investment_horizon = body.investment_horizon
    if "tax_type" in fields_set:
        portfolio.tax_type = body.tax_type

    if body.items is not None:
        # 출처는 비중이 실제로 바뀌었거나 호출부가 출처를 명시했을 때만 기록한다 — 편집기는 이름·계좌만 고쳐도
        # items를 보내므로, 그때마다 MANUAL로 덮으면 추천 출처가 사라져 "추천이 바뀜"이 영영 안 뜬다(plans/146 A1)
        explicit_source = "target_source" in fields_set
        changed = _items_signature_from_rows(portfolio.items) != _items_signature_from_schema(body.items)
        await db.execute(delete(PortfolioItem).where(PortfolioItem.portfolio_id == portfolio_id))
        _add_items(db, portfolio.id, body.items)
        if explicit_source or changed:
            portfolio.target_source = body.target_source
            portfolio.target_source_at = datetime.now(UTC)

    if body.account_ids is not None:
        old_ids = {str(la.account_id) for la in portfolio.linked_accounts}
        new_ids = {str(aid) for aid in body.account_ids}

        await db.execute(delete(PortfolioAccount).where(PortfolioAccount.portfolio_id == portfolio_id))
        _link_accounts(db, portfolio.id, body.account_ids)
        await _claim_target(db, portfolio.id, [uuid.UUID(aid) for aid in new_ids - old_ids])
        await _release_target(db, portfolio.id, [uuid.UUID(aid) for aid in old_ids - new_ids])

    await db.commit()
    return await load_portfolio_with_relations(db, portfolio_id)


async def delete_portfolio(db: AsyncSession, user_id: uuid.UUID, portfolio_id: uuid.UUID) -> None:
    """포트폴리오를 삭제하고 커밋한다. 소유하지 않았으면 404. 캐시 무효화는 호출부."""
    portfolio = await db.scalar(select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id))
    if portfolio is None:
        raise NotFoundError(PORTFOLIO_NOT_FOUND)
    from app.services.rebalancing.plan_execution import cancel_pending_buy_legs

    # 삭제되면 알림은 CASCADE, 플랜 FK는 SET NULL이라 대기 매수만 게이트 없이 살아남는다
    await cancel_pending_buy_legs(db, portfolio_id=portfolio_id)
    # 환전 계획 알림도 FK가 SET NULL이라 계획 없이 계속 발동한다 — 계획과 함께 지운다(plans/122 B5)
    await db.execute(
        delete(ExchangeRateAlert).where(
            ExchangeRateAlert.user_id == user_id,
            ExchangeRateAlert.portfolio_id == portfolio_id,
            ExchangeRateAlert.source == FX_PLAN_ALERT_SOURCE,
        )
    )
    await db.delete(portfolio)
    await db.commit()


async def reorder_portfolios(db: AsyncSession, user_id: uuid.UUID, items: Sequence[PortfolioReorderItem]) -> None:
    """포트폴리오 순서를 일괄 갱신하고 커밋한다. user_id 소유 행만 바뀐다."""
    sort_case = case(
        *[(Portfolio.id == item.id, item.sort_order) for item in items],
        else_=Portfolio.sort_order,
    )
    await db.execute(
        update(Portfolio)
        .where(Portfolio.user_id == user_id, Portfolio.id.in_([item.id for item in items]))
        .values(sort_order=sort_case)
    )
    await db.commit()
