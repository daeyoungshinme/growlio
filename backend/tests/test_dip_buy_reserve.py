"""낙폭 추매 여윳돈 출처(plans/176) — 계좌 현금 합·남겨둘 금액·잔액 반영 전 추매·설정·완료 기록·API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.exceptions import BadRequestError
from app.services import dip_buy_calculator as calc
from app.services import dip_buy_reserve as reserve_mod
from app.services import dip_buy_service as svc
from app.services.dip_buy_reserve import ReserveAccount, ReserveAccounts

USER = uuid.uuid4()
TIERS = [dict(t) for t in calc.DEFAULT_TIERS]
T0 = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
A1, A2 = uuid.uuid4(), uuid.uuid4()


def _settings(**kw):
    base = dict(
        user_id=USER,
        reserve_krw=3_000_000.0,
        notify_mode="ON_REACH",
        notify_day=None,
        is_active=True,
        reserve_source="ACCOUNTS",
        reserve_account_ids=[str(A1), str(A2)],
        reserve_keep_krw=1_000_000.0,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _rule(**kw):
    base = dict(
        id=uuid.uuid4(),
        user_id=USER,
        index_ticker="QQQ",
        allocation_pct=100.0,
        tiers=TIERS,
        cycle_base_krw=None,
        completed=[],
        notified_tiers=[],
        is_active=True,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _loaded(*cash_as_of, live=True):
    ids = [A1, A2]
    return ReserveAccounts(
        [
            ReserveAccount(ids[i], f"계좌{i}", "STOCK_KIS", cash, 0.0, cash, as_of)
            for i, (cash, as_of) in enumerate(cash_as_of)
        ],
        None,
        live,
    )


def _done(amount, at, account=None):
    out = {"tier": 0, "amount_krw": amount, "done_at": at.isoformat()}
    if account is not None:
        out["account_id"] = str(account)
    return out


# ── 순수 계산 ───────────────────────────────────────────────


def test_pending_spent_only_after_that_accounts_as_of():
    as_of = {str(A1): T0, str(A2): T0 + timedelta(days=1)}
    completed = [
        _done(1_000_000, T0 - timedelta(hours=1), A1),  # A1 잔액에 이미 반영
        _done(2_000_000, T0 + timedelta(hours=1), A1),  # A1 동기화 뒤 → 반영 전
        _done(4_000_000, T0 + timedelta(hours=1), A2),  # A2는 하루 뒤 동기화 → 반영됨
    ]
    assert reserve_mod.pending_spent([completed], as_of) == 2_000_000


def test_pending_spent_unknown_account_uses_latest_as_of():
    as_of = {str(A1): T0, str(A2): T0 + timedelta(days=1)}
    completed = [_done(1e6, T0 + timedelta(hours=2)), _done(5e5, T0 + timedelta(days=2))]
    assert reserve_mod.pending_spent([completed], as_of) == 5e5


def test_pending_spent_never_confirmed_account_counts_all():
    assert reserve_mod.pending_spent([[_done(7e5, T0, A1)]], {str(A1): None}) == 7e5


def test_pending_spent_empty_after_cycle_reset():
    assert reserve_mod.pending_spent([[], None], {str(A1): T0}) == 0


def test_resolve_from_accounts_subtracts_keep_and_pending():
    rule_done = [_done(1_000_000, T0 + timedelta(hours=1), A1)]
    res = reserve_mod.resolve_from_accounts(_settings(), _loaded((5e6, T0), (3e6, T0)), [rule_done])
    assert res.reserve_krw == 6_000_000  # 8백만 − 남길 1백만 − 반영 전 1백만
    assert (res.pending_spent_krw, res.keep_krw, res.missing_account_count) == (1e6, 1e6, 0)


def test_resolve_from_accounts_floors_at_zero_and_counts_missing():
    res = reserve_mod.resolve_from_accounts(_settings(reserve_keep_krw=9e6), _loaded((5e6, T0)), [])
    assert res.reserve_krw == 0
    assert res.missing_account_count == 1


async def test_resolve_reserve_manual_reads_stored_value_without_db(mock_db):
    res = await reserve_mod.resolve_reserve(mock_db, None, USER, _settings(reserve_source="MANUAL"), [])
    assert (res.source, res.reserve_krw) == ("MANUAL", 3_000_000)
    mock_db.execute.assert_not_called()


def test_selected_account_ids_drops_invalid_and_duplicates():
    s = _settings(reserve_account_ids=[str(A1), "bad", str(A1), str(A2)])
    assert reserve_mod.selected_account_ids(s) == [A1, A2]


# ── 계좌 현금 읽기 ───────────────────────────────────────────


def _account(account_id, asset_type, **kw):
    base = dict(
        id=account_id,
        name="계좌",
        asset_type=asset_type,
        data_source="KIS_API",
        deposit_krw=None,
        deposit_usd=None,
        last_synced_at=T0,
        deposit_usd_synced_at=T0,
        manual_updated_at=None,
        created_at=T0 - timedelta(days=30),
    )
    base.update(kw)
    return SimpleNamespace(**base)


async def _load(mock_db, accounts, *, snapshots=()):
    result = MagicMock()
    result.scalars.return_value.all.return_value = accounts
    mock_db.execute = AsyncMock(return_value=result)
    with (
        patch(
            "app.services.accounts._snapshot_queries.latest_snapshot_rows",
            AsyncMock(return_value=list(snapshots)),
        ),
        patch("app.services.fx_plan_service.reserved_usd_by_account", AsyncMock(return_value={})),
        patch.object(reserve_mod, "_usd_rate", AsyncMock(return_value=(1400.0, True))),
    ):
        return await reserve_mod.load_reserve_accounts(mock_db, None, USER, [a.id for a in accounts])


async def test_load_reserve_accounts_sums_stock_usd_and_bank_snapshot(mock_db):
    stock = _account(A1, "STOCK_KIS", deposit_krw=1_000_000, deposit_usd=1000)
    bank = _account(A2, "BANK_ACCOUNT", data_source="MANUAL", manual_updated_at=T0 - timedelta(days=2))
    result = MagicMock()
    result.scalars.return_value.all.return_value = [bank, stock]  # 조회 순서와 무관하게 고른 순서로
    mock_db.execute = AsyncMock(return_value=result)
    snap = SimpleNamespace(amount_krw=4_000_000, created_at=T0)
    with (
        patch(
            "app.services.accounts._snapshot_queries.latest_snapshot_rows",
            AsyncMock(return_value=[(snap, bank)]),
        ),
        patch("app.services.fx_plan_service.reserved_usd_by_account", AsyncMock(return_value={A1: 200.0})),
        patch.object(reserve_mod, "_usd_rate", AsyncMock(return_value=(1400.0, False))),
    ):
        loaded = await reserve_mod.load_reserve_accounts(mock_db, None, USER, [A1, A2])
    stock_row, bank_row = loaded.accounts
    assert stock_row.deposit_usd == 800  # 여행용으로 둔 200달러 제외
    assert stock_row.cash_krw == 1_000_000 + 800 * 1400
    assert stock_row.as_of == T0
    assert bank_row.cash_krw == 4_000_000
    assert bank_row.as_of == T0 - timedelta(days=2)  # 수기 계좌는 매일 쓰는 스냅샷 시각이 아니라 수정 시각
    assert loaded.usd_rate_is_live is False


async def test_load_reserve_accounts_skips_rate_without_usd(mock_db):
    result = MagicMock()
    result.scalars.return_value.all.return_value = [_account(A1, "STOCK_KIS", deposit_krw=500_000)]
    mock_db.execute = AsyncMock(return_value=result)
    with patch.object(reserve_mod, "_usd_rate", AsyncMock()) as rate:
        loaded = await reserve_mod.load_reserve_accounts(mock_db, None, USER, [A1])
    rate.assert_not_awaited()
    assert loaded.gross_krw == 500_000


async def test_manual_account_never_edited_uses_created_at_not_daily_snapshot(mock_db):
    """plans/177 A1 — 수정한 적 없는 수기 계좌의 기준 시각은 매일 새로 생기는 스냅샷 시각이 아니다."""
    bank = _account(A2, "BANK_ACCOUNT", data_source="MANUAL")
    snap = SimpleNamespace(amount_krw=4_000_000, created_at=T0 + timedelta(days=1))
    loaded = await _load(mock_db, [bank], snapshots=[(snap, bank)])
    assert loaded.accounts[0].as_of == T0 - timedelta(days=30)
    assert loaded.accounts[0].is_manual is True
    # 계좌를 만든 뒤 기록한 추매는 스냅샷이 다시 써져도 반영 전으로 남는다
    assert reserve_mod.pending_spent([[_done(1e6, T0, A2)]], loaded.as_of_by_account) == 1e6


async def test_broker_usd_account_as_of_waits_for_usd_confirmation(mock_db):
    """plans/177 A2 — 해외 조회 실패로 달러가 옛 값이면 달러로 산 추매는 아직 반영 전."""
    stale_usd = _account(
        A1,
        "STOCK_KIS",
        deposit_krw=100_000,
        deposit_usd=1000,
        last_synced_at=T0 + timedelta(hours=2),
        deposit_usd_synced_at=T0 - timedelta(days=1),
    )
    loaded = await _load(mock_db, [stale_usd])
    assert loaded.accounts[0].as_of == T0 - timedelta(days=1)
    assert loaded.accounts[0].is_manual is False
    assert reserve_mod.pending_spent([[_done(7e5, T0, A1)]], loaded.as_of_by_account) == 7e5


async def test_broker_usd_never_confirmed_counts_as_unconfirmed(mock_db):
    acct = _account(A1, "STOCK_KIS", deposit_usd=500, deposit_usd_synced_at=None)
    assert (await _load(mock_db, [acct])).accounts[0].as_of is None


async def test_broker_without_usd_uses_last_synced_at(mock_db):
    acct = _account(A1, "STOCK_KIS", deposit_krw=100_000, deposit_usd_synced_at=None)
    assert (await _load(mock_db, [acct])).accounts[0].as_of == T0


async def test_load_reserve_accounts_empty_ids_no_query(mock_db):
    assert (await reserve_mod.load_reserve_accounts(mock_db, None, USER, [])).accounts == []
    mock_db.execute.assert_not_called()


async def test_validate_reserve_accounts(mock_db):
    with pytest.raises(BadRequestError):
        await reserve_mod.validate_reserve_accounts(mock_db, USER, [])
    result = MagicMock()
    result.scalars.return_value.all.return_value = [A1]
    mock_db.execute = AsyncMock(return_value=result)
    with pytest.raises(BadRequestError):  # 남의 계좌·부동산 계좌는 조회에서 빠진다
        await reserve_mod.validate_reserve_accounts(mock_db, USER, [A1, A2])
    await reserve_mod.validate_reserve_accounts(mock_db, USER, [A1, A1])


# ── 서비스 ──────────────────────────────────────────────────


def _db_with(mock_db, settings, rules):
    mock_db.scalar = AsyncMock(return_value=settings)
    result = MagicMock()
    result.scalars.return_value.all.return_value = rules
    mock_db.execute = AsyncMock(return_value=result)
    return mock_db


async def test_upsert_settings_accounts_stores_ids_and_keeps_manual_value(mock_db):
    settings = _settings(reserve_source="MANUAL", reserve_account_ids=[], reserve_keep_krw=0.0)
    _db_with(mock_db, settings, [])
    with patch.object(svc, "validate_reserve_accounts", AsyncMock()) as validate:
        await svc.upsert_settings(
            mock_db,
            USER,
            reserve_krw=None,
            notify_mode="ON_REACH",
            notify_day=None,
            is_active=True,
            reserve_source="ACCOUNTS",
            reserve_account_ids=[A2, A1, A2],
            reserve_keep_krw=500_000,
        )
    validate.assert_awaited_once_with(mock_db, USER, [A2, A1])
    assert settings.reserve_account_ids == [str(A2), str(A1)]
    assert (settings.reserve_source, settings.reserve_keep_krw, settings.reserve_krw) == ("ACCOUNTS", 5e5, 3e6)


async def test_upsert_settings_accounts_rebases_cycle_with_computed_reserve(mock_db):
    settings = _settings(reserve_source="MANUAL", reserve_account_ids=[], reserve_keep_krw=0.0)
    rule = _rule(allocation_pct=50.0, cycle_base_krw=5e6, completed=[{"tier": 0, "amount_krw": 2e6}])
    _db_with(mock_db, settings, [rule])
    with (
        patch.object(svc, "validate_reserve_accounts", AsyncMock()),
        patch.object(svc, "resolve_reserve", AsyncMock(return_value=SimpleNamespace(reserve_krw=8e6))) as resolve,
        patch.object(svc, "live_usd_rate_for_stored_reserve", AsyncMock(return_value=None)),
    ):
        await svc.upsert_settings(
            mock_db,
            USER,
            reserve_krw=None,
            notify_mode="ON_REACH",
            notify_day=None,
            is_active=True,
            reserve_source="ACCOUNTS",
            reserve_account_ids=[A1],
        )
    assert resolve.await_args.args[3] is settings  # 바뀐 설정(계좌 모드)으로 계산
    assert rule.cycle_base_krw == 5e6  # (계좌 여윳돈 8 + 이미 추매 2) × 50%


async def test_upsert_settings_unchanged_reserve_config_skips_rebase(mock_db):
    settings = _settings(reserve_account_ids=[str(A1)])
    _db_with(mock_db, settings, [_rule(cycle_base_krw=1e6)])
    with (
        patch.object(svc, "validate_reserve_accounts", AsyncMock()),
        patch.object(svc, "resolve_reserve", AsyncMock()) as resolve,
    ):
        await svc.upsert_settings(
            mock_db,
            USER,
            reserve_krw=None,
            notify_mode="MONTHLY_DAY",
            notify_day=25,
            is_active=True,
            reserve_source="ACCOUNTS",
            reserve_account_ids=[A1],
            reserve_keep_krw=1_000_000,
        )
    resolve.assert_not_awaited()
    assert settings.notify_day == 25


async def test_upsert_settings_manual_requires_amount(mock_db):
    with pytest.raises(BadRequestError):
        await svc.upsert_settings(
            mock_db, USER, reserve_krw=None, notify_mode="ON_REACH", notify_day=None, is_active=True
        )


async def test_upsert_settings_back_to_manual_keeps_selected_accounts(mock_db):
    settings = _settings()
    _db_with(mock_db, settings, [])
    await svc.upsert_settings(mock_db, USER, reserve_krw=2e6, notify_mode="ON_REACH", notify_day=None, is_active=True)
    assert (settings.reserve_source, settings.reserve_krw) == ("MANUAL", 2e6)
    assert settings.reserve_account_ids == [str(A1), str(A2)]


async def _complete(mock_db, settings, rule, account_id=None, loaded=None, amount=None, rate=None):
    _db_with(mock_db, settings, [rule])
    with (
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})),
        patch.object(svc, "live_usd_rate_for_stored_reserve", AsyncMock(return_value=rate)),
        patch.object(svc, "load_reserve_accounts", AsyncMock(return_value=loaded)) as load,
    ):
        await svc.mark_completed(mock_db, None, USER, rule.id, amount, account_id)
    return load


async def test_mark_completed_uses_live_rate_for_stored_base(mock_db):
    """기준액·완료 금액이 저장되므로 계좌 달러는 실환율로 계산한다(폴백 1300이면 사이클 내내 틀린다)."""
    settings, rule = _settings(), _rule()
    load = await _complete(mock_db, settings, rule, A2, _loaded((6e6, T0), (5e6, T0)), rate=(1450.0, True))
    assert load.await_args.kwargs["usd_rate"] == (1450.0, True)


async def test_mark_completed_rate_unavailable_changes_nothing(mock_db):
    from app.exceptions import ServiceUnavailableError

    settings, rule = _settings(), _rule()
    _db_with(mock_db, settings, [rule])
    with (
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})),
        patch.object(svc, "live_usd_rate_for_stored_reserve", AsyncMock(side_effect=ServiceUnavailableError("환율"))),
        pytest.raises(ServiceUnavailableError),
    ):
        await svc.mark_completed(mock_db, None, USER, rule.id, None, A2)
    assert rule.completed == []
    assert rule.cycle_base_krw is None
    mock_db.commit.assert_not_awaited()


async def test_current_reserve_passes_live_rate_in_account_mode(mock_db):
    settings = _settings()
    with (
        patch.object(svc, "live_usd_rate_for_stored_reserve", AsyncMock(return_value=(1450.0, True))) as live,
        patch.object(svc, "resolve_reserve", AsyncMock(return_value=SimpleNamespace(reserve_krw=1e6))) as resolve,
    ):
        assert await svc._current_reserve(mock_db, None, USER, settings, []) == 1e6
    live.assert_awaited_once()
    assert resolve.await_args.kwargs["usd_rate"] == (1450.0, True)


async def test_current_reserve_manual_mode_needs_no_rate(mock_db):
    with (
        patch.object(svc, "live_usd_rate_for_stored_reserve", AsyncMock()) as live,
        patch.object(svc, "resolve_reserve", AsyncMock(return_value=SimpleNamespace(reserve_krw=2e6))),
    ):
        await svc._current_reserve(mock_db, None, USER, _settings(reserve_source="MANUAL"), [])
    live.assert_not_awaited()


async def test_live_rate_for_stored_reserve_without_usd_skips_rate(mock_db):
    mock_db.scalar = AsyncMock(return_value=None)
    with patch("app.utils.currency.require_live_usd_krw", AsyncMock()) as require:
        assert await reserve_mod.live_usd_rate_for_stored_reserve(mock_db, None, USER, [A1]) is None
    require.assert_not_awaited()
    assert await reserve_mod.live_usd_rate_for_stored_reserve(mock_db, None, USER, []) is None


async def test_live_rate_for_stored_reserve_with_usd_requires_live(mock_db):
    mock_db.scalar = AsyncMock(return_value=A1)
    with (
        patch("app.utils.currency.require_live_usd_krw", AsyncMock(return_value=1450.0)),
        patch("app.core.database.release_read_connection", AsyncMock()) as release,
    ):
        assert await reserve_mod.live_usd_rate_for_stored_reserve(mock_db, None, USER, [A1]) == (1450.0, True)
        release.assert_awaited_once()
        release.reset_mock()
        await reserve_mod.live_usd_rate_for_stored_reserve(mock_db, None, USER, [A1], release_connection=False)
        release.assert_not_awaited()  # FOR UPDATE를 쥔 뒤엔 커밋하면 잠금이 풀린다


async def test_mark_completed_accounts_keeps_reserve_and_records_account(mock_db):
    settings, rule = _settings(), _rule()
    load = await _complete(mock_db, settings, rule, A2, _loaded((6e6, T0), (5e6, T0)))
    assert settings.reserve_krw == 3_000_000  # 계좌 모드는 저장값을 깎지 않는다(계좌 잔액이 줄어든다)
    assert rule.completed[0]["account_id"] == str(A2)
    assert rule.completed[0]["amount_krw"] == 2_000_000  # 여윳돈 1천만(11−1) × 20%
    assert rule.cycle_base_krw == 10_000_000
    load.assert_awaited_once()  # 계좌 현금은 잠그기 전에 한 번


async def test_mark_completed_single_account_is_picked_automatically(mock_db):
    settings, rule = _settings(reserve_account_ids=[str(A1)]), _rule()
    await _complete(mock_db, settings, rule, None, _loaded((11e6, T0)))
    assert rule.completed[0]["account_id"] == str(A1)


async def test_mark_completed_multiple_accounts_without_pick_records_none(mock_db):
    settings, rule = _settings(), _rule()
    await _complete(mock_db, settings, rule, None, _loaded((6e6, T0), (5e6, T0)))
    assert "account_id" not in rule.completed[0]


async def test_mark_completed_rejects_account_outside_selection(mock_db):
    with pytest.raises(BadRequestError):
        await _complete(mock_db, _settings(), _rule(), uuid.uuid4(), _loaded((6e6, T0)))


async def test_mark_completed_manual_ignores_account_and_subtracts(mock_db):
    settings, rule = _settings(reserve_source="MANUAL", reserve_krw=10e6), _rule()
    load = await _complete(mock_db, settings, rule, A1)
    load.assert_not_awaited()
    assert settings.reserve_krw == 8_000_000
    assert "account_id" not in rule.completed[0]


async def test_summarize_user_uses_account_reserve(mock_db):
    res = reserve_mod.ReserveResolution(source="ACCOUNTS", reserve_krw=5e6)
    with (
        patch.object(svc, "get_settings", AsyncMock(return_value=_settings())),
        patch.object(svc, "list_rules", AsyncMock(return_value=[_rule()])),
        patch.object(svc, "index_drawdowns", AsyncMock(return_value={"QQQ": -12.0})),
        patch.object(svc, "resolve_reserve", AsyncMock(return_value=res)),
        patch.object(svc, "dca_held_portfolios", AsyncMock(return_value=[])),
    ):
        out = await svc.summarize_user(mock_db, None, USER, with_etfs=False)
    assert out.reserve_krw == 5e6
    assert out.due_amount_krw == 1_000_000  # 계좌 여윳돈 5백만 × 20%


# ── API ─────────────────────────────────────────────────────


@pytest.fixture
def client():
    from tests.api_helpers import make_mock_db, make_user, setup_app

    app = setup_app(make_user(), make_mock_db())
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "body",
    [
        {"reserve_source": "ACCOUNTS"},  # 계좌 없음
        {"reserve_source": "ACCOUNTS", "reserve_account_ids": ["x"]},
        {"reserve_source": "ACCOUNTS", "reserve_account_ids": [str(A1)], "reserve_keep_krw": -1},
        {"notify_mode": "ON_REACH"},  # 직접 입력인데 금액 없음
        {"reserve_source": "BANK", "reserve_krw": 1},
    ],
)
def test_settings_validation_422(client, body):
    assert client.put("/api/v1/invest/dip-buy/settings", json=body).status_code == 422


def test_settings_and_complete_routes_pass_new_fields(client):
    rule_id = uuid.uuid4()
    with (
        patch.object(svc, "upsert_settings", AsyncMock()) as upsert,
        patch.object(svc, "mark_completed", AsyncMock()) as complete,
    ):
        body = {"reserve_source": "ACCOUNTS", "reserve_account_ids": [str(A1)], "reserve_keep_krw": 5e5}
        assert client.put("/api/v1/invest/dip-buy/settings", json=body).status_code == 204
        resp = client.post(f"/api/v1/invest/dip-buy/rules/{rule_id}/complete", json={"account_id": str(A1)})
        assert resp.status_code == 204
    kw = upsert.await_args.kwargs
    assert (kw["reserve_source"], kw["reserve_account_ids"], kw["reserve_keep_krw"], kw["reserve_krw"]) == (
        "ACCOUNTS",
        [A1],
        5e5,
        None,
    )
    assert complete.await_args.args[5] == A1


def test_get_status_serializes_account_reserve(client):
    settings = _settings()
    res = reserve_mod.resolve_from_accounts(
        settings, _loaded((6e6, T0), (5e6, None), live=False), [[_done(1e6, T0 + timedelta(hours=1), A1)]]
    )
    summary = svc.UserDipBuySummary(settings=settings, rules=[], next_notify_date=None, reserve=res)
    with patch.object(svc, "summarize_user", AsyncMock(return_value=summary)):
        data = client.get("/api/v1/invest/dip-buy").json()["settings"]
    # 반영 전 추매는 기준 시각이 없는 A2가 있어도 산 계좌(A1) 기준으로만 비교
    assert data["reserve_krw"] == 9_000_000  # 11 − 남길 1 − 반영 전 1
    assert data["manual_reserve_krw"] == 3_000_000
    assert data["reserve_source"] == "ACCOUNTS"
    assert data["reserve_account_ids"] == [str(A1), str(A2)]
    assert data["pending_spent_krw"] == 1_000_000
    assert data["usd_rate_is_live"] is False
    assert [a["cash_krw"] for a in data["reserve_accounts"]] == [6e6, 5e6]
    assert data["reserve_accounts"][1]["as_of"] is None
    assert data["reserve_accounts"][1]["is_manual"] is False
