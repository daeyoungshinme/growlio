"""rebalancing_strategy_service.py 순수 함수 단위 테스트."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import NotFoundError
from app.services.rebalancing.service import analyze_rebalancing
from app.services.rebalancing.strategy_service import (
    _build_summary,
    _build_trade_recommendations,
    _drift_threshold,
    _factor_reason,
    _overall_direction,
    _per_ticker_factor_reason,
    _sharpe,
    _symbol_weights,
    get_rebalancing_strategy,
)


class TestSharpe:
    def test_positive_result(self):
        result = _sharpe(ret=10.0, risk=5.0)
        assert result == pytest.approx((10.0 - 3.0) / 5.0)

    def test_zero_risk_returns_none(self):
        assert _sharpe(ret=5.0, risk=0.0) is None

    def test_negative_risk_returns_none(self):
        assert _sharpe(ret=5.0, risk=-1.0) is None

    def test_negative_return(self):
        result = _sharpe(ret=1.0, risk=4.0)
        assert result is not None
        assert result < 0


class TestFactorReason:
    def test_positive_delta_positive_label(self):
        changes = {"value": {"delta": 10}, "growth": {"delta": 2}}
        result = _factor_reason(changes)
        assert "가치 팩터 강화" in result

    def test_negative_delta_negative_label(self):
        changes = {"momentum": {"delta": -8}}
        result = _factor_reason(changes)
        assert "모멘텀 팩터 완화" in result

    def test_small_delta_returns_generic(self):
        changes = {"value": {"delta": 3}, "growth": {"delta": -2}}
        result = _factor_reason(changes)
        assert result == "팩터 구성 변화"

    def test_empty_changes(self):
        assert _factor_reason({}) == "팩터 구성 변화"

    def test_multiple_factors(self):
        changes = {
            "value": {"delta": 12},
            "growth": {"delta": -7},
            "size": {"delta": 1},
        }
        result = _factor_reason(changes)
        assert "가치 팩터 강화" in result
        assert "성장 팩터 완화" in result

    def test_unknown_factor_key_uses_raw_key(self):
        changes = {"unknown_factor": {"delta": 15}}
        result = _factor_reason(changes)
        assert "unknown_factor 팩터 강화" in result


def _analysis(current: dict[str, dict], items: list, *, cash_krw: float = 0.0, base_type: str = "TOTAL_ASSETS"):
    """보유 현황·목표 항목을 실제 리밸런싱 분석에 태운다 — 효율 분석이 진단과 같은 비중을 쓰는지 함께 본다."""
    stock = sum(p["value_krw"] for p in current.values())
    overview = {
        "total_assets_krw": stock + cash_krw,
        "total_stock_krw": stock,
        "all_positions": [{**p, "qty": 1.0, "current_price": p["value_krw"]} for p in current.values()],
        "accounts": [],
    }
    portfolio = SimpleNamespace(id=uuid.uuid4(), name="P", base_type=base_type, items=items)
    return analyze_rebalancing(portfolio, overview, include_implicit_cash=True)


def _recommend(current, items, factor_changes, current_holdings, target_holdings):
    return _build_trade_recommendations(
        _analysis(current, items).items, factor_changes, current_holdings, target_holdings
    )


class TestBuildTradeRecommendations:
    def _make_item(self, ticker: str, market: str, name: str, weight: float):
        return SimpleNamespace(ticker=ticker, market=market, name=name, weight=weight)

    def test_new_ticker_gets_new_action(self):
        items = [self._make_item("035420", "KOSPI", "NAVER", 30.0)]
        recs = _recommend({}, items, {}, [], [])
        assert len(recs) == 1
        assert recs[0]["action"] == "신규 편입"
        assert recs[0]["ticker"] == "035420"

    def test_below_threshold_skipped(self):
        current = {"005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 1000000.0}}
        items = [self._make_item("005930", "KOSPI", "삼성전자", 11.5)]  # 10% current, 11.5% target → delta 1.5 < 2
        recs = _recommend(current, items, {}, [], [])
        assert all(r["ticker"] != "005930" or r["action"] != "비중 확대" for r in recs)

    def test_increase_weight(self):
        # 005930 holds 30% of current portfolio, target is 70% → delta +40 → increase
        current = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 3000000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 7000000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 70.0),
            self._make_item("035420", "KOSPI", "NAVER", 30.0),
        ]
        recs = _recommend(current, items, {}, [], [])
        assert any(r["action"] == "비중 확대" for r in recs)

    def test_decrease_weight(self):
        current = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 7000000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 3000000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 40.0),
            self._make_item("035420", "KOSPI", "NAVER", 30.0),
        ]
        recs = _recommend(current, items, {}, [], [])
        assert any(r["action"] == "비중 축소" for r in recs)

    def test_sell_action_for_missing_from_target(self):
        current = {"999999-KOSPI": {"ticker": "999999", "market": "KOSPI", "name": "구종목", "value_krw": 5000000.0}}
        items = []
        recs = _recommend(current, items, {}, [], [])
        assert any(r["action"] == "전량 매도" and r["ticker"] == "999999" for r in recs)

    def test_empty_inputs(self):
        assert _recommend({}, [], {}, [], []) == []

    def test_results_limited_to_10(self):
        items = [self._make_item(f"00{i:04d}", "KOSPI", f"종목{i}", 5.0) for i in range(15)]
        recs = _recommend({}, items, {}, [], [])
        assert len(recs) <= 10

    @staticmethod
    def _sp500_group(weight: float):
        """S&P500 그룹 — 대표 VOO, 멤버 SPY, 레버리지 멤버 SSO(2배)."""
        return SimpleNamespace(
            ticker="VOO",
            market="NYSE",
            name="S&P500",
            weight=weight,
            group_key="SP500",
            members=[
                SimpleNamespace(ticker="SPY", market="NYSE", name="SPY", role="MEMBER", leverage=1.0),
                SimpleNamespace(ticker="SSO", market="NYSE", name="SSO", role="MEMBER", leverage=2.0),
            ],
        )

    def test_index_group_member_holdings_count_toward_group(self):
        """plans/77 B2 — 멤버 SPY 보유분은 그룹(VOO) 비중으로 합산한다. 예전엔 SPY "전량 매도"·VOO "비중 확대"."""
        current = {
            "VOO-NYSE": {"ticker": "VOO", "market": "NYSE", "name": "VOO", "value_krw": 2_000_000.0},
            "SPY-NYSE": {"ticker": "SPY", "market": "NYSE", "name": "SPY", "value_krw": 3_000_000.0},
            "AAPL-NASDAQ": {"ticker": "AAPL", "market": "NASDAQ", "name": "애플", "value_krw": 5_000_000.0},
        }
        items = [self._sp500_group(50.0), self._make_item("AAPL", "NASDAQ", "애플", 50.0)]
        assert _recommend(current, items, {}, [], []) == []

    def test_leveraged_member_counts_exposure(self):
        """레버리지 멤버(SSO 2배)는 리밸런싱 분석과 같이 평가액×배수로 그룹 노출에 더한다."""
        current = {
            "SSO-NYSE": {"ticker": "SSO", "market": "NYSE", "name": "SSO", "value_krw": 2_500_000.0},
            "AAPL-NASDAQ": {"ticker": "AAPL", "market": "NASDAQ", "name": "애플", "value_krw": 7_500_000.0},
        }
        items = [self._sp500_group(50.0), self._make_item("AAPL", "NASDAQ", "애플", 50.0)]
        recs = _recommend(current, items, {}, [], [])
        # SSO 25% × 2 = 그룹 노출 50% → 그룹은 목표대로, AAPL만 75% → 50% 축소
        assert [(r["ticker"], r["action"]) for r in recs] == [("AAPL", "비중 축소")]


class TestDriftThreshold:
    def test_small_target_weight_uses_floor(self):
        assert _drift_threshold(5.0) == 2.0  # max(2.0, 5.0*0.1=0.5) → 바닥값(2.0)

    def test_large_target_weight_uses_ratio(self):
        assert _drift_threshold(30.0) == 3.0  # max(2.0, 30.0*0.1=3.0) → 비율값(3.0)

    def test_zero_target_weight_uses_floor(self):
        assert _drift_threshold(0.0) == 2.0


class TestPerTickerFactorReason:
    def _holding(self, ticker: str, **scores) -> dict:
        base = {"value_score": 50.0, "growth_score": 50.0, "size_score": 50.0, "momentum_score": 50.0}
        base.update(scores)
        return {"ticker": ticker, **base}

    def test_missing_current_holding_uses_fallback(self):
        target = {"005930": self._holding("005930")}
        result = _per_ticker_factor_reason("005930", {}, target, "폴백")
        assert result == "폴백"

    def test_missing_target_holding_uses_fallback(self):
        current = {"005930": self._holding("005930")}
        result = _per_ticker_factor_reason("005930", current, {}, "폴백")
        assert result == "폴백"

    def test_no_significant_delta_uses_fallback(self):
        current = {"005930": self._holding("005930", value_score=50.0)}
        target = {"005930": self._holding("005930", value_score=52.0)}  # delta=2 <= 5, 무의미
        result = _per_ticker_factor_reason("005930", current, target, "폴백")
        assert result == "폴백"

    def test_largest_delta_used_over_smaller_one(self):
        current = {"005930": self._holding("005930", value_score=50.0, momentum_score=50.0)}
        target = {"005930": self._holding("005930", value_score=60.0, momentum_score=90.0)}
        result = _per_ticker_factor_reason("005930", current, target, "폴백")
        assert "모멘텀 팩터 강화" in result
        assert "가치 팩터 강화" in result
        # 모멘텀(delta=40)이 가치(delta=10)보다 먼저 나와야 한다(내림차순 정렬)
        assert result.index("모멘텀") < result.index("가치")

    def test_negative_delta_is_weakening(self):
        current = {"005930": self._holding("005930", growth_score=70.0)}
        target = {"005930": self._holding("005930", growth_score=40.0)}
        result = _per_ticker_factor_reason("005930", current, target, "폴백")
        assert "성장 팩터 완화" in result

    def test_at_most_two_factors_shown(self):
        current = {"005930": self._holding("005930")}
        target = {
            "005930": {
                "ticker": "005930",
                "value_score": 90.0,
                "growth_score": 90.0,
                "size_score": 90.0,
                "momentum_score": 90.0,
            }
        }
        result = _per_ticker_factor_reason("005930", current, target, "폴백")
        assert result.count("팩터") == 2


class TestBuildTradeRecommendationsPerTickerReason:
    def _make_item(self, ticker: str, market: str, name: str, weight: float):
        return SimpleNamespace(ticker=ticker, market=market, name=name, weight=weight)

    def _holding(self, ticker: str, **scores) -> dict:
        base = {"value_score": 50.0, "growth_score": 50.0, "size_score": 50.0, "momentum_score": 50.0}
        base.update(scores)
        return {"ticker": ticker, **base}

    def test_increase_uses_per_ticker_reason_when_holdings_available(self):
        current_pos = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 3000000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 7000000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 70.0),
            self._make_item("035420", "KOSPI", "NAVER", 30.0),
        ]
        current_holdings = [self._holding("005930", momentum_score=30.0)]
        target_holdings = [self._holding("005930", momentum_score=80.0)]

        recs = _recommend(current_pos, items, {}, current_holdings, target_holdings)

        increase_rec = next(r for r in recs if r["action"] == "비중 확대")
        assert "모멘텀 팩터 강화" in increase_rec["reason"]

    def test_increase_falls_back_to_portfolio_summary_without_holdings(self):
        current_pos = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 3000000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 7000000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 70.0),
            self._make_item("035420", "KOSPI", "NAVER", 30.0),
        ]
        factor_changes = {"value": {"delta": 10}}

        recs = _recommend(current_pos, items, factor_changes, [], [])

        increase_rec = next(r for r in recs if r["action"] == "비중 확대")
        assert "가치 팩터 강화" in increase_rec["reason"]

    def test_decrease_falls_back_to_fixed_text_without_holdings(self):
        current_pos = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 7000000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 3000000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 40.0),
            self._make_item("035420", "KOSPI", "NAVER", 30.0),
        ]

        recs = _recommend(current_pos, items, {}, [], [])

        decrease_rec = next(r for r in recs if r["action"] == "비중 축소")
        assert decrease_rec["reason"] == "리스크 감소 또는 비중 조정"

    def test_relative_threshold_skips_small_delta_on_large_target_weight(self):
        """목표비중 30%에 델타 2.5%p는 기존 고정 임계값(2.0)으로는 포함됐겠지만, 상대 임계값
        max(2.0, 30*0.1=3.0)=3.0보다 작아 이제는 스킵돼야 한다."""
        current_pos = {
            "005930-KOSPI": {"ticker": "005930", "market": "KOSPI", "name": "삼성전자", "value_krw": 2750000.0},
            "035420-KOSPI": {"ticker": "035420", "market": "KOSPI", "name": "NAVER", "value_krw": 7250000.0},
        }
        items = [
            self._make_item("005930", "KOSPI", "삼성전자", 30.0),  # 27.5% → 30.0%, delta=2.5
            self._make_item("035420", "KOSPI", "NAVER", 70.0),
        ]

        recs = _recommend(current_pos, items, {}, [], [])

        assert all(r["ticker"] != "005930" for r in recs)


class TestOverallDirection:
    def test_risk_decrease_sharpe_improve(self):
        result = _overall_direction(risk_change=-3.0, return_change=1.0, sharpe_improvement=True)
        assert result == "리스크 감소형"

    def test_return_increase_no_sharpe(self):
        result = _overall_direction(risk_change=0.5, return_change=3.0, sharpe_improvement=False)
        assert result == "수익 추구형"

    def test_sharpe_improvement(self):
        result = _overall_direction(risk_change=-1.0, return_change=1.0, sharpe_improvement=True)
        assert result == "효율성 개선형"

    def test_balanced_adjustment(self):
        result = _overall_direction(risk_change=0.0, return_change=0.0, sharpe_improvement=False)
        assert result == "균형 조정형"


class TestBuildSummary:
    def test_basic_summary_structure(self):
        changes = {"value": {"delta": 8}}
        result = _build_summary(
            portfolio_name="성장형",
            factor_changes=changes,
            risk_change=1.2,
            return_change=0.5,
            sharpe_improvement=False,
            overall_direction="수익 추구형",
        )
        assert isinstance(result, str)
        assert result.endswith(".")
        assert "'성장형'으로 전환 시" in result
        assert "전환 방향: 수익 추구형" in result

    def test_risk_change_shown_above_threshold(self):
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes={},
            risk_change=-2.5,
            return_change=0.0,
            sharpe_improvement=False,
            overall_direction="리스크 감소형",
        )
        assert "변동성이 2.5%p 감소하고" in result

    def test_risk_change_below_threshold_omitted(self):
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes={},
            risk_change=0.3,
            return_change=0.0,
            sharpe_improvement=False,
            overall_direction="균형 조정형",
        )
        assert "변동성" not in result

    def test_sharpe_improvement_mentioned(self):
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes={},
            risk_change=0.0,
            return_change=0.0,
            sharpe_improvement=True,
            overall_direction="효율성 개선형",
        )
        assert "위험 대비 수익률(Sharpe)이 개선됩니다" in result

    def test_sharpe_not_mentioned_when_no_improvement(self):
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes={},
            risk_change=0.0,
            return_change=0.0,
            sharpe_improvement=False,
            overall_direction="균형 조정형",
        )
        assert "Sharpe" not in result

    def test_improving_factors_mentioned(self):
        changes = {"growth": {"delta": 12}}
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes=changes,
            risk_change=0.0,
            return_change=0.0,
            sharpe_improvement=False,
            overall_direction="균형 조정형",
        )
        assert "성장 팩터 노출도가 강화됩니다" in result

    def test_small_factor_delta_not_mentioned(self):
        changes = {"growth": {"delta": 4}}
        result = _build_summary(
            portfolio_name="테스트",
            factor_changes=changes,
            risk_change=0.0,
            return_change=0.0,
            sharpe_improvement=False,
            overall_direction="균형 조정형",
        )
        assert "팩터 노출도가 강화됩니다" not in result


class TestGetRebalancingStrategyOwnership:
    """plans/62 A1 — 남의 portfolio_id로 전략(포트폴리오 이름·종목·비중)이 조회되지 않아야 한다."""

    async def test_portfolio_query_filters_by_owner(self, mock_db, make_user_id):
        mock_db.scalar.return_value = None
        portfolio_id = str(uuid.uuid4())

        with pytest.raises(NotFoundError, match="포트폴리오를 찾을 수 없습니다"):
            await get_rebalancing_strategy(make_user_id, portfolio_id, mock_db)

        stmt = mock_db.scalar.call_args.args[0]
        compiled = stmt.compile()
        assert "portfolios.user_id" in str(compiled)
        assert make_user_id in compiled.params.values()


def _pos(ticker: str, market: str, value: float) -> dict[str, dict]:
    return {f"{ticker}-{market}": {"ticker": ticker, "market": market, "name": ticker, "value_krw": value}}


def _item(ticker: str, market: str, weight: float):
    return SimpleNamespace(ticker=ticker, market=market, name=ticker, weight=weight)


class TestCashAwareWeights:
    """plans/215 B4·B5 — 현재 비중도 목표처럼 현금을 포함하고, 현금은 시세 조회 대상이 아니다."""

    def test_holding_exactly_at_target_needs_no_change(self):
        analysis = _analysis(
            _pos("SPY", "NYSE", 4_000_000.0),
            [_item("SPY", "NYSE", 40.0), _item("CASH", "KRW", 60.0)],
            cash_krw=6_000_000.0,
        )
        assert _build_trade_recommendations(analysis.items, {}, [], []) == []
        assert _symbol_weights(analysis) == ({"SPY": 0.4}, {"SPY": 0.4})

    def test_cash_gap_is_not_a_new_holding(self):
        analysis = _analysis(
            _pos("SPY", "NYSE", 10_000_000.0), [_item("SPY", "NYSE", 40.0), _item("CASH", "KRW", 60.0)]
        )
        recs = _build_trade_recommendations(analysis.items, {}, [], [])
        assert {(r["ticker"], r["action"]) for r in recs} == {("SPY", "비중 축소"), ("CASH", "비중 확대")}

    def test_idle_cash_shows_as_decrease(self):
        """목표에 현금이 없으면 놀고 있는 예수금이 줄일 몫이다."""
        analysis = _analysis(_pos("SPY", "NYSE", 8_000_000.0), [_item("SPY", "NYSE", 100.0)], cash_krw=2_000_000.0)
        recs = _build_trade_recommendations(analysis.items, {}, [], [])
        assert {(r["ticker"], r["action"]) for r in recs} == {("SPY", "비중 확대"), ("CASH", "비중 축소")}
        assert _symbol_weights(analysis) == ({"SPY": 0.8}, {"SPY": 1.0})

    def test_leveraged_group_member_keeps_its_own_symbol(self):
        """위험 계산의 현재 쪽은 실제 보유 종목 — 노출 배수를 또 곱하지 않는다(시세에 이미 들어 있다)."""
        items = [TestBuildTradeRecommendations._sp500_group(100.0)]
        analysis = _analysis(_pos("SSO", "NYSE", 5_000_000.0), items, cash_krw=5_000_000.0)
        assert _symbol_weights(analysis) == ({"SSO": 0.5}, {"VOO": 1.0})

    def test_real_estate_is_left_out_of_both_sides(self):
        overview = {
            "total_assets_krw": 10_000_000.0,
            "total_stock_krw": 5_000_000.0,
            "all_positions": [{"ticker": "SPY", "market": "NYSE", "name": "SPY", "value_krw": 5_000_000.0, "qty": 1.0}],
            "accounts": [{"asset_type": "REAL_ESTATE", "amount_krw": 5_000_000.0}],
        }
        portfolio = SimpleNamespace(
            id=uuid.uuid4(),
            name="P",
            base_type="TOTAL_ASSETS",
            items=[_item("SPY", "NYSE", 50.0), _item("REAL_ESTATE", "KR_PROPERTY", 50.0)],
        )
        analysis = analyze_rebalancing(portfolio, overview, include_implicit_cash=True)
        assert _symbol_weights(analysis) == ({"SPY": 1.0}, {"SPY": 1.0})


_STRATEGY = "app.services.rebalancing.strategy_service"


class TestGetRebalancingStrategy:
    async def _run(self, mock_db, mock_cache, positions):
        portfolio = SimpleNamespace(
            id=uuid.uuid4(),
            name="P",
            base_type="TOTAL_ASSETS",
            account_ids=None,
            items=[_item("SPY", "NYSE", 40.0), _item("CASH", "KRW", 60.0)],
        )
        mock_db.scalar = AsyncMock(return_value=portfolio)
        overview = {
            "total_assets_krw": 10_000_000.0,
            "total_stock_krw": 4_000_000.0,
            "all_positions": [{"ticker": "SPY", "market": "NYSE", "name": "SPY", "value_krw": 4_000_000.0, "qty": 1.0}],
            "accounts": [],
        }
        factors = AsyncMock(return_value={"portfolio_factors": {}, "holdings": []})
        with (
            patch(f"{_STRATEGY}.build_portfolio_overview", new=AsyncMock(return_value=overview)),
            patch(f"{_STRATEGY}.get_factor_analysis", new=factors),
            patch(f"{_STRATEGY}.get_factor_analysis_for_portfolio", new=factors),
            patch(f"{_STRATEGY}.get_risk_return_positions", new=AsyncMock(return_value=positions)) as risk,
            patch(f"{_STRATEGY}.set_cached_json", new=AsyncMock()) as cached,
        ):
            result = await get_rebalancing_strategy(uuid.uuid4(), str(portfolio.id), mock_db, mock_cache)
        return result, risk, cached

    async def test_on_target_portfolio_reports_no_change(self, mock_db, mock_cache):
        from app.utils.cache_keys import TTL_REBALANCING_STRATEGY

        same = {"risk": 6.0, "return": 5.0}
        result, risk, cached = await self._run(mock_db, mock_cache, (same, dict(same)))
        assert result["trade_recommendations"] == []
        assert result["frontier_changes"]["risk_change"] == 0.0
        assert risk.await_args.args[:2] == ({"SPY": 0.4}, {"SPY": 0.4})  # "CASH" 심볼을 조회하지 않는다
        assert cached.await_args.args[3] == TTL_REBALANCING_STRATEGY

    async def test_missing_prices_cached_briefly(self, mock_db, mock_cache):
        from app.utils.cache_keys import TTL_EFFICIENCY_DEGRADED

        result, _, cached = await self._run(mock_db, mock_cache, (None, None))
        assert result["frontier_changes"]["risk_change"] is None
        assert cached.await_args.args[3] == TTL_EFFICIENCY_DEGRADED
