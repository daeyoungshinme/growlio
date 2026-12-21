"""실 Postgres에서만 확인되는 SQL 경로 — ON CONFLICT upsert·claim, 연도 범위 필터 (plans/118 D1).

다른 테스트는 모두 mock이거나 SQL 컴파일만 확인해서, 제약 이름·ON CONFLICT 대상·타입 캐스트 오류가 운영에서야
드러났다. 여기서는 마이그레이션이 적용된 테스트 DB에 직접 붙는다.

`GROWLIO_TEST_DATABASE_URL`이 있을 때만 돈다(CI는 서비스 컨테이너 DB로 설정). 로컬 `.env`의 `DATABASE_URL`은
공유 Supabase일 수 있으므로 절대 쓰지 않는다. 각 테스트는 바깥 트랜잭션을 롤백해 흔적을 남기지 않는다.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.app_state import AppState
from app.models.asset import AssetAccount, AssetSnapshot, Transaction
from app.models.user import User
from app.utils.kst import today_kst

pytestmark = pytest.mark.db

_TEST_DB_URL = os.environ.get("GROWLIO_TEST_DATABASE_URL")


@pytest.fixture
async def pg() -> AsyncIterator[AsyncSession]:
    if not _TEST_DB_URL:
        if os.environ.get("CI"):
            # CI에서 변수가 빠지면(이름 변경·잡 env 정리) 4건이 조용히 skip되고 녹색이 됐다(plans/119 D1)
            pytest.fail("CI인데 GROWLIO_TEST_DATABASE_URL이 없다 — ci.yml backend 잡 env를 확인할 것")
        pytest.skip("GROWLIO_TEST_DATABASE_URL 미설정 — 실 DB 테스트는 CI 서비스 컨테이너에서만 돈다")
    engine = create_async_engine(_TEST_DB_URL, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            # 코드의 commit()은 savepoint만 확정하고, 바깥 트랜잭션은 끝에 롤백한다
            session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
            try:
                yield session
            finally:
                await session.close()
                await outer.rollback()
    finally:
        await engine.dispose()


async def _user_and_account(db: AsyncSession, tax_type: str = "GENERAL") -> tuple[User, AssetAccount]:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@test.local")
    db.add(user)
    await db.flush()
    account = AssetAccount(user_id=user.id, name="테스트", asset_type="STOCK_OTHER", data_source="MANUAL")
    account.tax_type = tax_type
    db.add(account)
    await db.flush()
    return user, account


class TestDurableState:
    async def test_set_durable_upserts_and_expires(self, pg: AsyncSession):
        from app.utils.durable_state import get_durable, set_durable

        key = f"test:{uuid.uuid4().hex}"
        await set_durable(pg, key, "1")
        await set_durable(pg, key, "2", ttl=3600)
        assert await get_durable(pg, key) == "2"
        assert await pg.scalar(select(func.count()).select_from(AppState).where(AppState.key == key)) == 1

        await set_durable(pg, key, "3", ttl=-1)
        pg.expire_all()  # core upsert는 identity map을 갱신하지 않는다 — 운영은 요청마다 새 세션
        assert await get_durable(pg, key) is None

    async def test_claim_durable_is_exclusive_until_expired(self, pg: AsyncSession):
        from app.utils.durable_state import claim_durable

        key = f"claim:{uuid.uuid4().hex}"
        assert await claim_durable(pg, key, ttl=3600) is True
        assert await claim_durable(pg, key, ttl=3600) is False

        row = await pg.get(AppState, key)
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await pg.flush()
        assert await claim_durable(pg, key, ttl=3600) is True


class TestSnapshotUpsert:
    async def test_same_account_date_updates_single_row(self, pg: AsyncSession):
        from app.services.accounts.snapshot_service import upsert_snapshot

        user, account = await _user_and_account(pg)
        d = date(2026, 11, 7)
        first = await upsert_snapshot(
            pg, account_id=account.id, user_id=user.id, snapshot_date=d, amount_krw=1_000_000, source="MANUAL"
        )
        second = await upsert_snapshot(
            pg,
            account_id=account.id,
            user_id=user.id,
            snapshot_date=d,
            amount_krw=1_200_000,
            source="MANUAL",
            invested_amount=900_000,
        )
        assert second.id == first.id
        await pg.refresh(second)
        count = await pg.scalar(
            select(func.count()).select_from(AssetSnapshot).where(AssetSnapshot.account_id == account.id)
        )
        assert count == 1
        assert float(second.amount_krw) == 1_200_000
        assert second.invested_amount is not None
        assert float(second.invested_amount) == 900_000


class TestYearRangeFilters:
    async def test_pension_contribution_counts_only_that_year(self, pg: AsyncSession):
        """plans/118 B3: extract(year) → 날짜 범위 조건 전환이 연 경계(12/31·1/1)를 그대로 지키는지."""
        from app.services.tax.pension_contribution_service import calc_pension_contribution_status

        user, account = await _user_and_account(pg, tax_type="IRP")
        for d, amount in ((date(2025, 12, 31), 100), (date(2026, 1, 1), 200), (date(2026, 12, 31), 300)):
            pg.add(
                Transaction(
                    user_id=user.id,
                    account_id=account.id,
                    transaction_type="DEPOSIT",
                    amount=amount,
                    transaction_date=d,
                )
            )
        await pg.flush()

        status = await calc_pension_contribution_status(user.id, 2026, pg)
        assert status["irp_deposit_krw"] == 500

    async def test_dividend_year_filters_keep_year_boundaries(self, pg: AsyncSession):
        """plans/129 B4: 배당 집계의 extract(year) → 날짜 범위 전환이 12/31·1/1 경계를 지키는지(date 바인딩 포함)."""
        from app.services.dividend.aggregator import get_annual_dividends_received
        from app.services.dividend.orchestrator import _fetch_received_dividends_by_ticker

        user, account = await _user_and_account(pg)
        for d, amount in ((date(2025, 12, 31), 100), (date(2026, 1, 1), 200), (date(2026, 12, 31), 300)):
            pg.add(
                Transaction(
                    user_id=user.id,
                    account_id=account.id,
                    transaction_type="DIVIDEND",
                    ticker="AAA",
                    amount=amount,
                    transaction_date=d,
                )
            )
        await pg.flush()

        assert await get_annual_dividends_received(user.id, pg, 2026) == 500
        by_ticker = await _fetch_received_dividends_by_ticker(pg, user.id, 2026)
        assert by_ticker == {"AAA": 500}


async def test_release_read_connection_returns_connection_to_pool():
    """plans/125 — 읽기 후 반납하면 풀의 checkedout이 0이 되고, 이후 쿼리는 새로 커넥션을 받는다."""
    if not _TEST_DB_URL:
        if os.environ.get("CI"):
            pytest.fail("CI인데 GROWLIO_TEST_DATABASE_URL이 없다")
        pytest.skip("GROWLIO_TEST_DATABASE_URL 미설정")
    from sqlalchemy import text

    from app.core.database import release_read_connection

    engine = create_async_engine(_TEST_DB_URL, pool_size=2, max_overflow=0)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await session.execute(text("SELECT 1"))
            assert engine.pool.checkedout() == 1  # type: ignore[attr-defined]
            await release_read_connection(session)
            assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
            assert (await session.execute(text("SELECT 2"))).scalar() == 2
    finally:
        await engine.dispose()


class TestDcaInitialValue:
    async def test_sums_each_accounts_snapshot_near_start(self, pg: AsyncSession):
        """계좌별 동기화 날짜가 달라도 시작 무렵 스냅샷을 계좌마다 하나씩 더한다(계획 143 A6)."""
        from app.services.dca_service import _get_initial_value

        user, a1 = await _user_and_account(pg)
        a2 = AssetAccount(user_id=user.id, name="두번째", asset_type="STOCK_OTHER", data_source="MANUAL")
        a3 = AssetAccount(user_id=user.id, name="나중 개설", asset_type="STOCK_OTHER", data_source="MANUAL")
        pg.add_all([a2, a3])
        await pg.flush()
        start = date(2026, 3, 1)
        pg.add_all(
            [
                AssetSnapshot(account_id=a1.id, user_id=user.id, snapshot_date=date(2026, 3, 2), amount_krw=1_000_000),
                AssetSnapshot(account_id=a1.id, user_id=user.id, snapshot_date=date(2026, 3, 9), amount_krw=9_000_000),
                # a2는 시작 직전 스냅샷만 있다
                AssetSnapshot(account_id=a2.id, user_id=user.id, snapshot_date=date(2026, 2, 20), amount_krw=2_000_000),
                # a3는 시작 31일 뒤에 처음 생겼다 — 시작 금액이 아니라 이후 적립
                AssetSnapshot(account_id=a3.id, user_id=user.id, snapshot_date=date(2026, 5, 1), amount_krw=5_000_000),
            ]
        )
        await pg.flush()

        assert await _get_initial_value(user.id, start, pg) == 3_000_000


class TestAllocationHistoryExcludedAccount:
    async def test_selected_excluded_account_has_history(self, pg: AsyncSession):
        """합산 제외 계좌도 계좌를 지정하면 추이를 보이고, 전체 집계에는 빠진다(계획 144 C1)."""
        from app.services.portfolio.portfolio_history_service import _fetch_monthly_by_asset_type

        user, included = await _user_and_account(pg)
        excluded = AssetAccount(
            user_id=user.id, name="합산 제외", asset_type="STOCK_OTHER", data_source="MANUAL", include_in_total=False
        )
        pg.add(excluded)
        await pg.flush()
        day = today_kst().replace(day=1)
        pg.add_all(
            [
                AssetSnapshot(account_id=included.id, user_id=user.id, snapshot_date=day, amount_krw=1_000_000),
                AssetSnapshot(account_id=excluded.id, user_id=user.id, snapshot_date=day, amount_krw=7_000_000),
            ]
        )
        await pg.flush()

        overall = await _fetch_monthly_by_asset_type(pg, user.id, day)
        assert sum(sum(v.values()) for v in overall.values()) == 1_000_000
        selected = await _fetch_monthly_by_asset_type(pg, user.id, day, excluded.id)
        assert sum(sum(v.values()) for v in selected.values()) == 7_000_000


async def test_dip_buy_mark_completed_serializes_double_submit():
    """plans/153 이관 — "추매했어요"를 두 번 눌러 동시에 온 두 요청: 설정·규칙 행 `FOR UPDATE`로 직렬화돼
    하나만 기록되고 여윳돈도 한 번만 빠진다. 두 커넥션이 실제로 commit해야 해 롤백 픽스처(`pg`) 대신
    직접 만들고 지운다(사용자 삭제 → CASCADE)."""
    if not _TEST_DB_URL:
        if os.environ.get("CI"):
            pytest.fail("CI인데 GROWLIO_TEST_DATABASE_URL이 없다")
        pytest.skip("GROWLIO_TEST_DATABASE_URL 미설정")
    import asyncio
    from unittest.mock import AsyncMock, patch

    from sqlalchemy import delete

    from app.exceptions import BadRequestError
    from app.models.dip_buy import DipBuyRule, DipBuySettings
    from app.services import dip_buy_service

    engine = create_async_engine(_TEST_DB_URL, pool_size=3, max_overflow=0)
    user_id = uuid.uuid4()
    try:
        async with AsyncSession(engine, expire_on_commit=False) as setup:
            setup.add(User(id=user_id, email=f"{uuid.uuid4().hex}@test.local"))
            await setup.flush()
            setup.add(DipBuySettings(user_id=user_id, reserve_krw=10_000_000, notify_mode="ON_REACH"))
            rule = DipBuyRule(
                user_id=user_id,
                index_ticker="QQQ",
                allocation_pct=100,
                tiers=[{"drawdown_pct": 10.0, "ratio_pct": 20.0}],
                completed=[],
                notified_tiers=[],
            )
            setup.add(rule)
            await setup.commit()
            rule_id = rule.id

        async def submit() -> object:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                try:
                    return await dip_buy_service.mark_completed(db, None, user_id, rule_id, None)
                except BadRequestError as e:
                    return e

        with patch.object(dip_buy_service, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0, "SPY": None})):
            results = await asyncio.gather(submit(), submit())

        assert sum(isinstance(r, BadRequestError) for r in results) == 1
        async with AsyncSession(engine) as check:
            saved_rule = await check.scalar(select(DipBuyRule).where(DipBuyRule.id == rule_id))
            saved_settings = await check.scalar(select(DipBuySettings).where(DipBuySettings.user_id == user_id))
            assert saved_rule is not None
            assert saved_settings is not None
            assert [c["tier"] for c in saved_rule.completed] == [0]
            assert float(saved_settings.reserve_krw) == 8_000_000  # 1천만 × 20% 한 번만
            # plans/176 — 기존 행은 직접 입력(MANUAL), 계좌 목록은 JSONB 빈 배열
            assert saved_settings.reserve_source == "MANUAL"
            assert saved_settings.reserve_account_ids == []
            assert float(saved_settings.reserve_keep_krw) == 0
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(delete(User).where(User.id == user_id))
            await cleanup.commit()
        await engine.dispose()


async def test_batch_sync_does_not_revert_concurrent_account_edits():
    """plans/156 A1 — 배치 동기화가 잡 시작 때 읽은 계좌를 merge하면 stale 컬럼이 커밋돼 대기 중 삭제·이름 수정을
    되돌렸다. 새로 읽은 행은 sync가 바꾼 컬럼만 UPDATE하므로 수정은 남고, 삭제된 계좌는 건너뛴다."""
    if not _TEST_DB_URL:
        if os.environ.get("CI"):
            pytest.fail("CI인데 GROWLIO_TEST_DATABASE_URL이 없다")
        pytest.skip("GROWLIO_TEST_DATABASE_URL 미설정")
    from unittest.mock import AsyncMock, patch

    from sqlalchemy import delete
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.cache_store import CacheStore
    from app.services.accounts import sync_all_service

    engine = create_async_engine(_TEST_DB_URL, pool_size=3, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    user_id = uuid.uuid4()
    try:
        async with session_factory() as setup:
            setup.add(User(id=user_id, email=f"{uuid.uuid4().hex}@test.local"))
            await setup.flush()
            renamed = AssetAccount(user_id=user_id, name="원래", asset_type="STOCK_OTHER", data_source="MANUAL")
            deleted = AssetAccount(user_id=user_id, name="삭제", asset_type="STOCK_OTHER", data_source="MANUAL")
            setup.add_all([renamed, deleted])
            await setup.commit()
        stale = [renamed, deleted]  # 잡이 시작할 때 읽은 detached 행(컬럼 전부 로드됨)

        async with session_factory() as edit:  # 잡 대기 중 사용자 수정
            (await edit.get(AssetAccount, renamed.id)).name = "수정"
            (await edit.get(AssetAccount, deleted.id)).is_active = False
            await edit.commit()

        async def fake_sync(account, db, cache):
            account.deposit_krw = 123
            await db.commit()

        with (
            patch.object(sync_all_service, "AsyncSessionLocal", session_factory),
            patch.object(sync_all_service, "get_cache_store", AsyncMock(return_value=CacheStore())),
            patch.object(sync_all_service, "sync_account", side_effect=fake_sync) as mock_sync,
        ):
            failed = await sync_all_service.sync_accounts(stale, "test")

        assert failed == []
        assert mock_sync.call_count == 1
        async with session_factory() as check:
            saved_renamed = await check.get(AssetAccount, renamed.id)
            saved_deleted = await check.get(AssetAccount, deleted.id)
            assert saved_renamed is not None
            assert saved_deleted is not None
            assert saved_renamed.name == "수정"
            assert float(saved_renamed.deposit_krw or 0) == 123
            assert saved_deleted.is_active is False
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(delete(User).where(User.id == user_id))
            await cleanup.commit()
        await engine.dispose()


class TestUsageDaily:
    async def test_record_usage_accumulates_per_day(self, pg: AsyncSession):
        """plans/158 C — 같은 날 같은 화면은 횟수가 더해지고(ON CONFLICT 복합 PK), 요약은 합계순."""
        from app.services.usage_service import record_usage, summarize_usage

        user, _ = await _user_and_account(pg)
        today = today_kst()
        await record_usage(pg, user.id, {"rebalancing:진단": 2, "home": 1}, day=today)
        await record_usage(pg, user.id, {"rebalancing:진단": 3}, day=today)
        await record_usage(pg, user.id, {"home": 1}, day=today - timedelta(days=1))

        summary = await summarize_usage(pg, user.id, days=7)
        assert summary[0] == ("rebalancing:진단", 5, 1, today)
        assert summary[1] == ("home", 2, 2, today)


class TestKeepaliveCronWindow:
    async def test_sql_window_matches_backend_constants(self, pg: AsyncSession):
        """깨우기 SQL의 시간 조건이 `scheduler_health_service.AWAKE_*`와 같은지 — 한 주를 5분 간격으로 비교."""
        import re
        from pathlib import Path

        from sqlalchemy import text

        from app.services.scheduler_health_service import AWAKE_FROM, AWAKE_UNTIL_NEXT_DAY

        sql = (Path(__file__).parents[1] / "scripts" / "supabase_keepalive_cron.sql").read_text(encoding="utf-8")
        where = re.search(r"as kst\) t\s+where (.+?)\$\$", sql, re.S)
        assert where is not None
        rows = await pg.execute(
            text(
                f"select kst, ({where.group(1)}) as awake from "
                "generate_series(timestamp '2026-12-07', timestamp '2026-12-13 23:55', interval '5 minutes') kst"
            )
        )
        checked = 0
        for kst, awake in rows:
            night_of = kst.date() - timedelta(days=1)
            expected = (kst.weekday() < 5 and kst.time() >= AWAKE_FROM) or (
                night_of.weekday() < 5 and kst.time() < AWAKE_UNTIL_NEXT_DAY
            )
            assert awake is expected, kst
            checked += 1
        assert checked == 7 * 24 * 12


class TestLastAcceptedOrderAt:
    async def test_ignores_failed_and_canceled_orders(self, pg: AsyncSession):
        """plans/169 C1 — 실패·취소된 주문은 빼고 계좌별 최신 접수 시각을 준다. user_id를 주면 그 사용자 것만."""
        from app.services.rebalancing.plan_gates import last_accepted_order_at

        user, account = await _user_and_account(pg)
        first = datetime(2026, 12, 4, 1, tzinfo=UTC)
        for hours, status, cancel in ((0, "SUCCESS", None), (1, "SUCCESS", "CANCEL_FAILED"), (2, "FAILED", None)):
            await _add_order(pg, user.id, account.id, first + timedelta(hours=hours), status, cancel)
        await _add_order(pg, user.id, account.id, first + timedelta(hours=3), "SUCCESS", "CANCELED")

        expected = {str(account.id): first + timedelta(hours=1)}
        assert await last_accepted_order_at(pg, [account.id]) == expected
        assert await last_accepted_order_at(pg, [account.id], user.id) == expected
        assert await last_accepted_order_at(pg, [account.id], uuid.uuid4()) == {}


async def _add_order(
    pg: AsyncSession, user_id: uuid.UUID, account_id: uuid.UUID, at: datetime, status: str, cancel: str | None
) -> None:
    from app.models.asset import RebalancingExecution, RebalancingExecutionResult

    execution = RebalancingExecution(user_id=user_id, executed_at=at)
    execution.result_items = [
        RebalancingExecutionResult(account_id=str(account_id), action="BUY", status=status, cancel_status=cancel)
    ]
    pg.add(execution)
    await pg.flush()


class TestBrokerTransactionImport:
    """증권사 입출금·배당 가져오기의 대조·장부 SQL(plans/203) — 날짜 차 abs·NOT IN 서브쿼리·부분 유니크."""

    async def _account(self, db: AsyncSession) -> AssetAccount:
        _user, account = await _user_and_account(db)
        account.data_source = "KIWOOM_API"
        account.tx_import_enabled = True
        account.tx_import_since = today_kst() - timedelta(days=30)
        await db.flush()
        return account

    async def test_import_match_delete_cycle(self, pg: AsyncSession):
        from app.models.asset import BrokerTransactionImport
        from app.providers.base import BrokerCashEvent
        from app.services.accounts.transaction_import_service import (
            apply_cash_events,
            forget_deleted_transaction,
        )

        account = await self._account(pg)
        day = today_kst() - timedelta(days=5)
        # 사용자가 먼저 직접 넣은 입금(하루 차이) — 증권사 행과 연결돼야 한다
        manual = Transaction(
            user_id=account.user_id,
            account_id=account.id,
            transaction_type="DEPOSIT",
            amount=500_000,
            transaction_date=day + timedelta(days=1),
        )
        pg.add(manual)
        await pg.flush()

        events = [
            BrokerCashEvent(kind="DEPOSIT", day=day, amount=500_000, currency="KRW", broker_key="a" * 64),
            BrokerCashEvent(kind="DEPOSIT", day=day, amount=500_000, currency="KRW", broker_key="b" * 64),
            BrokerCashEvent(
                kind="DIVIDEND", day=day, amount=8_460, currency="KRW", broker_key="c" * 64, ticker="005930"
            ),
        ]
        result, years = await apply_cash_events(pg, account, events, None)
        await pg.commit()
        # 첫 입금은 직접 입력과 연결, 같은 금액 두 번째 입금은 이미 연결된 행을 다시 고르지 않고 새로 만든다
        assert (result.matched, result.created) == (1, 2)
        assert years == {day.year}
        rows = (await pg.execute(select(Transaction).where(Transaction.account_id == account.id))).scalars().all()
        assert sorted((r.transaction_type, r.source) for r in rows) == [
            ("DEPOSIT", "BROKER"),
            ("DEPOSIT", "MANUAL"),
            ("DIVIDEND", "BROKER"),
        ]

        # 같은 이벤트를 다시 받아도 그대로(장부 멱등)
        again, _ = await apply_cash_events(pg, account, events, None)
        assert (again.matched, again.created) == (0, 0)

        # 사용자가 가져온 배당을 지우면 다시 들어오지 않는다
        dividend = next(r for r in rows if r.transaction_type == "DIVIDEND")
        await forget_deleted_transaction(pg, dividend.id)
        await pg.delete(dividend)
        await pg.commit()
        third, _ = await apply_cash_events(pg, account, events, None)
        assert third.created == 0
        ledger = await pg.scalar(select(BrokerTransactionImport).where(BrokerTransactionImport.broker_key == "c" * 64))
        assert ledger is not None
        assert ledger.status == "DELETED"

    async def test_dividend_same_ticker_date_links_existing_row(self, pg: AsyncSession):
        from app.providers.base import BrokerCashEvent
        from app.services.accounts.transaction_import_service import apply_cash_events

        account = await self._account(pg)
        day = today_kst() - timedelta(days=2)
        # 세전 금액으로 직접 넣은 배당 — 금액이 달라도 (계좌·종목·날짜) 유니크에 걸리므로 연결한다
        pg.add(
            Transaction(
                user_id=account.user_id,
                account_id=account.id,
                transaction_type="DIVIDEND",
                amount=10_000,
                transaction_date=day,
                ticker="005930",
            )
        )
        await pg.flush()
        event = BrokerCashEvent(
            kind="DIVIDEND", day=day, amount=8_460, currency="KRW", broker_key="d" * 64, ticker="005930"
        )
        result, _ = await apply_cash_events(pg, account, [event], None)
        await pg.commit()
        assert (result.matched, result.created) == (1, 0)

    async def test_two_broker_dividends_same_ticker_day_are_summed(self, pg: AsyncSession):
        """유니크(계좌·종목·날짜) 때문에 두 번째 행을 못 만든다 — 연결만 하면 금액이 빠져 더한다(plans/204)."""
        from app.providers.base import BrokerCashEvent
        from app.services.accounts.transaction_import_service import apply_cash_events

        account = await self._account(pg)
        day = today_kst() - timedelta(days=1)
        events = [
            BrokerCashEvent(kind="DIVIDEND", day=day, amount=1_000, currency="KRW", broker_key="s1", ticker="005930"),
            BrokerCashEvent(kind="DIVIDEND", day=day, amount=500, currency="KRW", broker_key="s2", ticker="005930"),
        ]
        result, _ = await apply_cash_events(pg, account, events, None)
        await pg.commit()
        again, _ = await apply_cash_events(pg, account, events, None)
        rows = (await pg.execute(select(Transaction).where(Transaction.account_id == account.id))).scalars().all()
        assert [float(r.amount) for r in rows] == [1_500.0]
        assert (result.created, result.updated, again.updated) == (1, 1, 0)

    async def test_monthly_interest_row_retyped_by_user_is_left_alone(self, pg: AsyncSession):
        from app.providers.base import BrokerCashEvent
        from app.services.accounts.transaction_import_service import apply_cash_events

        account = await self._account(pg)
        day = today_kst()
        first = BrokerCashEvent(kind="INTEREST", day=day, amount=100, currency="KRW", broker_key="r1")
        await apply_cash_events(pg, account, [first], None)
        row = await pg.scalar(select(Transaction).where(Transaction.account_id == account.id))
        assert row is not None
        row.transaction_type = "DEPOSIT"
        await pg.commit()
        second = BrokerCashEvent(kind="INTEREST", day=day, amount=50, currency="KRW", broker_key="r2")
        result, _ = await apply_cash_events(pg, account, [first, second], None)
        await pg.refresh(row)
        assert (row.transaction_type, float(row.amount), result.updated) == ("DEPOSIT", 100.0, 0)

    async def test_monthly_interest_grows_then_stays_deleted(self, pg: AsyncSession):
        from app.providers.base import BrokerCashEvent
        from app.services.accounts.transaction_import_service import apply_cash_events, forget_deleted_transaction

        account = await self._account(pg)
        day = today_kst()
        first = BrokerCashEvent(kind="INTEREST", day=day, amount=5_017, currency="KRW", broker_key="i1")
        second = BrokerCashEvent(kind="INTEREST", day=day, amount=1_000, currency="KRW", broker_key="i2")

        created, _ = await apply_cash_events(pg, account, [first], None)
        await pg.commit()
        grown, _ = await apply_cash_events(pg, account, [first, second], None)
        await pg.commit()
        assert (created.created, grown.created, grown.updated) == (1, 0, 1)
        rows = (
            (
                await pg.execute(
                    select(Transaction).where(
                        Transaction.account_id == account.id, Transaction.transaction_type == "INTEREST"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert [float(r.amount) for r in rows] == [6_017.0]

        # 사용자가 그 달 합계 행을 지우면 다시 만들지 않는다
        await forget_deleted_transaction(pg, rows[0].id)
        await pg.delete(rows[0])
        await pg.commit()
        after, _ = await apply_cash_events(pg, account, [first, second], None)
        assert (after.created, after.updated) == (0, 0)

    async def test_nestlio_claims_broker_row(self, pg: AsyncSession):
        from app.services.accounts.transaction_import_service import claim_broker_row_for_external

        account = await self._account(pg)
        day = today_kst() - timedelta(days=3)
        row = Transaction(
            user_id=account.user_id,
            account_id=account.id,
            transaction_type="DEPOSIT",
            amount=300_000,
            transaction_date=day,
            source="BROKER",
        )
        pg.add(row)
        await pg.flush()
        found = await claim_broker_row_for_external(pg, account.id, "DEPOSIT", 300_000, day + timedelta(days=2))
        assert found is not None
        assert found.id == row.id
        assert await claim_broker_row_for_external(pg, account.id, "DEPOSIT", 300_000, day + timedelta(days=5)) is None


class TestConfirmEstimates:
    async def test_confirm_then_confirm_again_then_delete(self, pg: AsyncSession):
        """추정 확정(행 잠금·OR 조회·Numeric 왕복) → 재요청은 건너뜀 → 지우면 추정으로 복귀 (plans/233)."""
        from app.models.asset import Position
        from app.models.trade import TradeRecord
        from app.schemas.trade import EstimateConfirmItem
        from app.services.portfolio.period_purchase_service import confirm_estimates, get_period_purchases

        user, account = await _user_and_account(pg)
        user_id, account_id = user.id, account.id
        days = (date(2026, 9, 30), date(2026, 10, 7), date(2026, 10, 9))
        for on, qty, cur in zip(days, (10, 10.3333, 5.5), (60_000, 60_000, 66_000), strict=True):
            snapshot = AssetSnapshot(
                account_id=account_id, user_id=user_id, snapshot_date=on, amount_krw=qty * cur, source="MANUAL"
            )
            pg.add(snapshot)
            await pg.flush()
            pg.add(
                Position(
                    account_id=account_id,
                    snapshot_id=snapshot.id,
                    ticker="005930",
                    market="KOSPI",
                    name="삼성전자",
                    qty=qty,
                    avg_price=60_000,
                    current_price=cur,
                )
            )
        await pg.commit()

        async def _summary():
            return await get_period_purchases(pg, user_id, date(2026, 10, 1), date(2026, 10, 31), date(2026, 10, 10))

        before = await _summary()
        assert [(t["side"], t["trade_id"]) for t in before["trades"]] == [("SELL", None), ("BUY", None)]
        items = [
            EstimateConfirmItem(
                account_id=account_id, ticker="005930", market="KOSPI", side=t["side"], estimated_on=t["estimated_on"]
            )
            for t in before["trades"]
        ]
        assert await confirm_estimates(pg, user_id, items, date(2026, 10, 10)) == (2, 0)
        assert await confirm_estimates(pg, user_id, items, date(2026, 10, 10)) == (0, 2)

        after = await _summary()
        assert all(t["trade_id"] for t in after["trades"])
        # 확정한 매도에는 거래세가 들어간다: 4.8333주 × 66,000원 × 0.20% (plans/237)
        tax = 637
        assert [t["fee"] for t in after["trades"]] == [tax, None]
        sold, estimated = after["sell_summary"], before["sell_summary"]
        assert sold["sold_amount_krw"] == estimated["sold_amount_krw"]
        assert sold["realized_pnl_krw"] == pytest.approx(estimated["realized_pnl_krw"] - tax)
        # 이번 기간 매수분(0.3333주)의 손익에서는 매도 직전 보유(10.3333주) 대비 비율만큼만 빠진다
        assert after["summary"]["total_pnl_krw"] == pytest.approx(
            before["summary"]["total_pnl_krw"] - tax * 0.3333 / 10.3333, abs=5
        )

        record = await pg.get(TradeRecord, after["trades"][0]["trade_id"])
        await pg.delete(record)
        await pg.commit()
        assert [t["source"] for t in (await _summary())["trades"]] == ["ESTIMATED", "MANUAL"]
