"""account_valuation.value_account — 두 총자산 엔진이 공유하는 계좌 금액 규칙(plans/193)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.portfolio.account_valuation import needs_usd_rate, value_account


def _pos(qty=10, avg=50_000, cur=60_000):
    return SimpleNamespace(qty=qty, avg_price=avg, current_price=cur)


def _snap(amount=10_000_000.0, invested=None, pnl=None):
    return SimpleNamespace(amount_krw=amount, invested_amount=invested, unrealized_pnl=pnl)


def _acc(asset_type="STOCK_KIS", manual_amount=None, real_estate_details=None, deposit_krw=None, deposit_usd=None):
    return SimpleNamespace(
        asset_type=asset_type,
        manual_amount=manual_amount,
        real_estate_details=real_estate_details,
        deposit_krw=deposit_krw,
        deposit_usd=deposit_usd,
    )


class TestSnapshotAccount:
    def test_stored_cost_basis_and_cash_split(self):
        positions = [_pos()]  # 평가 600,000
        v = value_account(_acc(), _snap(amount=1_000_000, invested=450_000, pnl=150_000), positions)
        assert (v.amount_krw, v.invested_krw, v.unrealized_pnl) == (1_000_000, 450_000, 150_000)
        assert v.stock_equity == pytest.approx(600_000)
        assert v.cash_krw == pytest.approx(400_000)
        assert v.positions is positions

    @pytest.mark.parametrize("stored", [None, 0])
    def test_missing_or_zero_cost_basis_recomputed_from_positions(self, stored):
        v = value_account(_acc(), _snap(invested=stored), [_pos(qty=10, avg=50_000, cur=60_000)])
        assert v.invested_krw == pytest.approx(500_000)
        assert v.unrealized_pnl == pytest.approx(100_000)

    def test_stock_account_without_position_rows_is_all_cash(self):
        """보유종목 행이 없으면 잔액 전체가 예수금 — 매입원가·손익은 저장값(자산탭 기준) 그대로."""
        v = value_account(_acc(), _snap(amount=10_000_000, invested=9_000_000, pnl=500_000), [])
        assert (v.invested_krw, v.unrealized_pnl) == (9_000_000, 500_000)
        assert (v.stock_equity, v.cash_krw) == (0.0, 10_000_000)

    def test_non_equity_account_keeps_stored_values_without_split(self):
        v = value_account(_acc(asset_type="CASH_OTHER"), _snap(amount=2_000_000, invested=1_000, pnl=None), [])
        assert (v.amount_krw, v.invested_krw, v.unrealized_pnl) == (2_000_000, 1_000, 0.0)
        assert (v.stock_equity, v.cash_krw) == (0.0, 0.0)


class TestNoSnapshotAccount:
    def test_stock_account_uses_positions_and_deposits(self):
        """예전 overview는 수기 금액이 없으면 0원으로 봤다 — 홈(build_asset_totals)과 같은 규칙으로 통일."""
        acc = _acc(deposit_krw=100_000, deposit_usd=10)
        v = value_account(acc, None, [_pos(qty=10, avg=50_000, cur=60_000)], usd_rate=1_400)
        assert v.amount_krw == pytest.approx(600_000 + 100_000 + 14_000)
        assert v.stock_equity == pytest.approx(600_000)
        assert v.cash_krw == pytest.approx(114_000)
        assert v.invested_krw == pytest.approx(500_000)
        assert v.unrealized_pnl == pytest.approx(100_000)

    def test_stock_account_positions_win_over_manual_amount(self):
        v = value_account(_acc(manual_amount=3_000_000), None, [_pos(qty=5, avg=100_000, cur=120_000)])
        assert v.amount_krw == pytest.approx(600_000)

    def test_manual_only_stock_account_counts_as_equity(self):
        v = value_account(_acc(manual_amount=3_000_000), None, [])
        assert (v.amount_krw, v.invested_krw, v.stock_equity, v.cash_krw) == (3_000_000, 3_000_000, 3_000_000, 0.0)

    def test_real_estate_subtracts_mortgage(self):
        acc = _acc(
            asset_type="REAL_ESTATE", manual_amount=500_000_000, real_estate_details={"mortgage_balance_krw": 2e8}
        )
        assert value_account(acc, None, []).amount_krw == pytest.approx(300_000_000)

    def test_empty_account_is_zero(self):
        v = value_account(_acc(), None, [])
        assert (v.amount_krw, v.invested_krw, v.unrealized_pnl) == (0.0, 0.0, 0.0)


def test_needs_usd_rate_only_for_unsnapshotted_stock_with_usd():
    assert needs_usd_rate(_acc(deposit_usd=5), None)
    assert not needs_usd_rate(_acc(deposit_usd=5), _snap())
    assert not needs_usd_rate(_acc(asset_type="BANK_ACCOUNT", deposit_usd=5), None)
    assert not needs_usd_rate(_acc(deposit_usd=0), None)
