"""_kis_order_executor._execute_two_phase_orders Phase 2(매도) clamp 통합 테스트."""

from unittest.mock import AsyncMock, patch

import pytest

from app.schemas.rebalancing import ExecutionOrderItem, OrderResult
from app.services.rebalancing import _kis_order_executor


def _make_order(
    ticker: str = "005930",
    market: str = "KOSPI",
    side: str = "SELL",
    quantity: int = 10,
    limit_price: float | None = None,
) -> ExecutionOrderItem:
    return ExecutionOrderItem(
        ticker=ticker,
        name="삼성전자",
        market=market,
        side=side,
        quantity=quantity,
        order_type="LIMIT" if limit_price else "MARKET",
        limit_price=limit_price,
    )


class TestDomesticLimitTickRounding:
    """수동 입력 지정가를 호가 격자에 맞춰 주문하고, 결과에도 실제 주문가를 남긴다 (plans/61 C2)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("side", "expected"), [("BUY", 51_200.0), ("SELL", 51_300.0)])
    async def test_off_grid_domestic_limit_is_rounded(self, side, expected):
        order = ExecutionOrderItem(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            side=side,
            quantity=1,
            order_type="LIMIT",
            limit_price=51_230.0,
        )
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_domestic_order", place):
            result = await _kis_order_executor._execute_single_order(order, "k", "s", "t", "12345678-01", True)
        assert place.call_args.kwargs["limit_price"] == expected
        assert result.price == expected

    @pytest.mark.asyncio
    async def test_overseas_limit_is_untouched(self):
        order = ExecutionOrderItem(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            side="BUY",
            quantity=1,
            order_type="LIMIT",
            limit_price=190.37,
        )
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_overseas_order", place):
            await _kis_order_executor._execute_single_order(order, "k", "s", "t", "12345678-01", True)
        assert place.call_args.kwargs["limit_price"] == 190.37


class TestOverseasMarketToLimit:
    """KIS 실계좌 해외 시장가는 가격 "0"으로 나가므로 기준가±2% 지정가로 바꿔 보낸다 (plans/212 A1)."""

    @staticmethod
    def _market_order(side: str, reference_price: float | None) -> ExecutionOrderItem:
        return ExecutionOrderItem(
            ticker="AAPL",
            name="Apple",
            market="NASDAQ",
            side=side,
            quantity=2,
            order_type="MARKET",
            reference_price=reference_price,
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("side", "expected"), [("BUY", 204.0), ("SELL", 196.0)])
    async def test_real_account_market_becomes_buffered_limit(self, side, expected):
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_overseas_order", place):
            result = await _kis_order_executor._execute_single_order(
                self._market_order(side, 200.0), "k", "s", "t", "12345678-01", False
            )
        assert place.call_args.kwargs["order_type"] == "LIMIT"
        assert place.call_args.kwargs["limit_price"] == expected
        assert result.status == "SUCCESS"
        assert result.price == expected

    @pytest.mark.asyncio
    async def test_real_account_market_without_price_is_skipped(self):
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_overseas_order", place):
            result = await _kis_order_executor._execute_single_order(
                self._market_order("BUY", None), "k", "s", "t", "12345678-01", False
            )
        place.assert_not_called()
        assert result.status == "SKIPPED"
        assert "지정가" in (result.error_msg or "")

    @pytest.mark.asyncio
    async def test_mock_account_keeps_market(self):
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_overseas_order", place):
            await _kis_order_executor._execute_single_order(
                self._market_order("BUY", 200.0), "k", "s", "t", "12345678-01", True
            )
        assert place.call_args.kwargs["order_type"] == "MARKET"

    @pytest.mark.asyncio
    async def test_real_account_domestic_market_is_untouched(self):
        order = _make_order(side="BUY", quantity=1)
        place = AsyncMock(return_value={"order_no": "1"})
        with patch.object(_kis_order_executor, "place_domestic_order", place):
            await _kis_order_executor._execute_single_order(order, "k", "s", "t", "12345678-01", False)
        assert place.call_args.kwargs["order_type"] == "MARKET"


class TestExecuteSingleOrderPrice:
    """OrderResult.price는 limit_price를 우선하고, 없으면 reference_price로 채워져야 한다."""

    @pytest.mark.asyncio
    async def test_limit_order_result_uses_limit_price(self):
        order = ExecutionOrderItem(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            side="BUY",
            quantity=1,
            order_type="LIMIT",
            limit_price=71000.0,
            reference_price=70000.0,
        )
        with patch.object(_kis_order_executor, "place_domestic_order", AsyncMock(return_value={"order_no": "123"})):
            result = await _kis_order_executor._execute_single_order(
                order, "key", "secret", "token", "12345678-01", True
            )
        assert result.status == "SUCCESS"
        assert result.price == 71000.0

    @pytest.mark.asyncio
    async def test_market_order_result_falls_back_to_reference_price(self):
        order = ExecutionOrderItem(
            ticker="005930",
            name="삼성전자",
            market="KOSPI",
            side="BUY",
            quantity=1,
            order_type="MARKET",
            reference_price=70000.0,
        )
        with patch.object(_kis_order_executor, "place_domestic_order", AsyncMock(return_value={"order_no": "123"})):
            result = await _kis_order_executor._execute_single_order(
                order, "key", "secret", "token", "12345678-01", True
            )
        assert result.status == "SUCCESS"
        assert result.price == 70000.0


class TestExecuteTwoPhaseOrdersSellClamp:
    """TWO_PHASE Phase 2(매도)도 실행 계좌 실제 보유수량으로 clamp되어야 한다."""

    @pytest.mark.asyncio
    async def test_phase2_sell_clamped_to_actual_holdings(self, override_settings):
        sell_order = _make_order(ticker="005930", side="SELL", quantity=10)

        captured_quantity: int | None = None

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            nonlocal captured_quantity
            if order.side == "SELL":
                captured_quantity = order.quantity
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock(return_value=0.0)),
            patch.object(
                _kis_order_executor,
                "get_domestic_balance",
                AsyncMock(return_value={"positions": [{"ticker": "005930", "qty": 3}]}),
            ),
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single),
        ):
            results = await _kis_order_executor._execute_two_phase_orders(
                [sell_order], "key", "secret", "token", "12345678-01", True
            )

        assert captured_quantity == 3
        assert any(r.status == "SUCCESS" for r in results)

    @pytest.mark.asyncio
    async def test_overseas_fallback_also_clamps_sells(self, override_settings):
        """buys에 해외종목이 섞이면 FULL 방식으로 폴백하는데, 이 경로의 매도도 clamp되어야 한다."""
        sell_order = _make_order(ticker="005930", market="KOSPI", side="SELL", quantity=10)
        buy_order = _make_order(ticker="AAPL", market="NASDAQ", side="BUY", quantity=1)

        captured_quantity: int | None = None

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            nonlocal captured_quantity
            if order.side == "SELL":
                captured_quantity = order.quantity
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            patch.object(
                _kis_order_executor,
                "get_domestic_balance",
                AsyncMock(return_value={"positions": [{"ticker": "005930", "qty": 2}]}),
            ),
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single),
        ):
            results = await _kis_order_executor._execute_two_phase_orders(
                [sell_order, buy_order], "key", "secret", "token", "12345678-01", True
            )

        assert captured_quantity == 2
        assert len(results) == 2


class TestExecuteTwoPhaseUnaffordableBuys:
    @pytest.mark.asyncio
    async def test_phase3_unaffordable_buy_recorded_as_skipped(self, override_settings):
        """plans/62 A6 — 매도 후에도 예산이 모자란 매수는 버리지 않고 SKIPPED로 결과에 남긴다."""
        buy_order = _make_order(ticker="005930", side="BUY", quantity=10, limit_price=1000.0)

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            # Phase 1 예산 0 → 전량 이월, Phase 3 예산 3000 → 3주만 매수, 7주 부족
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock(side_effect=[0.0, 3000.0])),
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single),
        ):
            results = await _kis_order_executor._execute_two_phase_orders(
                [buy_order], "key", "secret", "token", "12345678-01", True
            )

        assert [(r.status, r.quantity) for r in results] == [("SUCCESS", 3), ("SKIPPED", 7)]


class TestExecuteBuysWithCashCheck:
    """FULL 전략 매수 실행 — 실행 직전 주문가능금액으로 clamp(_execute_buys_with_cash_check)."""

    @pytest.mark.asyncio
    async def test_clamps_buy_quantity_to_orderable_cash(self, override_settings):
        buy_order = _make_order(ticker="005930", side="BUY", quantity=10, limit_price=1000.0)

        captured_quantity: int | None = None

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            nonlocal captured_quantity
            captured_quantity = order.quantity
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock(return_value=4500.0)),
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single),
        ):
            results = await _kis_order_executor._execute_buys_with_cash_check(
                [buy_order], "key", "secret", "token", "12345678-01", True
            )

        assert captured_quantity == 4  # 4500 // 1000
        assert len(results) == 1

    @pytest.mark.asyncio
    async def test_zero_cash_skips_buy_without_calling_broker(self, override_settings):
        buy_order = _make_order(ticker="005930", side="BUY", quantity=10, limit_price=1000.0)

        with (
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock(return_value=0.0)),
            patch.object(_kis_order_executor, "_execute_single_order", AsyncMock()) as mock_execute,
        ):
            results = await _kis_order_executor._execute_buys_with_cash_check(
                [buy_order], "key", "secret", "token", "12345678-01", True
            )

        mock_execute.assert_not_called()
        assert len(results) == 1
        assert results[0].status == "SKIPPED"

    @pytest.mark.asyncio
    async def test_overseas_buy_skips_clamp_entirely(self, override_settings):
        """해외 종목이 섞이면 get_orderable_cash()가 국내 전용이라 clamp 없이 원래 수량으로 실행한다."""
        buy_order = _make_order(ticker="AAPL", market="NASDAQ", side="BUY", quantity=5)

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock()) as mock_cash,
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single),
        ):
            results = await _kis_order_executor._execute_buys_with_cash_check(
                [buy_order], "key", "secret", "token", "12345678-01", True
            )

        mock_cash.assert_not_called()
        assert results[0].quantity == 5

    @pytest.mark.asyncio
    async def test_cash_lookup_failure_skips_buys(self, override_settings):
        """매도 폴백과 달리 매수는 예산을 모르면 건너뛴다 — 초과 매수는 거부가 아니라 실제 체결될 수 있다."""
        buy_order = _make_order(ticker="005930", side="BUY", quantity=10, limit_price=1000.0)

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="SUCCESS",
            )

        with (
            patch.object(_kis_order_executor, "get_orderable_cash", AsyncMock(side_effect=Exception("timeout"))),
            patch.object(_kis_order_executor, "_execute_single_order", side_effect=mock_execute_single) as mock_place,
        ):
            results = await _kis_order_executor._execute_buys_with_cash_check(
                [buy_order], "key", "secret", "token", "12345678-01", True
            )

        # plans/119 B4: 예산을 모르면 실자금 매수를 발주하지 않는다(TWO_PHASE와 같은 예산 0 취급)
        mock_place.assert_not_called()
        assert results[0].status == "SKIPPED"

    @pytest.mark.asyncio
    async def test_empty_buys_returns_empty(self, override_settings):
        results = await _kis_order_executor._execute_buys_with_cash_check(
            [], "key", "secret", "token", "12345678-01", True
        )
        assert results == []


class TestExecuteBuysWithinBudget:
    """TWO_PHASE Phase1/3 공용 — 체결 성공분만 예산에서 빼고, 못 산 수량은 다음 단계로 넘긴다 (plans/79 C1)."""

    @staticmethod
    def _executor(fail_tickers: frozenset[str] = frozenset()):
        calls: list[tuple[str, int]] = []

        async def mock_execute_single(order, app_key, app_secret, access_token, account_no, is_mock):
            calls.append((order.ticker, order.quantity))
            return OrderResult(
                ticker=order.ticker,
                name=order.name,
                market=order.market,
                side=order.side,
                quantity=order.quantity,
                status="FAILED" if order.ticker in fail_tickers else "SUCCESS",
            )

        return calls, mock_execute_single

    async def _run(self, orders, budget, fail_tickers=frozenset()):
        calls, fake = self._executor(fail_tickers)
        with patch.object(_kis_order_executor, "_execute_single_order", side_effect=fake):
            results, remaining, used = await _kis_order_executor._execute_buys_within_budget(
                orders, budget, "key", "secret", "token", "12345678-01", True
            )
        return calls, results, remaining, used

    @pytest.mark.asyncio
    async def test_partial_fit_returns_leftover_and_charges_budget(self):
        order = _make_order(ticker="A", side="BUY", quantity=10, limit_price=1000.0)
        calls, _, remaining, used = await self._run([order], 4500.0)
        assert calls == [("A", 4)]
        assert [(o.ticker, o.quantity, o.limit_price) for o in remaining] == [("A", 6, 1000.0)]
        assert used == 4000.0

    @pytest.mark.asyncio
    async def test_failed_order_does_not_consume_budget(self):
        first = _make_order(ticker="A", side="BUY", quantity=3, limit_price=1000.0)
        second = _make_order(ticker="B", side="BUY", quantity=3, limit_price=1000.0)
        calls, _, remaining, used = await self._run([first, second], 3000.0, frozenset({"A"}))
        # A가 실패했으니 예산 3000이 그대로 남아 B를 3주 산다
        assert calls == [("A", 3), ("B", 3)]
        assert remaining == []
        assert used == 3000.0

    @pytest.mark.asyncio
    async def test_unaffordable_order_carried_over_whole(self):
        order = _make_order(ticker="A", side="BUY", quantity=2, limit_price=5000.0)
        calls, results, remaining, used = await self._run([order], 1000.0)
        assert calls == []
        assert results == []
        assert [(o.ticker, o.quantity) for o in remaining] == [("A", 2)]
        assert used == 0.0

    @pytest.mark.asyncio
    async def test_market_order_passes_through_without_budget(self):
        order = _make_order(ticker="A", side="BUY", quantity=5)
        calls, _, remaining, used = await self._run([order], 0.0)
        assert calls == [("A", 5)]
        assert remaining == []
        assert used == 0.0
