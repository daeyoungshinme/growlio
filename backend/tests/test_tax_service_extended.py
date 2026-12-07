"""tax_service.py 추가 단위 테스트 (해외 포지션 상세 + 미실현 손익)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.tax.tax_service import get_tax_rates
from app.utils.kst import today_kst

_RATES_2025 = get_tax_rates(2025)


def _make_position(
    ticker="AAPL",
    market="NASDAQ",
    qty=10,
    avg_price=150_000.0,
    current_price=185_000.0,
    avg_price_usd=None,
    name=None,
    currency="USD",
):
    return SimpleNamespace(
        ticker=ticker,
        name=name or ticker,
        market=market,
        qty=qty,
        avg_price=avg_price,
        current_price=current_price,
        avg_price_usd=avg_price_usd,
        currency=currency,
    )


def _make_snap_acc(positions, tax_type="GENERAL"):
    snap = SimpleNamespace(id=uuid.uuid4(), position_items=positions)
    acc = SimpleNamespace(id=uuid.uuid4(), name="테스트 계좌", tax_type=tax_type)
    return snap, acc


class TestGetOverseasPositionsDetail:
    @pytest.mark.asyncio
    async def test_empty_rows_returns_empty_list(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)
        assert result == []

    @pytest.mark.asyncio
    async def test_domestic_market_positions_excluded(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        pos = _make_position(ticker="005930", market="KOSPI")
        snap, acc = _make_snap_acc([pos])

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(snap, acc)])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)
        assert result == []

    @pytest.mark.asyncio
    async def test_overseas_position_returns_pnl(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        pos = _make_position(avg_price=100_000.0, current_price=150_000.0, qty=10)
        snap, acc = _make_snap_acc([pos])

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(snap, acc)])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)

        assert len(result) == 1
        p = result[0]
        assert p["ticker"] == "AAPL"
        assert p["unrealized_pnl_krw"] == pytest.approx(500_000.0)
        assert p["unrealized_pnl_pct"] == pytest.approx(50.0)

    @pytest.mark.asyncio
    async def test_position_with_loss_has_negative_pnl(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        pos = _make_position(avg_price=200_000.0, current_price=150_000.0, qty=5)
        snap, acc = _make_snap_acc([pos])

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(snap, acc)])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)

        assert len(result) == 1
        assert result[0]["unrealized_pnl_krw"] < 0

    @pytest.mark.asyncio
    async def test_avg_price_usd_included_when_present(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        pos = _make_position(avg_price_usd=100.0)
        snap, acc = _make_snap_acc([pos])

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(snap, acc)])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)

        assert result[0]["avg_price_usd"] == 100.0

    @pytest.mark.asyncio
    async def test_tax_deferred_account_excluded(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_overseas_positions_detail

        pos = _make_position(avg_price=100_000.0, current_price=150_000.0, qty=10)
        snap, acc = _make_snap_acc([pos], tax_type="IRP")

        mock_db.execute = AsyncMock(return_value=MagicMock(all=MagicMock(return_value=[(snap, acc)])))
        result = await get_overseas_positions_detail(uuid.uuid4(), mock_db)
        assert result == []


class TestOverseasUnrealizedFromRows:
    def test_empty_rows_returns_zero(self):
        from app.services.tax.tax_service import _overseas_unrealized_from_rows

        assert _overseas_unrealized_from_rows([]) == 0.0

    def test_overseas_position_unrealized_gain(self):
        from app.services.tax.tax_service import _overseas_unrealized_from_rows

        pos = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=150_000.0, qty=10)
        snap = SimpleNamespace(id=uuid.uuid4(), position_items=[pos])
        acc = SimpleNamespace(id=uuid.uuid4(), tax_type="GENERAL")

        # 150_000 * 10 - 100_000 * 10
        assert _overseas_unrealized_from_rows([(snap, acc)]) == pytest.approx(500_000.0)

    def test_domestic_position_is_ignored(self):
        from app.services.tax.tax_service import _overseas_unrealized_from_rows

        pos_overseas = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=120_000.0, qty=5)
        pos_domestic = _make_position(
            ticker="005930", market="KOSPI", avg_price=60_000.0, current_price=70_000.0, qty=10
        )
        snap = SimpleNamespace(id=uuid.uuid4(), position_items=[pos_overseas, pos_domestic])
        acc = SimpleNamespace(id=uuid.uuid4(), tax_type="GENERAL")

        assert _overseas_unrealized_from_rows([(snap, acc)]) == pytest.approx(100_000.0)  # (120k-100k)*5

    def test_tax_deferred_account_excluded(self):
        from app.services.tax.tax_service import _overseas_unrealized_from_rows

        pos = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=150_000.0, qty=10)
        snap, acc = _make_snap_acc([pos], tax_type="ISA")

        assert _overseas_unrealized_from_rows([(snap, acc)]) == 0.0


class TestEstimateOverseasTransferTax:
    def test_gain_below_deduction_no_tax(self):
        from app.services.tax.tax_service import estimate_overseas_transfer_tax

        result = estimate_overseas_transfer_tax(2_000_000.0, year=2025)
        assert result["taxable_gain_krw"] == 0.0
        assert result["estimated_tax_krw"] == 0.0

    def test_gain_above_deduction_applies_22_pct(self):
        from app.services.tax.tax_service import estimate_overseas_transfer_tax

        # (1250만 - 250만) * 22% = 220만
        result = estimate_overseas_transfer_tax(12_500_000.0, year=2025)
        assert result["taxable_gain_krw"] == pytest.approx(10_000_000.0)
        assert result["estimated_tax_krw"] == pytest.approx(2_200_000.0)
        assert result["rate_pct"] == pytest.approx(22.0)
        assert result["deduction_krw"] == pytest.approx(2_500_000.0)

    def test_negative_gain_no_tax(self):
        from app.services.tax.tax_service import estimate_overseas_transfer_tax

        result = estimate_overseas_transfer_tax(-1_000_000.0, year=2025)
        assert result["taxable_gain_krw"] == 0.0
        assert result["estimated_tax_krw"] == 0.0

    def test_year_none_uses_current_year(self):
        from app.services.tax.tax_service import estimate_overseas_transfer_tax
        from app.utils.kst import today_kst

        result = estimate_overseas_transfer_tax(12_500_000.0, year=None)
        current_year_rates_result = estimate_overseas_transfer_tax(12_500_000.0, year=today_kst().year)
        assert result == current_year_rates_result

    def test_future_year_falls_back_to_closest(self):
        from app.services.tax.tax_service import estimate_overseas_transfer_tax

        # 2030년은 정의되지 않았으므로 가장 가까운 연도(2026)로 폴백
        result_future = estimate_overseas_transfer_tax(12_500_000.0, year=2030)
        result_2026 = estimate_overseas_transfer_tax(12_500_000.0, year=2026)
        assert result_future == result_2026


class TestMarketClassificationPinned:
    """세금 요약 미실현과 실현손익의 OTHER 판정이 갈리는 현재 동작 고정(세무 판단 보류 — docs/plans/105 D2)."""

    def test_other_market_excluded_from_unrealized_buckets(self):
        from app.services.tax.tax_service import _overseas_unrealized_from_rows

        pos = _make_position(ticker="XYZ", market="OTHER", avg_price=100_000.0, current_price=150_000.0, qty=10)
        assert _overseas_unrealized_from_rows([_make_snap_acc([pos])]) == 0.0

    def test_other_market_is_overseas_for_realized(self):
        from app.services.tax.overseas_realized_service import _is_overseas

        assert _is_overseas("OTHER") is True
        assert _is_overseas("KOSPI") is False


class TestTaxSummarySnapshotReadOnce:
    """get_tax_summary가 스냅샷을 한 번만 읽고, 넘겨받은 행이 있으면 다시 읽지 않는다(docs/plans/105 E)."""

    @staticmethod
    def _patches(rows_mock):
        from unittest.mock import patch

        base = "app.services.tax.tax_service"
        return (
            patch(f"{base}._latest_stock_rows", new=rows_mock),
            patch(f"{base}._calc_dividend_income", new=AsyncMock(return_value=0.0)),
            patch(f"{base}._calc_interest_income", new=AsyncMock(return_value=0.0)),
        )

    @pytest.mark.asyncio
    async def test_reads_once_when_rows_not_given(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_tax_summary

        pos = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=90_000.0, qty=10)
        rows_mock = AsyncMock(return_value=[_make_snap_acc([pos])])
        p1, p2, p3 = self._patches(rows_mock)
        with p1, p2, p3:
            result = await get_tax_summary(uuid.uuid4(), today_kst().year, mock_db)

        rows_mock.assert_awaited_once()
        assert result["overseas_unrealized_gain_krw"] == -100_000

    @pytest.mark.asyncio
    async def test_uses_given_rows_without_reading(self, mock_db, override_settings):
        from app.services.tax.tax_service import get_tax_summary

        rows_mock = AsyncMock(return_value=[])
        pos = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=90_000.0, qty=10)
        p1, p2, p3 = self._patches(rows_mock)
        with p1, p2, p3:
            result = await get_tax_summary(uuid.uuid4(), today_kst().year, mock_db, stock_rows=[_make_snap_acc([pos])])

        rows_mock.assert_not_awaited()
        assert result["overseas_unrealized_gain_krw"] == -100_000

    @pytest.mark.asyncio
    async def test_past_year_ignores_current_holdings(self, mock_db, override_settings):
        """지난 연도는 지금 보유의 미실현 손익·손실수확·대주주 경고를 섞지 않는다(plans/184 A2)."""
        from app.services.tax.tax_service import get_tax_summary

        rows_mock = AsyncMock(return_value=[])
        gain = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=200_000.0, qty=100)
        loss = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=50_000.0, qty=10)
        p1, p2, p3 = self._patches(rows_mock)
        with p1, p2, p3:
            result = await get_tax_summary(
                uuid.uuid4(),
                today_kst().year - 1,
                mock_db,
                overseas_realized_krw=5_000_000.0,
                stock_rows=[_make_snap_acc([gain, loss])],
            )

        rows_mock.assert_not_awaited()
        assert result["overseas_unrealized_gain_krw"] == 0
        assert result["harvesting_recommendations"] == []
        assert result["overseas_tax_estimated_krw"] == round((5_000_000 - 2_500_000) * 0.22)

    @pytest.mark.asyncio
    async def test_harvest_gate_ignores_unrealized_losses(self, mock_db, override_settings):
        """실현 이익 1,000만·미실현 손실 −800만 — 손실을 실현하면 세금이 줄므로 추천이 나와야 한다(plans/184 A3)."""
        from app.services.tax.tax_service import get_tax_summary

        loss = _make_position(market="NASDAQ", avg_price=100_000.0, current_price=20_000.0, qty=100)
        p1, p2, p3 = self._patches(AsyncMock(return_value=[]))
        with p1, p2, p3:
            result = await get_tax_summary(
                uuid.uuid4(),
                today_kst().year,
                mock_db,
                overseas_realized_krw=10_000_000.0,
                stock_rows=[_make_snap_acc([loss])],
            )

        assert result["overseas_tax_estimated_krw"] == 0  # 전부 실현 가정 추정은 그대로
        assert len(result["harvesting_recommendations"]) == 1
