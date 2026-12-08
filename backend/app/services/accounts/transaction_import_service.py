"""증권사 거래내역 → 입출금·배당·이자 자동 기록(plans/203).

계좌 동기화가 커밋된 뒤 같은 세션으로 부른다(`asset_service.sync_account`). 흐름:

1. 연동을 켠 계좌만, `max(연동 시작일, 오늘−겹침일)` ~ 오늘(KST)을 증권사에 묻는다. 매번 며칠을 겹쳐 읽어
   환율이 없어 건너뛴 행을 다음 동기화가 다시 시도한다 — 같은 거래는 장부(`broker_transaction_imports`)가 막는다.
2. 이미 있던 기록(직접 입력·nestlio)과 같은 거래면 새로 만들지 않고 장부에 연결만 한다(`MATCHED`).
   같은 계좌·유형·금액(±1원)·날짜 ±3일이고 아직 다른 증권사 거래에 연결되지 않은 행. 배당은 (계좌·종목·날짜)
   유니크(`uq_div_account_ticker_date`)도 본다.
3. 달러는 증권사 환율 → 그날 종가 환율 순. 둘 다 없으면 저장하지 않는다(고정 환율로 영구 기록 금지).

이 단계의 실패는 잔고 동기화를 실패로 만들지 않는다 — 호출부가 삼키고 Sentry에 남긴다.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import TX_IMPORT_DATA_SOURCES
from app.models.asset import AssetAccount, BrokerTransactionImport, Transaction
from app.providers.base import BrokerCashEvent, BrokerProvider
from app.services.dividend.ticker_label import resolve_dividend_ticker
from app.services.market_data.fx_history import fetch_usd_krw_on
from app.utils.cache_invalidation import invalidate_transaction_caches
from app.utils.cache_keys import CacheStoreType
from app.utils.kst import today_kst

logger = structlog.get_logger()

# 매번 다시 읽는 기간 — 증권사 정정·늦은 결제와 환율 조회 실패를 다음 동기화가 메운다
OVERLAP_DAYS = 10
# 직접 입력·nestlio 기록과 같은 거래로 보는 날짜 차이(입금일·결제일·기록일이 하루 이틀 어긋난다)
MATCH_WINDOW_DAYS = 3
MATCH_AMOUNT_TOLERANCE = 1.0
# 연동 시작일을 이보다 앞으로 둘 수 없다 — 첫 동기화가 한없이 긴 기간을 부르지 않게
MAX_BACKFILL_DAYS = 366

SOURCE_BROKER = "BROKER"
SOURCE_MANUAL = "MANUAL"
STATUS_IMPORTED = "IMPORTED"
STATUS_MATCHED = "MATCHED"
STATUS_DELETED = "DELETED"


@dataclass
class ImportResult:
    created: int = 0
    matched: int = 0
    skipped_fx: int = 0


def supports_tx_import(data_source: str) -> bool:
    return data_source in TX_IMPORT_DATA_SOURCES


def import_window(account: AssetAccount, today: date) -> tuple[date, date] | None:
    if not account.tx_import_enabled or account.tx_import_since is None:
        return None
    start = max(account.tx_import_since, today - timedelta(days=OVERLAP_DAYS))
    return (start, today) if start <= today else None


async def _amount_krw(event: BrokerCashEvent, cache: CacheStoreType) -> float | None:
    if event.currency == "KRW":
        return round(event.amount, 2)
    if event.currency != "USD":
        logger.warning("broker_tx_unsupported_currency", currency=event.currency)
        return None
    rate = event.fx_rate
    if not rate:
        found = await fetch_usd_krw_on(event.day, cache)
        rate = found[0] if found else None
    if not rate:
        return None
    return round(event.amount * rate, 2)


def _linked_transaction_ids():
    return select(BrokerTransactionImport.transaction_id).where(BrokerTransactionImport.transaction_id.is_not(None))


async def _find_match(
    db: AsyncSession, account: AssetAccount, kind: str, amount_krw: float, day: date, ticker: str | None
) -> Transaction | None:
    if kind == "DIVIDEND" and ticker:
        # 유니크 인덱스(계좌·종목·날짜)에 걸리는 행 — 금액이 달라도 같은 배당이다(세전·세후 차이 등)
        same_day = await db.scalar(
            select(Transaction).where(
                Transaction.account_id == account.id,
                Transaction.transaction_type == "DIVIDEND",
                Transaction.ticker == ticker,
                Transaction.transaction_date == day,
            )
        )
        if same_day is not None:
            return same_day
    stmt = (
        select(Transaction)
        .where(
            Transaction.account_id == account.id,
            Transaction.transaction_type == kind,
            Transaction.source == SOURCE_MANUAL,
            func.abs(Transaction.amount - amount_krw) <= MATCH_AMOUNT_TOLERANCE,
            Transaction.transaction_date.between(
                day - timedelta(days=MATCH_WINDOW_DAYS), day + timedelta(days=MATCH_WINDOW_DAYS)
            ),
            Transaction.id.not_in(_linked_transaction_ids()),
        )
        .order_by(func.abs(Transaction.transaction_date - day), Transaction.created_at)
        .limit(1)
    )
    return await db.scalar(stmt)


async def _cancel(db: AsyncSession, account: AssetAccount, event: BrokerCashEvent, amount_krw: float) -> int | None:
    """증권사가 취소한 거래 — 앞서 가져온 같은 거래 행을 지운다. 지운 행의 연도(없으면 None)."""
    row = await db.scalar(
        select(Transaction)
        .join(BrokerTransactionImport, BrokerTransactionImport.transaction_id == Transaction.id)
        .where(
            BrokerTransactionImport.account_id == account.id,
            BrokerTransactionImport.status == STATUS_IMPORTED,
            Transaction.transaction_type == event.kind,
            Transaction.transaction_date == event.day,
            func.abs(Transaction.amount - amount_krw) <= MATCH_AMOUNT_TOLERANCE,
        )
        .limit(1)
    )
    if row is None:
        logger.warning("broker_tx_cancel_original_missing", account_id=str(account.id), kind=event.kind)
        return None
    ledger = await db.scalar(select(BrokerTransactionImport).where(BrokerTransactionImport.transaction_id == row.id))
    if ledger is not None:
        ledger.status = STATUS_DELETED
        ledger.transaction_id = None
    year = row.transaction_date.year
    await db.delete(row)
    return year


async def apply_cash_events(
    db: AsyncSession,
    account: AssetAccount,
    events: list[BrokerCashEvent],
    cache: CacheStoreType,
) -> tuple[ImportResult, set[int]]:
    """증권사 이벤트를 장부·transactions에 반영한다(커밋은 호출부). (결과, 바뀐 거래 연도)."""
    result = ImportResult()
    years: set[int] = set()
    since = account.tx_import_since
    today = today_kst()
    events = [e for e in events if since is not None and since <= e.day <= today]
    if not events:
        return result, years

    seen = set(
        (
            await db.execute(
                select(BrokerTransactionImport.broker_key).where(
                    BrokerTransactionImport.account_id == account.id,
                    BrokerTransactionImport.broker_key.in_([e.broker_key for e in events]),
                )
            )
        )
        .scalars()
        .all()
    )

    for event in sorted(events, key=lambda e: (e.day, e.is_cancellation)):
        if event.broker_key in seen:
            continue
        amount_krw = await _amount_krw(event, cache)
        if amount_krw is None or amount_krw <= 0:
            result.skipped_fx += 1
            logger.warning("broker_tx_fx_unavailable", account_id=str(account.id), day=event.day.isoformat())
            continue  # 장부에 남기지 않는다 — 다음 동기화가 다시 시도한다
        seen.add(event.broker_key)

        if event.is_cancellation:
            year = await _cancel(db, account, event, amount_krw)
            if year is not None:
                years.add(year)
            db.add(
                BrokerTransactionImport(
                    user_id=account.user_id, account_id=account.id, broker_key=event.broker_key, status=STATUS_DELETED
                )
            )
            continue

        ticker, ticker_name = event.ticker, event.ticker_name
        if event.kind == "DIVIDEND":
            ticker, ticker_name = await resolve_dividend_ticker(
                db, account.user_id, account.id, event.ticker, event.ticker_name
            )

        match = await _find_match(db, account, event.kind, amount_krw, event.day, ticker)
        if match is not None:
            db.add(
                BrokerTransactionImport(
                    user_id=account.user_id,
                    account_id=account.id,
                    broker_key=event.broker_key,
                    transaction_id=match.id,
                    status=STATUS_MATCHED,
                )
            )
            # 같은 실행 안의 다음 이벤트가 이 행을 다시 고르지 않게 바로 반영한다
            await db.flush()
            result.matched += 1
            continue

        tx = Transaction(
            id=uuid.uuid4(),
            user_id=account.user_id,
            account_id=account.id,
            transaction_type=event.kind,
            amount=amount_krw,
            transaction_date=event.day,
            ticker=ticker,
            ticker_name=ticker_name,
            source=SOURCE_BROKER,
            notes=None if event.currency == "KRW" else f"증권사 거래내역 {event.amount:,.2f} {event.currency}",
        )
        db.add(tx)
        # 두 모델 사이에 relationship이 없어 한 flush 안의 INSERT 순서가 보장되지 않는다 — 장부 FK보다 먼저
        await db.flush()
        db.add(
            BrokerTransactionImport(
                user_id=account.user_id,
                account_id=account.id,
                broker_key=event.broker_key,
                transaction_id=tx.id,
                status=STATUS_IMPORTED,
            )
        )
        await db.flush()
        years.add(event.day.year)
        result.created += 1
    return result, years


async def import_account_cash_events(
    account: AssetAccount,
    provider: BrokerProvider,
    db: AsyncSession,
    cache: CacheStoreType,
) -> ImportResult | None:
    """연동을 켠 계좌의 증권사 입출금·배당을 가져온다. 대상이 아니면 None. 예외는 호출부가 처리한다."""
    if not supports_tx_import(account.data_source):
        return None
    window = import_window(account, today_kst())
    if window is None:
        return None
    events = await provider.fetch_cash_events(account, db, cache, *window)
    try:
        result, years = await apply_cash_events(db, account, events, cache)
        account.tx_imported_at = datetime.now(UTC)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    if result.created or years:
        await invalidate_transaction_caches(cache, account.user_id, *years)
    logger.info(
        "broker_tx_imported",
        account_id=str(account.id),
        created=result.created,
        matched=result.matched,
        skipped_fx=result.skipped_fx,
    )
    return result


async def forget_deleted_transaction(db: AsyncSession, transaction_id: uuid.UUID) -> None:
    """사용자가 지운 기록에 연결된 증권사 거래를 DELETED로 남긴다 — 다음 동기화가 다시 가져오지 않게(커밋은 호출부)."""
    rows = (
        (
            await db.execute(
                select(BrokerTransactionImport).where(BrokerTransactionImport.transaction_id == transaction_id)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = STATUS_DELETED
        row.transaction_id = None


async def claim_broker_row_for_external(
    db: AsyncSession,
    account_id: uuid.UUID,
    kind: str,
    amount_krw: float,
    day: date,
) -> Transaction | None:
    """nestlio가 보낸 입출금과 같은 증권사 가져오기 행 — 있으면 새로 만들지 말고 그 행에 nestlio 키를 붙인다."""
    return await db.scalar(
        select(Transaction)
        .where(
            Transaction.account_id == account_id,
            Transaction.transaction_type == kind,
            Transaction.source == SOURCE_BROKER,
            Transaction.external_ref.is_(None),
            func.abs(Transaction.amount - amount_krw) <= MATCH_AMOUNT_TOLERANCE,
            Transaction.transaction_date.between(
                day - timedelta(days=MATCH_WINDOW_DAYS), day + timedelta(days=MATCH_WINDOW_DAYS)
            ),
        )
        .order_by(func.abs(Transaction.transaction_date - day), Transaction.created_at)
        .limit(1)
        .with_for_update()
    )
