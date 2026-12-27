"""증권사 거래내역 → 입출금·배당·이자 자동 기록(plans/203).

계좌 동기화가 커밋된 뒤 같은 세션으로 부른다(`asset_service.sync_account`). 흐름:

1. 연동을 켠 계좌만, `max(연동 시작일, 오늘−겹침일이 속한 달의 1일)` ~ 오늘(KST)을 증권사에 묻는다. 매번 며칠을
   겹쳐 읽어 환율이 없어 건너뛴 행을 다음 동기화가 다시 시도한다 — 같은 거래는 장부(`broker_transaction_imports`)가
   막는다. 시작일이 그보다 앞이면 동기화마다 앞에서부터 두 달씩 더 읽는다(`backfill_window`) — 1년을 한 번에 읽으면
   메리츠는 수백 번 호출해 동기화 요청이 프론트 제한 시간(60초)을 넘는다. 진행 위치는 시작일별 키로 `app_state`에
   둔다(시작일을 바꾸면 처음부터 다시). 진행 위치가 최근 구간 시작보다 뒤처지면(서버가 오래 멈췄을 때) 그 틈도 메운다.
2. 이미 있던 기록(직접 입력·nestlio)과 같은 거래면 새로 만들지 않고 장부에 연결만 한다(`MATCHED`).
   같은 계좌·유형·금액(±1원)·날짜 ±3일이고 아직 다른 증권사 거래에 연결되지 않은 행. 배당은 (계좌·종목·날짜)
   유니크(`uq_div_account_ticker_date`)도 본다.
3. 달러는 증권사 환율 → 그날 종가 환율 순. 둘 다 없으면 저장하지 않는다(고정 환율로 영구 기록 금지).
4. 이자는 (월·통화)마다 한 행으로 합친다 — 메리츠는 예탁금 이용료가 매일 들어와 건별로 두면 거래 목록이 이자로
   덮인다(사용자 결정 2026-12-08). 그 달 이자가 늘면 같은 행의 금액·날짜를 고친다. 합계가 그 달 전체여야 하므로
   조회 기간은 겹침 시작일이 속한 달의 1일부터다. 직접 입력한 이자와는 대조하지 않는다(월 합계는 금액이 계속 바뀐다).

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
from app.core.database import release_read_connection
from app.models.asset import AssetAccount, BrokerTransactionImport, Transaction
from app.providers.base import BrokerCashEvent, BrokerProvider
from app.services.dividend.ticker_label import resolve_dividend_ticker
from app.services.market_data.fx_history import fetch_usd_krw_on
from app.utils.cache_invalidation import invalidate_transaction_caches
from app.utils.cache_keys import CacheStoreType
from app.utils.durable_state import get_durable, set_durable
from app.utils.kst import today_kst

logger = structlog.get_logger()

# 매번 다시 읽는 기간 — 증권사 정정·늦은 결제와 환율 조회 실패를 다음 동기화가 메운다
OVERLAP_DAYS = 10
# 직접 입력·nestlio 기록과 같은 거래로 보는 날짜 차이(입금일·결제일·기록일이 하루 이틀 어긋난다)
MATCH_WINDOW_DAYS = 3
MATCH_AMOUNT_TOLERANCE = 1.0
# 연동 시작일을 이보다 앞으로 둘 수 없다 — 첫 동기화가 한없이 긴 기간을 부르지 않게
MAX_BACKFILL_DAYS = 366
# 최근 구간보다 앞의 기간을 동기화 한 번에 몇 달씩 읽을지 — 메리츠 두 달 ≈ 호출 60번(20초 안팎)
BACKFILL_STEP_MONTHS = 2

SOURCE_BROKER = "BROKER"
SOURCE_MANUAL = "MANUAL"
STATUS_IMPORTED = "IMPORTED"
STATUS_MATCHED = "MATCHED"
STATUS_DELETED = "DELETED"


@dataclass
class ImportResult:
    created: int = 0
    matched: int = 0
    updated: int = 0
    skipped_fx: int = 0
    # 배당 행이 생기거나 바뀌거나 취소됐는지 — 아니면 종목별 배당 캐시(외부 추정 포함)를 남긴다(plans/213 A3).
    # 동기화마다 이자 월 행이 갱신돼 매번 배당 캐시까지 지우던 것을 막는다
    dividends_changed: bool = False


def supports_tx_import(data_source: str) -> bool:
    return data_source in TX_IMPORT_DATA_SOURCES


def import_window(account: AssetAccount, today: date) -> tuple[date, date] | None:
    if not account.tx_import_enabled or account.tx_import_since is None:
        return None
    # 월별 이자 합계가 그 달 전체가 되도록 겹침 시작일이 속한 달의 1일부터 읽는다
    start = max(account.tx_import_since, (today - timedelta(days=OVERLAP_DAYS)).replace(day=1))
    return (start, today) if start <= today else None


def _first_of_month_after(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def backfill_window(since: date, cursor: date | None, recent_start: date) -> tuple[date, date] | None:
    """최근 구간 앞의 아직 안 읽은 기간 중 가장 앞 두 달(달 경계에서 끊어 월별 이자 합계가 온전하다). 없으면 None."""
    start = max(cursor or since, since)
    if start >= recent_start:
        return None
    end = min(_first_of_month_after(start, BACKFILL_STEP_MONTHS), recent_start) - timedelta(days=1)
    return start, end


def backfill_cursor_key(account: AssetAccount) -> str:
    return f"tx_import_backfill:{account.id}:{account.tx_import_since}"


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
    stmt = (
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
    ticker: str | None = None
    if event.kind == "DIVIDEND":
        # 같은 날 다른 종목 배당의 금액이 취소액과 같으면 그 행을 지운다 — 가져올 때와 같은 해석으로
        # 종목을 맞춘다. 종목을 못 풀면 종목 없이 가져온 행만(plans/275 A1)
        ticker, _ = await resolve_dividend_ticker(db, account.user_id, account.id, event.ticker, event.ticker_name)
        stmt = stmt.where(Transaction.ticker == ticker if ticker else Transaction.ticker.is_(None))
    row = await db.scalar(stmt)
    if row is None:
        if event.kind == "DIVIDEND" and ticker:
            # 합치기는 종목이 있을 때만 일어난다(`_find_match` 같은 날 경로, plans/274 A1)
            year = await _cancel_merged_dividend_part(db, account, event, amount_krw, ticker)
            if year is not None:
                return year
        logger.warning("broker_tx_cancel_original_missing", account_id=str(account.id), kind=event.kind)
        return None
    ledger = await db.scalar(select(BrokerTransactionImport).where(BrokerTransactionImport.transaction_id == row.id))
    if ledger is not None:
        ledger.status = STATUS_DELETED
        ledger.transaction_id = None
    year = row.transaction_date.year
    await db.delete(row)
    return year


async def _cancel_merged_dividend_part(
    db: AsyncSession, account: AssetAccount, event: BrokerCashEvent, amount_krw: float, ticker: str
) -> int | None:
    """합친 배당 행(같은 종목·날짜 두 줄)에서 취소된 한 줄만 뺀다(plans/273). 뺀 행의 연도(없으면 None).

    합칠 때 두 번째 줄은 장부에 MATCHED로 같은 행에 걸린다 — 증권사 배당 행에 MATCHED가 걸려 있으면 합친 행이다.
    어느 줄이 취소됐는지는 모르니 MATCHED 하나를 지우고 IMPORTED는 남긴다 — 남은 줄이 나중에 취소되면
    금액이 맞아 `_cancel`이 행째 지운다.
    """
    stmt = (
        select(Transaction)
        .join(BrokerTransactionImport, BrokerTransactionImport.transaction_id == Transaction.id)
        .where(
            BrokerTransactionImport.account_id == account.id,
            BrokerTransactionImport.status == STATUS_MATCHED,
            Transaction.source == SOURCE_BROKER,
            Transaction.transaction_type == "DIVIDEND",
            Transaction.transaction_date == event.day,
            Transaction.amount - amount_krw > MATCH_AMOUNT_TOLERANCE,
            Transaction.ticker == ticker,
        )
        .limit(1)
    )
    row = await db.scalar(stmt)
    if row is None:
        return None
    ledger = await db.scalar(
        select(BrokerTransactionImport)
        .where(
            BrokerTransactionImport.transaction_id == row.id,
            BrokerTransactionImport.status == STATUS_MATCHED,
        )
        .limit(1)
    )
    if ledger is not None:
        ledger.status = STATUS_DELETED
        ledger.transaction_id = None
    row.amount = round(float(row.amount) - amount_krw, 2)
    if event.currency == "USD" and row.amount_usd is not None:
        row.amount_usd = round(max(float(row.amount_usd) - event.amount, 0.0), 2)
    logger.info("broker_tx_cancel_merged_dividend_part", account_id=str(account.id))
    return row.transaction_date.year


def interest_month_key(day: date, currency: str) -> str:
    return f"interest-month:{day:%Y-%m}:{currency}"


async def _apply_monthly_interest(
    db: AsyncSession,
    account: AssetAccount,
    events: list[BrokerCashEvent],
    cache: CacheStoreType,
    result: ImportResult,
    years: set[int],
) -> None:
    """이자 이벤트를 (월·통화)별 한 행으로 맞춘다. 장부 키는 `interest_month_key`."""
    groups: dict[str, list[BrokerCashEvent]] = {}
    for event in events:
        groups.setdefault(interest_month_key(event.day, event.currency), []).append(event)

    for key, group in groups.items():
        total = 0.0
        for event in group:
            amount_krw = await _amount_krw(event, cache)
            if amount_krw is None:
                break
            total += -amount_krw if event.is_cancellation else amount_krw
        else:
            await _upsert_monthly_interest(db, account, key, group, round(total, 2), result, years)
            continue
        result.skipped_fx += 1  # 한 건이라도 환산 못 하면 그 달은 다음 동기화로 미룬다(합계가 모자라지 않게)
        logger.warning("broker_tx_fx_unavailable", account_id=str(account.id), month_key=key)


async def _upsert_monthly_interest(
    db: AsyncSession,
    account: AssetAccount,
    key: str,
    group: list[BrokerCashEvent],
    total: float,
    result: ImportResult,
    years: set[int],
) -> None:
    last_day = max(e.day for e in group)
    paid = [e for e in group if not e.is_cancellation]
    currency = group[0].currency
    original = sum(e.amount for e in paid) - sum(e.amount for e in group if e.is_cancellation)
    notes = f"증권사 이자 {last_day.month}월 합계 {len(paid)}건" + (
        "" if currency == "KRW" else f" ({original:,.2f} {currency})"
    )
    # 달러 이자는 원래 달러 합계도 남긴다 — 화면이 달러로 보인다(plans/265)
    amount_usd = round(original, 2) if currency == "USD" and original > 0 else None
    ledger = await db.scalar(
        select(BrokerTransactionImport).where(
            BrokerTransactionImport.account_id == account.id, BrokerTransactionImport.broker_key == key
        )
    )
    if ledger is None:
        if total <= 0:
            return
        tx = Transaction(
            id=uuid.uuid4(),
            user_id=account.user_id,
            account_id=account.id,
            transaction_type="INTEREST",
            amount=total,
            amount_usd=amount_usd,
            transaction_date=last_day,
            source=SOURCE_BROKER,
            notes=notes,
        )
        db.add(tx)
        await db.flush()
        db.add(
            BrokerTransactionImport(
                user_id=account.user_id,
                account_id=account.id,
                broker_key=key,
                transaction_id=tx.id,
                status=STATUS_IMPORTED,
            )
        )
        await db.flush()
        years.add(last_day.year)
        result.created += 1
        return
    # 사용자가 지운 달(DELETED)은 다시 만들지 않는다
    if ledger.status != STATUS_IMPORTED or ledger.transaction_id is None or total <= 0:
        return
    row = await db.get(Transaction, ledger.transaction_id)
    # 사용자가 유형을 바꾼 행은 더 이상 이 달 이자 합계가 아니다 — 덮어쓰지 않는다
    if row is None or row.transaction_type != "INTEREST" or row.source != SOURCE_BROKER:
        return
    stored_usd = None if row.amount_usd is None else float(row.amount_usd)
    if (
        abs(float(row.amount) - total) < 0.005
        and row.transaction_date == last_day
        and row.notes == notes
        and stored_usd == amount_usd
    ):
        return
    years.update({row.transaction_date.year, last_day.year})
    row.amount = total
    row.amount_usd = amount_usd
    row.transaction_date = last_day
    row.notes = notes
    result.updated += 1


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
    interest = [e for e in events if e.kind == "INTEREST"]
    if interest:
        await _apply_monthly_interest(db, account, interest, cache, result, years)
    events = [e for e in events if e.kind != "INTEREST"]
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
                result.dividends_changed |= event.kind == "DIVIDEND"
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
        if match is not None and event.kind == "DIVIDEND" and match.source == SOURCE_BROKER:
            # 같은 종목·같은 날 증권사 배당이 두 줄(잔고 유형별 배정 등) — 유니크(계좌·종목·날짜)라 행을 나눌 수
            # 없으니 먼저 가져온 행에 더한다. 연결만 하면 두 번째 금액이 빠진다
            match.amount = round(float(match.amount) + amount_krw, 2)
            if event.currency == "USD" and match.amount_usd is not None:
                match.amount_usd = round(float(match.amount_usd) + event.amount, 2)
            elif match.amount_usd is not None:
                # 원화 배당이 달러 행에 더해졌다 — 남긴 달러 금액은 합계의 일부만 가리킨다.
                # 원화로 보이게 지운다(plans/269 A3)
                match.amount_usd = None
            years.add(match.transaction_date.year)
            result.updated += 1
            result.dividends_changed = True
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
            amount_usd=round(event.amount, 2) if event.currency == "USD" else None,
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
        result.dividends_changed |= event.kind == "DIVIDEND"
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
    if window is None or account.tx_import_since is None:
        return None
    cursor_key = backfill_cursor_key(account)
    saved = await get_durable(db, cursor_key, commit=False)
    backfill = backfill_window(account.tx_import_since, date.fromisoformat(saved) if saved else None, window[0])
    await release_read_connection(db)  # 증권사 호출 동안 커넥션을 붙잡지 않는다
    events = await provider.fetch_cash_events(account, db, cache, *window)
    if backfill is not None:
        events += await provider.fetch_cash_events(account, db, cache, *backfill)
    try:
        result, years = await apply_cash_events(db, account, events, cache)
        account.tx_imported_at = datetime.now(UTC)
        if backfill is not None:
            await set_durable(db, cursor_key, (backfill[1] + timedelta(days=1)).isoformat(), commit=False)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    if result.created or result.updated or years:
        await invalidate_transaction_caches(cache, account.user_id, *years, dividends_changed=result.dividends_changed)
    logger.info(
        "broker_tx_imported",
        account_id=str(account.id),
        created=result.created,
        matched=result.matched,
        updated=result.updated,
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
