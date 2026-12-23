"""rebalancing_service 단위 테스트."""

import uuid
from types import SimpleNamespace

import pytest

from app.services.rebalancing.service import analyze_rebalancing


def _make_portfolio(items: list[dict], base_type: str = "STOCK_ONLY") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        name="테스트 포트폴리오",
        base_type=base_type,
        items=items,
    )


def _make_overview(
    total_assets_krw: float | None = None,  # None이면 total_stock_krw와 동일 (예수금 0)
    total_stock_krw: float = 1_000_000,
    all_positions: list[dict] | None = None,
) -> dict:
    return {
        "total_assets_krw": total_assets_krw if total_assets_krw is not None else total_stock_krw,
        "total_stock_krw": total_stock_krw,
        "all_positions": all_positions or [],
    }


class TestAnalyzeRebalancingBuyCase:
    """매수 필요 케이스."""

    def test_buy_diff_and_shares(self):
        """현재 30%, 목표 50% → diff +700,000, shares 매수."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 300_000,
                    "current_price": 250_000,
                    "qty": 1,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.diff_krw == 700_000
        assert item.shares_to_trade == 3  # floor(1_000_000/250_000)=4, shares=4-1=3

    def test_not_held_position(self):
        """보유 없는 종목 → current_value=0, diff=target_value."""
        portfolio = _make_portfolio(
            [
                {"ticker": "TSLA", "name": "Tesla", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[])
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.current_value_krw == 0
        assert item.diff_krw == 1_000_000
        assert item.shares_to_trade is None  # current_price 없음


class TestAnalyzeRebalancingSellCase:
    """매도 필요 케이스."""

    def test_sell_diff_negative(self):
        """현재 80%, 목표 50% → diff 음수."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 50},
                {"ticker": "TSLA", "name": "Tesla", "market": "NASDAQ", "weight": 50},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 800_000,
                    "current_price": 200_000,
                    "qty": 4,
                },
                {
                    "ticker": "TSLA",
                    "market": "NASDAQ",
                    "name": "Tesla",
                    "value_krw": 200_000,
                    "current_price": 100_000,
                    "qty": 2,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        aapl = next(i for i in result.items if i.ticker == "AAPL")
        tsla = next(i for i in result.items if i.ticker == "TSLA")
        assert aapl.diff_krw == -300_000  # 매도
        assert tsla.diff_krw == 300_000  # 매수
        assert aapl.shares_to_trade == -2  # floor(500_000/200_000)=2, shares=2-4=-2


class TestCashItem:
    """CASH 항목 처리."""

    def test_cash_has_no_shares(self):
        """CASH 항목은 shares_to_trade=None."""
        portfolio = _make_portfolio(
            [
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 100},
            ]
        )
        overview = _make_overview(total_assets_krw=2_000_000, total_stock_krw=1_500_000)
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.shares_to_trade is None
        assert item.current_value_krw == 500_000  # 2M - 1.5M

    def test_cash_current_weight(self):
        """CASH 현재 비중 = (전체자산 - 주식자산) / base."""
        portfolio = _make_portfolio(
            [{"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 100}],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=600_000)
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        # base = total_assets = 1M, cash = 400K → 40%
        assert item.current_weight_pct == 40.0
        assert item.diff_krw == 600_000  # 목표 100% - 현재 40% → 60% = 600K 매수 필요


class TestTotalAssetsBaseType:
    """TOTAL_ASSETS base_type 테스트."""

    def test_base_is_total_assets(self):
        """base_type=TOTAL_ASSETS → base_value = total_assets_krw."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(
            total_assets_krw=2_000_000,
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000,
                    "current_price": 500_000,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        assert result.base_value_krw == 2_000_000
        item = result.items[0]
        assert item.target_value_krw == 2_000_000  # 100% of 2M


class TestUntrackedHoldings:
    """목표 포트폴리오에 없는 보유 종목 → 전량 매도 아이템으로 분류."""

    def test_untracked_appears_as_sell_item(self):
        """TSLA 보유 중인데 목표 포트폴리오에 없으면 items에 target=0 매도 아이템으로 포함."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 600_000,
                    "current_price": 200_000,
                    "qty": 3,
                },
                {
                    "ticker": "TSLA",
                    "market": "NASDAQ",
                    "name": "Tesla",
                    "value_krw": 400_000,
                    "current_price": 100_000,
                    "qty": 4,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        tsla = next(i for i in result.items if i.ticker == "TSLA")
        assert tsla.target_weight_pct == 0.0
        assert tsla.target_value_krw == 0.0
        assert tsla.diff_krw == -400_000  # 전량 매도
        assert tsla.shares_to_trade == -4  # qty=4 전량 매도 → -4


class TestShareCalculationEdgeCases:
    """주수 계산 엣지 케이스."""

    def test_buy_shares_no_overshoot(self):
        """매수 수량 × 현재가 ≤ 배분예산 — floor 기반으로 예산 초과 없음."""
        portfolio = _make_portfolio(
            [
                {"ticker": "ACE", "name": "ACE 나스닥", "market": "KR", "weight": 50},
                {"ticker": "SAMSUNGE", "name": "삼성전자우", "market": "KR", "weight": 50},
            ]
        )
        overview = _make_overview(
            total_stock_krw=600_000,
            all_positions=[
                {
                    "ticker": "ACE",
                    "market": "KR",
                    "name": "ACE 나스닥",
                    "value_krw": 0,
                    "current_price": 35_000,
                    "qty": 0,
                },
                {
                    "ticker": "SAMSUNGE",
                    "market": "KR",
                    "name": "삼성전자우",
                    "value_krw": 0,
                    "current_price": 230_000,
                    "qty": 0,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        for item in result.items:
            if item.shares_to_trade is not None and item.shares_to_trade > 0 and item.current_price_krw:
                actual_cost = item.shares_to_trade * item.current_price_krw
                assert actual_cost <= item.target_value_krw, (
                    f"{item.ticker}: {actual_cost} > {item.target_value_krw} 예산 초과!"
                )

    def test_zero_price_no_shares(self):
        """current_price=0이고 보유수량도 0이면 shares_to_trade=None (계산 불가)."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {"ticker": "AAPL", "market": "NASDAQ", "name": "Apple", "value_krw": 500_000, "current_price": 0},
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        assert result.items[0].shares_to_trade is None

    def test_zero_price_with_holding_falls_back_to_implied_price(self):
        """current_price=0이지만 보유수량>0이면 value_krw/qty를 폴백 가격으로 사용해 매도 수량 계산."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 0},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000,
                    "current_price": 0,
                    "qty": 10,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        # implied_price = 1_000_000/10 = 100_000, target_qty = floor(0/100_000) = 0, shares = 0-10 = -10
        assert item.shares_to_trade == -10

    def test_untracked_item_sells_full_qty_even_without_price(self):
        """목표 포트폴리오에 없는(untracked) 보유 종목은 가격 데이터가 없어도 전량 매도 수량 계산."""
        portfolio = _make_portfolio(
            [
                {"ticker": "MSFT", "name": "Microsoft", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "MSFT",
                    "market": "NASDAQ",
                    "name": "Microsoft",
                    "value_krw": 500_000,
                    "current_price": 200_000,
                    "qty": 2.5,
                },
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 300_000,
                    "current_price": None,
                    "qty": 3,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        aapl = next(i for i in result.items if i.ticker == "AAPL")
        assert aapl.shares_to_trade == -3

    def test_no_positions_zero_base(self):
        """보유 자산이 없어 base_krw=0 이면 current_weight_pct=0."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(total_stock_krw=0, all_positions=[])
        result = analyze_rebalancing(portfolio, overview)
        assert result.base_value_krw == 0
        assert result.items[0].current_weight_pct == 0.0

    def test_new_portfolio_cash_only(self):
        """신규 포트폴리오: 주식 미보유, 예수금 600,000원 → 비중별 수량 정상 계산."""
        portfolio = _make_portfolio(
            [
                {"ticker": "ACE", "name": "ACE 나스닥", "market": "KR", "weight": 50},
                {"ticker": "SAMSUNGE", "name": "삼성전자우", "market": "KR", "weight": 50},
            ]
        )
        overview = _make_overview(
            total_stock_krw=0,
            total_assets_krw=600_000,
            all_positions=[
                {
                    "ticker": "ACE",
                    "market": "KR",
                    "name": "ACE 나스닥",
                    "value_krw": 0,
                    "current_price": 35_000,
                    "qty": 0,
                },
                {
                    "ticker": "SAMSUNGE",
                    "market": "KR",
                    "name": "삼성전자우",
                    "value_krw": 0,
                    "current_price": 230_000,
                    "qty": 0,
                },
            ],
        )
        result = analyze_rebalancing(portfolio, overview)
        ace = next(i for i in result.items if i.ticker == "ACE")
        samsung = next(i for i in result.items if i.ticker == "SAMSUNGE")
        assert result.base_value_krw == 600_000
        assert ace.shares_to_trade == 8  # floor(300_000/35_000)=8
        assert samsung.shares_to_trade == 1  # floor(300_000/230_000)=1
        assert ace.shares_to_trade * ace.current_price_krw <= ace.target_value_krw
        assert samsung.shares_to_trade * samsung.current_price_krw <= samsung.target_value_krw


class TestWeightValidation:
    """Pydantic 비중 합계 검증."""

    def test_weight_sum_not_100_raises(self):
        from pydantic import ValidationError

        from app.schemas.portfolio import PortfolioCreate, PortfolioItem

        with pytest.raises(ValidationError, match="비중 합계"):
            PortfolioCreate(
                name="테스트",
                items=[
                    PortfolioItem(ticker="AAPL", name="Apple", market="NASDAQ", weight=60),
                    PortfolioItem(ticker="TSLA", name="Tesla", market="NASDAQ", weight=30),
                ],
            )

    def test_negative_weight_raises_even_when_sum_is_100(self):
        from pydantic import ValidationError

        from app.schemas.portfolio import PortfolioCreate, PortfolioItem

        with pytest.raises(ValidationError, match="0~100"):
            PortfolioCreate(
                name="테스트",
                items=[
                    PortfolioItem(ticker="AAPL", name="Apple", market="NASDAQ", weight=110),
                    PortfolioItem(ticker="TSLA", name="Tesla", market="NASDAQ", weight=-10),
                ],
            )

    def test_blank_ticker_raises(self):
        from pydantic import ValidationError

        from app.schemas.portfolio import PortfolioCreate, PortfolioItem

        with pytest.raises(ValidationError, match="종목 코드"):
            PortfolioCreate(
                name="테스트",
                items=[
                    PortfolioItem(ticker="AAPL", name="Apple", market="NASDAQ", weight=100),
                    PortfolioItem(ticker=" ", name="", market="KOSPI", weight=0),
                ],
            )

    def test_weight_sum_100_ok(self):
        from app.schemas.portfolio import PortfolioCreate, PortfolioItem

        schema = PortfolioCreate(
            name="테스트",
            items=[
                PortfolioItem(ticker="AAPL", name="Apple", market="NASDAQ", weight=70),
                PortfolioItem(ticker="TSLA", name="Tesla", market="NASDAQ", weight=30),
            ],
        )
        assert len(schema.items) == 2

    def test_empty_items_raises(self):
        from pydantic import ValidationError

        from app.schemas.portfolio import PortfolioCreate

        with pytest.raises(ValidationError, match="최소 1개"):
            PortfolioCreate(name="테스트", items=[])


# ── _div_info 순수 함수 ─────────────────────────────────────


class TestDivInfo:
    def test_none_map_returns_none_zero(self):
        from app.services.rebalancing.analysis_items import _div_info

        assert _div_info("AAPL", "NASDAQ", None) == (None, 0.0)

    def test_ticker_not_in_map_returns_none_zero(self):
        from app.services.rebalancing.analysis_items import _div_info

        div_map = {("TSLA", "NASDAQ"): {"dividend_yield": 1.5, "estimated_annual_krw": 1000}}
        assert _div_info("AAPL", "NASDAQ", div_map) == (None, 0.0)

    def test_with_positive_yield(self):
        from app.services.rebalancing.analysis_items import _div_info

        div_map = {("AAPL", "NASDAQ"): {"dividend_yield": 2.5, "estimated_annual_krw": 50_000}}
        yp, annual = _div_info("AAPL", "NASDAQ", div_map)
        assert yp == pytest.approx(2.5)
        assert annual == pytest.approx(50_000.0)

    def test_zero_yield_and_annual_returns_none_zero(self):
        from app.services.rebalancing.analysis_items import _div_info

        div_map = {("AAPL", "NASDAQ"): {"dividend_yield": 0, "estimated_annual_krw": 0}}
        assert _div_info("AAPL", "NASDAQ", div_map) == (None, 0.0)

    def test_only_annual_positive_returns_none_and_annual(self):
        from app.services.rebalancing.analysis_items import _div_info

        div_map = {("AAPL", "NASDAQ"): {"dividend_yield": 0, "estimated_annual_krw": 30_000}}
        yp, annual = _div_info("AAPL", "NASDAQ", div_map)
        assert yp is None
        assert annual == pytest.approx(30_000.0)


# ── KR_PROPERTY 시장 ────────────────────────────────────────


class TestKrPropertyItem:
    def test_kr_property_uses_real_estate_value(self):
        """KR_PROPERTY 항목은 REAL_ESTATE 계좌 값 합산."""
        portfolio = _make_portfolio(
            [
                {"ticker": "HOUSE", "name": "아파트", "market": "KR_PROPERTY", "weight": 100},
            ]
        )
        overview = {
            "total_assets_krw": 500_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 300_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.shares_to_trade is None
        assert item.current_value_krw == pytest.approx(300_000_000)

    def test_kr_property_no_real_estate_accounts_gives_zero(self):
        """REAL_ESTATE 계좌 없으면 current_value=0."""
        portfolio = _make_portfolio(
            [
                {"ticker": "HOUSE", "name": "아파트", "market": "KR_PROPERTY", "weight": 100},
            ]
        )
        overview = {
            "total_assets_krw": 1_000_000,
            "total_stock_krw": 1_000_000,
            "all_positions": [],
            "accounts": [],
        }
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.current_value_krw == 0


# ── KR_PROPERTY 항목 없이 REAL_ESTATE 계좌만 있는 경우 ──────
# (포트폴리오 목표 항목에 부동산을 명시적으로 넣지 않은 흔한 케이스에서
#  부동산 계좌 잔액이 기준자산(base_krw)/CASH 버킷에 섞여 매수·매도 금액이
#  부풀려지던 버그의 회귀 테스트)


class TestRealEstateExcludedWithoutPropertyItem:
    def test_stock_only_base_excludes_real_estate(self):
        """STOCK_ONLY: 부동산 항목이 없으면 base_krw·주식 목표금액·CASH 현재값 모두 부동산 제외."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 80},
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 20},
            ]
        )
        overview = {
            # 총자산 10M = 주식 6M + 부동산 2M + 순수 현금 2M
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 6_000_000,
            "all_positions": [
                {"ticker": "AAPL", "market": "NASDAQ", "value_krw": 6_000_000, "current_price": 100_000, "qty": 60},
            ],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 2_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        # base_krw = total_stock(6M) + max(0, total_assets(10M) - total_stock(6M) - real_estate(2M)) = 8M
        assert result.base_value_krw == pytest.approx(8_000_000)

        by_ticker = {i.ticker: i for i in result.items}
        assert by_ticker["AAPL"].target_value_krw == pytest.approx(6_400_000)  # 8M * 80%
        assert by_ticker["CASH"].current_value_krw == pytest.approx(2_000_000)  # 10M - 6M - 2M(부동산)
        assert by_ticker["CASH"].target_value_krw == pytest.approx(1_600_000)  # 8M * 20%

    def test_total_assets_base_excludes_real_estate(self):
        """TOTAL_ASSETS: 부동산 항목이 없으면 base_krw에서 부동산 값을 제외한다."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ],
            base_type="TOTAL_ASSETS",
        )
        overview = {
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 6_000_000,
            "all_positions": [
                {"ticker": "AAPL", "market": "NASDAQ", "value_krw": 6_000_000, "current_price": 100_000, "qty": 60},
            ],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 2_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        assert result.base_value_krw == pytest.approx(8_000_000)
        assert result.items[0].target_value_krw == pytest.approx(8_000_000)

    def test_available_cash_krw_excludes_real_estate_fallback(self):
        """total_deposit_krw가 없을 때 쓰이는 available_cash_krw 폴백도 부동산을 제외한다."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = {
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 6_000_000,
            "all_positions": [],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 2_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        # 10M - 6M(주식) - 2M(부동산) = 2M (부동산 미차감 시 4M로 잘못 계산됨)
        assert result.available_cash_krw == pytest.approx(2_000_000)

    def test_drift_summary_excludes_real_estate(self):
        """compute_portfolio_drift_summary()도 base_krw에서 부동산을 제외해야 드리프트가 정확하다."""
        from app.services.rebalancing.service import compute_portfolio_drift_summary

        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 80},
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 20},
            ]
        )
        overview = {
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 6_000_000,
            "all_positions": [
                {"ticker": "AAPL", "market": "NASDAQ", "value_krw": 6_000_000, "current_price": 100_000, "qty": 60},
            ],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 2_000_000, "include_in_total": True},
            ],
        }
        summary = compute_portfolio_drift_summary(portfolio, overview)
        # base_krw = 8M → AAPL current_weight = 6M/8M = 75%, target 80% → drift 5%p
        # (부동산 미차감 시 base_krw=10M → current_weight 60%, drift 20%p로 과대평가됨)
        assert summary.max_drift_pct == pytest.approx(5.0)


# ── CASH_EQUIVALENT(현금성 자산) 항목 ───────────────────────


class TestCashEquivalentItem:
    def test_uses_bank_type_account_balances(self):
        """CASH_EQUIVALENT 항목은 BANK_ACCOUNT/DEPOSIT 계좌 잔액 합산."""
        portfolio = _make_portfolio(
            [
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 100,
                },
            ]
        )
        overview = {
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 3_000_000, "include_in_total": True},
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 2_000_000, "include_in_total": True},
                {"asset_type": "DEPOSIT", "amount_krw": 1_000_000, "include_in_total": True},
                # 브로커 예수금 계좌는 집계 대상 아님
                {"asset_type": "STOCK_KIS", "amount_krw": 4_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        item = result.items[0]
        assert item.shares_to_trade is None
        assert item.current_price_krw is None
        assert item.current_value_krw == pytest.approx(6_000_000)

    def test_cash_other_account_not_counted(self):
        """CASH_OTHER(예수금·기타)는 개별 종목을 보유할 수 있는 브로커성 계좌이므로
        CASH_EQUIVALENT(현금성 자산)에 더 이상 합산되지 않는다."""
        portfolio = _make_portfolio(
            [
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 100,
                },
            ]
        )
        overview = {
            "total_assets_krw": 5_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "CASH_OTHER", "amount_krw": 5_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        assert result.items[0].current_value_krw == 0

    def test_no_bank_type_accounts_gives_zero(self):
        portfolio = _make_portfolio(
            [
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 100,
                },
            ]
        )
        overview = {
            "total_assets_krw": 1_000_000,
            "total_stock_krw": 1_000_000,
            "all_positions": [],
            "accounts": [],
        }
        result = analyze_rebalancing(portfolio, overview)
        assert result.items[0].current_value_krw == 0

    def test_excluded_account_not_counted(self):
        """include_in_total=False 계좌는 합산에서 제외."""
        portfolio = _make_portfolio(
            [
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 100,
                },
            ]
        )
        overview = {
            "total_assets_krw": 1_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 1_000_000, "include_in_total": False},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        assert result.items[0].current_value_krw == 0

    def test_no_double_count_with_cash_item(self):
        """CASH(브로커 예수금)와 CASH_EQUIVALENT가 함께 있으면 CASH_EQUIVALENT가 차지한 금액이
        CASH의 '전체 비주식자산' 계산에서 빠져야 한다."""
        portfolio = _make_portfolio(
            [
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 50},
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 50,
                },
            ]
        )
        overview = {
            # 비주식자산 총합 = 10M (총자산 10M - 주식 0)
            "total_assets_krw": 10_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 4_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        cash_item = next(i for i in result.items if i.ticker == "CASH")
        cash_equiv_item = next(i for i in result.items if i.ticker == "CASH_EQUIVALENT")
        assert cash_equiv_item.current_value_krw == pytest.approx(4_000_000)
        # CASH는 전체 비주식자산(10M)에서 CASH_EQUIVALENT가 이미 집계한 4M을 뺀 나머지만 가진다
        assert cash_item.current_value_krw == pytest.approx(6_000_000)
        assert cash_item.current_value_krw + cash_equiv_item.current_value_krw == pytest.approx(
            float(overview["total_assets_krw"])
        )

    def test_no_double_count_with_real_estate_and_cash(self):
        """CASH + REAL_ESTATE + CASH_EQUIVALENT 세 항목이 함께 있어도 각자 몫만 계산되고
        합계가 전체 비주식자산을 넘지 않는다."""
        portfolio = _make_portfolio(
            [
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 34},
                {"ticker": "HOUSE", "name": "아파트", "market": "KR_PROPERTY", "weight": 33},
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 33,
                },
            ]
        )
        overview = {
            "total_assets_krw": 20_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "REAL_ESTATE", "amount_krw": 8_000_000, "include_in_total": True},
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 5_000_000, "include_in_total": True},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        by_ticker = {i.ticker: i for i in result.items}
        assert by_ticker["HOUSE"].current_value_krw == pytest.approx(8_000_000)
        assert by_ticker["CASH_EQUIVALENT"].current_value_krw == pytest.approx(5_000_000)
        # CASH = 전체 20M - REAL_ESTATE 8M - CASH_EQUIVALENT 5M = 7M
        assert by_ticker["CASH"].current_value_krw == pytest.approx(7_000_000)

    def test_excluded_from_drift_and_tax_return_lookups(self):
        """배당/CAGR/수익률 조회 대상에서 제외되어 None/0으로 채워진다."""
        portfolio = _make_portfolio(
            [
                {
                    "ticker": "CASH_EQUIVALENT",
                    "name": "현금성 자산 (CMA·파킹통장 등)",
                    "market": "CASH",
                    "weight": 100,
                },
            ]
        )
        overview = {
            "total_assets_krw": 1_000_000,
            "total_stock_krw": 0,
            "all_positions": [],
            "accounts": [
                {"asset_type": "BANK_ACCOUNT", "amount_krw": 1_000_000, "include_in_total": True},
            ],
        }
        dividend_map = {("CASH_EQUIVALENT", "CASH"): {"dividend_yield": 5.0, "estimated_annual_krw": 50_000}}
        returns_map = {("CASH_EQUIVALENT", "CASH"): {"cumulative_return_pct": 10.0, "cagr_pct": 3.0, "actual_years": 5}}
        result = analyze_rebalancing(portfolio, overview, dividend_map=dividend_map, returns_map=returns_map)
        item = result.items[0]
        assert item.dividend_yield is None
        assert item.annual_dividend_current_krw == 0
        assert item.cagr_10y_pct is None
        assert item.return_10y_pct is None


# ── 배당 정보가 있는 포트폴리오 ─────────────────────────────


class TestDividendMapInAnalysis:
    def test_dividend_info_included_in_items(self):
        """dividend_map 전달 시 배당 정보가 items에 포함된다."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000,
                    "current_price": 200_000,
                },
            ],
        )
        div_map = {
            ("AAPL", "NASDAQ"): {"dividend_yield": 1.5, "estimated_annual_krw": 15_000},
        }
        result = analyze_rebalancing(portfolio, overview, dividend_map=div_map)
        item = result.items[0]
        assert item.dividend_yield == pytest.approx(1.5)

    def test_dividend_target_estimated_from_yield(self):
        """annual_div_current=0이지만 yield>0이면 target 배당금 추정."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[])
        div_map = {("AAPL", "NASDAQ"): {"dividend_yield": 2.0, "estimated_annual_krw": 0}}
        result = analyze_rebalancing(portfolio, overview, dividend_map=div_map)
        item = result.items[0]
        # annual_div_target = target_value * (yield/100) = 1_000_000 * 0.02 = 20_000
        assert item.annual_dividend_target_krw == pytest.approx(20_000, rel=0.01)


# ── weighted CAGR (_calc_portfolio_cagrs) ────────────────────


class TestWeightedCagr:
    def test_weighted_cagr_set_with_returns_map(self):
        """returns_map이 있으면 target/current weighted CAGR 계산."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 60},
                {"ticker": "TSLA", "name": "Tesla", "market": "NASDAQ", "weight": 40},
            ]
        )
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 600_000,
                    "current_price": 100_000,
                    "account_id": str(uuid.uuid4()),
                    "account_name": "계좌",
                    "qty": 6,
                },
                {
                    "ticker": "TSLA",
                    "market": "NASDAQ",
                    "name": "Tesla",
                    "value_krw": 400_000,
                    "current_price": 80_000,
                    "account_id": str(uuid.uuid4()),
                    "account_name": "계좌",
                    "qty": 5,
                },
            ],
        )
        returns_map = {
            ("AAPL", "NASDAQ"): {"cumulative_return_pct": 150.0, "cagr_pct": 8.5, "actual_years": 10},
            ("TSLA", "NASDAQ"): {"cumulative_return_pct": 300.0, "cagr_pct": 14.9, "actual_years": 10},
        }
        result = analyze_rebalancing(portfolio, overview, returns_map=returns_map)
        assert result.target_weighted_cagr_10y_pct is not None
        assert result.current_weighted_cagr_10y_pct is not None

    def test_short_history_is_left_out_of_weighted_cagr(self):
        """1년 미만 종목은 누적만 보여주고 가중 평균에서는 뺀다(plans/218)."""
        items = [
            {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 60},
            {"ticker": "NEW", "name": "New", "market": "NASDAQ", "weight": 40},
        ]
        positions = [
            {"ticker": t, "market": "NASDAQ", "name": t, "value_krw": v, "current_price": 100_000, "qty": v / 100_000}
            for t, v in (("AAPL", 600_000), ("NEW", 400_000))
        ]
        returns_map = {
            ("AAPL", "NASDAQ"): {"cumulative_return_pct": 150.0, "cagr_pct": 8.5, "actual_years": 10},
            ("NEW", "NASDAQ"): {"cumulative_return_pct": 10.0, "cagr_pct": None, "actual_years": 0.3},
        }
        result = analyze_rebalancing(
            _make_portfolio(items),
            _make_overview(total_stock_krw=1_000_000, all_positions=positions),
            returns_map=returns_map,
        )
        assert result.target_weighted_cagr_10y_pct == 8.5
        assert result.current_weighted_cagr_10y_pct == 8.5
        new = next(i for i in result.items if i.ticker == "NEW")
        assert (new.return_10y_pct, new.cagr_10y_pct) == (10.0, None)

    def test_no_returns_map_gives_none_cagr(self):
        """returns_map 없으면 cagr=None."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = _make_overview(total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview, returns_map=None)
        assert result.target_weighted_cagr_10y_pct is None


# ── _build_ticker_account_map ─────────────────────────────────


class TestTickerAccountMap:
    def test_ticker_account_map_populated(self):
        """all_positions + accounts → ticker_account_map 구성."""
        acc_id = str(uuid.uuid4())
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        overview = {
            "total_assets_krw": 1_000_000,
            "total_stock_krw": 1_000_000,
            "all_positions": [
                {
                    "ticker": "AAPL",
                    "market": "NASDAQ",
                    "name": "Apple",
                    "value_krw": 1_000_000,
                    "current_price": 200_000,
                    "account_id": acc_id,
                    "account_name": "계좌1",
                    "qty": 5,
                },
            ],
            "accounts": [
                {"id": acc_id, "asset_type": "STOCK_KIS", "is_mock_mode": False},
            ],
        }
        result = analyze_rebalancing(portfolio, overview)
        assert "AAPL" in result.ticker_account_map
        assert len(result.ticker_account_map["AAPL"]) == 1
        assert result.ticker_account_map["AAPL"][0].account_id == acc_id

    def test_empty_positions_gives_empty_map(self):
        """all_positions 없으면 ticker_account_map 비어 있음."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100},
            ]
        )
        result = analyze_rebalancing(portfolio, _make_overview())
        assert result.ticker_account_map == {}


# ── include_implicit_cash 테스트 ─────────────────────────────


class TestImplicitCash:
    """analyze_rebalancing include_implicit_cash=True 동작 검증."""

    def test_implicit_cash_added_when_weights_under_100(self):
        """포트폴리오 비중 합 <100%이면 암묵적 CASH 항목이 추가된다."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 70}],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=500_000)
        result = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)
        tickers = [i.ticker for i in result.items]
        assert "CASH" in tickers
        cash = next(i for i in result.items if i.ticker == "CASH")
        # 목표 현금 비중 = 100 - 70 = 30%
        assert cash.target_weight_pct == 30.0
        # 현재 현금 = 1M - 500K = 500K → 현재 비중 = 50%
        assert cash.current_weight_pct == 50.0
        # diff_krw = 목표 300K - 현재 500K = -200K (현금 초과)
        assert cash.diff_krw == -200_000

    def test_implicit_cash_not_added_when_cash_already_in_portfolio(self):
        """포트폴리오에 이미 CASH 항목이 있으면 중복 추가 안 함."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 70},
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 30},
            ],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=700_000)
        result = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)
        cash_items = [i for i in result.items if i.ticker == "CASH"]
        assert len(cash_items) == 1

    def test_implicit_cash_not_added_when_stock_only_base(self):
        """base_type=STOCK_ONLY이면 include_implicit_cash=True여도 CASH 추가 안 함."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 70}],
            base_type="STOCK_ONLY",
        )
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=700_000)
        result = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)
        tickers = [i.ticker for i in result.items]
        assert "CASH" not in tickers

    def test_implicit_cash_skipped_when_no_actual_cash(self):
        """실제 예수금이 0이면 CASH 항목이 추가되지 않는다."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 70}],
            base_type="TOTAL_ASSETS",
        )
        # total_assets == total_stock → 예수금 0
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)
        tickers = [i.ticker for i in result.items]
        assert "CASH" not in tickers

    def test_implicit_cash_false_by_default(self):
        """기본 호출(include_implicit_cash=False)에는 CASH가 추가되지 않는다."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 70}],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=500_000)
        result = analyze_rebalancing(portfolio, overview)
        tickers = [i.ticker for i in result.items]
        assert "CASH" not in tickers


class TestAvailableCashKrw:
    """available_cash_krw 필드 테스트."""

    def test_available_cash_is_assets_minus_stock(self):
        """예수금 = total_assets - total_stock."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = _make_overview(total_assets_krw=1_500_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.available_cash_krw == pytest.approx(500_000)

    def test_available_cash_zero_when_no_cash(self):
        """주식만 있을 때(예수금 없음) 0이어야 한다."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = _make_overview(total_assets_krw=1_000_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.available_cash_krw == pytest.approx(0)

    def test_available_cash_shows_true_negative_when_stock_exceeds_assets(self):
        """total_stock이 total_assets를 초과하면(미수/미결제 등 실제 마이너스 예수금) 0으로
        숨기지 않고 실제 마이너스 값을 그대로 노출한다 — 표시용 필드라 부족분을 사용자가
        인지할 수 있어야 한다(목표비중 계산용 base_krw의 0 하한과는 별개, compute_base_value_krw 참고)."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = _make_overview(total_assets_krw=900_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.available_cash_krw == pytest.approx(-100_000)

    def test_available_cash_present_in_total_assets_base_type(self):
        """TOTAL_ASSETS base_type에서도 예수금이 올바르게 반환된다."""
        portfolio = _make_portfolio(
            [{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 80}],
            base_type="TOTAL_ASSETS",
        )
        overview = _make_overview(total_assets_krw=2_000_000, total_stock_krw=1_500_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.available_cash_krw == pytest.approx(500_000)


class TestBaseValueKrwNegativeCash:
    """STOCK_ONLY base_krw가 마이너스 예수금(미수/미결제 등)을 부풀리지 않고 실제로 차감하는지 검증."""

    def test_negative_cash_reduces_base_krw_instead_of_being_dropped(self):
        """total_stock=1,000,000·total_assets=900,000(예수금 -100,000)이면 base_krw는 total_stock
        그대로(1,000,000)가 아니라 실제 구매력인 900,000이어야 한다 — 컴포넌트 단위로 미리 0
        클램프하면 부족분이 사라져 모든 종목의 target_value_krw가 부풀려진다."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = _make_overview(total_assets_krw=900_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.base_value_krw == pytest.approx(900_000)

    def test_extreme_negative_cash_still_floors_base_krw_at_zero(self):
        """예수금 부족분이 total_stock보다 커도 base_krw 전체가 마이너스로 내려가지는 않는다."""
        portfolio = _make_portfolio([{"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 100}])
        overview = _make_overview(total_assets_krw=-500_000, total_stock_krw=1_000_000)
        result = analyze_rebalancing(portfolio, overview)
        assert result.base_value_krw == pytest.approx(0)


# ── 이탈 판정 단일 기준 (plans/63 P1-3) ───────────────────────


class TestDriftSummaryMatchesAlertStandard:
    """진단 요약(drift-summary)이 알림·대기 계획과 같은 분석·판정을 써서 같은 종목을 이탈로 본다."""

    _OVERVIEW = {
        "total_assets_krw": 10_000_000,
        "total_stock_krw": 8_000_000,
        "total_deposit_krw": 2_000_000,
        "all_positions": [
            {"ticker": "AAPL", "market": "NASDAQ", "value_krw": 5_000_000, "current_price": 100_000, "qty": 50},
            {"ticker": "MSFT", "market": "NASDAQ", "value_krw": 2_500_000, "current_price": 100_000, "qty": 25},
            # 목표에 없는 보유 종목 — 알림은 target 0% 매도 대상으로 이탈에 포함한다
            {"ticker": "TSLA", "market": "NASDAQ", "value_krw": 500_000, "current_price": 100_000, "qty": 5},
        ],
        "accounts": [],
    }

    def _assert_same_as_alert(self, portfolio, threshold):
        from app.services.rebalancing.service import compute_portfolio_drift_summary, filter_drifting_items

        summary = compute_portfolio_drift_summary(portfolio, self._OVERVIEW, threshold)
        alert_drifting = filter_drifting_items(
            analyze_rebalancing(portfolio, self._OVERVIEW, include_implicit_cash=True).items, threshold
        )
        assert summary.drifted_items_count == len(alert_drifting)
        assert summary.needs_rebalancing is bool(alert_drifting)
        return summary, {i.ticker for i in alert_drifting}

    def test_total_assets_counts_implicit_cash_and_untracked_like_alert(self):
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 50},
                {"ticker": "MSFT", "name": "Microsoft", "market": "NASDAQ", "weight": 50},
            ],
            base_type="TOTAL_ASSETS",
        )
        summary, tickers = self._assert_same_as_alert(portfolio, 5.0)
        # MSFT 25%→50%(25%p)·목표 밖 예수금 20%→0%(20%p)는 초과, 미포함 TSLA는 정확히 5%p라 제외
        # (예전 진단 요약은 예수금을 빼고 계산해 MSFT만 이탈로 봤다)
        assert tickers == {"MSFT", "CASH"}
        assert summary.max_drift_pct == pytest.approx(25.0)

    def test_exactly_at_threshold_is_not_drifting(self):
        """임계치와 같은 이탈은 알림처럼 '초과'가 아니므로 리밸런싱 필요가 아니다(예전 진단 요약은 >=)."""
        portfolio = _make_portfolio(
            [
                {"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "weight": 45},
                {"ticker": "MSFT", "name": "Microsoft", "market": "NASDAQ", "weight": 30},
                {"ticker": "CASH", "name": "현금", "market": "KRW", "weight": 25},
            ],
        )
        # base 10M: AAPL 50% vs 45%(5.0), MSFT 25% vs 30%(5.0), TSLA 5% vs 0%(5.0), CASH 20% vs 25%(5.0)
        summary, tickers = self._assert_same_as_alert(portfolio, 5.0)
        assert tickers == set()
        assert summary.needs_rebalancing is False
        assert summary.max_drift_pct == pytest.approx(5.0)


def _pos(ticker: str, market: str, value: float, qty: float, price: float | None = 100_000) -> dict:
    return {"ticker": ticker, "market": market, "name": ticker, "value_krw": value, "current_price": price, "qty": qty}


class TestHoldingMarketAlignedToTarget:
    """보유의 시장 이름이 목표와 달라도 같은 종목이면 한 행(plans/256).

    키움 해외 종목은 거래소를 못 찾은 날 NASDAQ으로 저장된다 — 2026-12-21 SPYG(목표 NYSE)가 그랬다.
    """

    def test_flickered_market_matches_target(self):
        """사용자 사례: 목표 SPYG(NYSE)·보유 SPYG(NASDAQ) → 전량 매수 + 전량 매도로 갈라지지 않는다."""
        portfolio = _make_portfolio([{"ticker": "SPYG", "name": "SPYG", "market": "NYSE", "weight": 100}])
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[_pos("SPYG", "NASDAQ", 1_000_000, 10)])
        result = analyze_rebalancing(portfolio, overview)
        assert [(i.ticker, i.market) for i in result.items] == [("SPYG", "NYSE")]
        spyg = result.items[0]
        assert spyg.current_weight_pct == 100.0
        assert spyg.weight_diff_pct == 0.0
        assert spyg.current_qty == 10

    def test_merges_with_exact_key_holding(self):
        """두 계좌 중 하나만 흔들린 날 — 같은 목표 행으로 합친다."""
        portfolio = _make_portfolio([{"ticker": "SPYG", "name": "SPYG", "market": "NYSE", "weight": 100}])
        overview = _make_overview(
            total_stock_krw=1_000_000,
            all_positions=[_pos("SPYG", "NYSE", 600_000, 6), _pos("SPYG", "NASDAQ", 400_000, 4)],
        )
        result = analyze_rebalancing(portfolio, overview)
        assert len(result.items) == 1
        assert result.items[0].current_qty == 10
        assert result.items[0].current_value_krw == 1_000_000

    def test_domestic_and_overseas_not_mixed(self):
        """국내/해외가 다르면 같은 코드라도 맞추지 않는다."""
        portfolio = _make_portfolio([{"ticker": "ABC", "name": "ABC", "market": "KOSPI", "weight": 100}])
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[_pos("ABC", "NASDAQ", 1_000_000, 1)])
        result = analyze_rebalancing(portfolio, overview)
        assert {(i.ticker, i.market) for i in result.items} == {("ABC", "KOSPI"), ("ABC", "NASDAQ")}

    def test_kospi_kosdaq_aligned(self):
        """브로커 잔고는 국내를 전부 KOSPI로 채운다 — 목표가 KOSDAQ이어도 같은 종목."""
        portfolio = _make_portfolio([{"ticker": "247540", "name": "에코프로비엠", "market": "KOSDAQ", "weight": 100}])
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[_pos("247540", "KOSPI", 1_000_000, 5)])
        result = analyze_rebalancing(portfolio, overview)
        assert [(i.ticker, i.market, i.current_qty) for i in result.items] == [("247540", "KOSDAQ", 5)]

    def test_ambiguous_target_markets_left_alone(self):
        """목표에 같은 종목이 두 해외 시장으로 있으면 어느 쪽인지 모르니 그대로 둔다."""
        portfolio = _make_portfolio(
            [
                {"ticker": "X", "name": "X", "market": "NYSE", "weight": 50},
                {"ticker": "X", "name": "X", "market": "AMEX", "weight": 50},
            ]
        )
        overview = _make_overview(total_stock_krw=1_000_000, all_positions=[_pos("X", "NASDAQ", 1_000_000, 1)])
        result = analyze_rebalancing(portfolio, overview)
        assert ("X", "NASDAQ") in {(i.ticker, i.market) for i in result.items}

    def test_group_member_aligned(self):
        """지수 그룹 멤버도 목표 키로 본다."""
        from app.services.rebalancing.analysis_items import align_current_map_to_targets

        item = {
            "ticker": "QQQ",
            "name": "QQQ",
            "market": "NASDAQ",
            "weight": 100,
            "group_key": "NDX",
            "members": [{"ticker": "QQQM", "market": "NASDAQ", "name": "QQQM", "role": "MEMBER", "leverage": 1.0}],
        }
        current = {("QQQM", "NYSE"): {"value_krw": 1.0, "current_price": 1.0, "name": "QQQM", "qty": 1.0}}
        assert list(align_current_map_to_targets(current, [item])) == [("QQQM", "NASDAQ")]
