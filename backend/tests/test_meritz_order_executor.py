"""메리츠 주문 실행기·계좌 실행·취소 라우팅 (plans/166 배치 B)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import BadRequestError
from app.meritz.client import MeritzApiError, MeritzTokenExpiredError
from app.schemas.rebalancing import ExecutionOrderItem
from app.services.rebalancing import _meritz_order_executor as executor
from app.services.rebalancing import execution_service


def _order(ticker="SCHD", market="NYSE", side="BUY", quantity=1, price: float | None = 27.0) -> ExecutionOrderItem:
    return ExecutionOrderItem(
        ticker=ticker,
        name=ticker,
        market=market,
        side=side,
        quantity=quantity,
        order_type="LIMIT" if price else "MARKET",
        limit_price=price,
    )


def _overseas_balance(*positions: tuple[str, str, float]) -> AsyncMock:
    rows = [{"ticker": t, "market": "US", "exchange_vendor": v, "qty": q} for t, v, q in positions]
    return AsyncMock(return_value={"positions": rows})


@pytest.fixture
def broker():
    """증권사 호출 전부를 가짜로 — 기본은 달러 1,000, SCHD 3주 보유(AMEX)."""
    placed = AsyncMock(return_value={"order_no": "1"})
    with (
        patch.object(executor, "place_overseas_order", placed) as overseas,
        patch.object(executor, "place_domestic_order", AsyncMock(return_value={"order_no": "2"})) as domestic,
        patch.object(executor, "meritz_get_overseas_balance", _overseas_balance(("SCHD", "0066", 3.0))) as balance,
        patch.object(
            executor,
            "meritz_get_domestic_balance",
            AsyncMock(return_value={"positions": [], "orderable_krw": 100_000, "deposit_krw": 0}),
        ),
        patch.object(executor, "meritz_get_overseas_orderable_usd", AsyncMock(return_value=1000.0)) as usd,
        patch.object(
            executor,
            "resolve_kis_overseas_market",
            AsyncMock(side_effect=lambda t, m, c: "AMEX" if t in ("VOO", "SCHD") else m),
        ),
        patch.object(execution_service, "get_checked_meritz_token", AsyncMock(return_value="tok")),
        patch.object(execution_service, "_prior_overseas_sell_proceeds_usd", AsyncMock(return_value=0.0)) as prior,
    ):
        yield {"overseas": overseas, "domestic": domestic, "balance": balance, "usd": usd, "prior": prior}


@pytest.fixture
def run(make_account, mock_db, mock_cache):
    async def _run(*orders: ExecutionOrderItem):
        account = make_account(asset_type="STOCK_MERITZ", data_source="MERITZ_API", is_mock_mode=False)
        return await execution_service._execute_meritz_account_orders(
            account, list(orders), account.user_id, account.id, mock_db, mock_cache
        )

    return _run


class TestExchangeVendor:
    @pytest.mark.asyncio
    async def test_arca_etf_uses_amex_vendor(self, broker, run):
        """앱에 NYSE로 저장된 Arca ETF — 보유 중이면 잔고 코드, 신규면 KIS 마스터 보정으로 0066."""
        await run(_order("SCHD"), _order("VOO"), _order("KO"), _order("QQQ", "NASDAQ"))

        sent = {c.kwargs["ticker"]: c.kwargs["exchange_vendor"] for c in broker["overseas"].await_args_list}
        assert sent == {"SCHD": "0066", "VOO": "0066", "KO": "0321", "QQQ": "0537"}

    @pytest.mark.asyncio
    async def test_balance_failure_falls_back_to_master(self, mock_cache, broker):
        with (
            patch.object(executor, "meritz_get_overseas_balance", AsyncMock(side_effect=RuntimeError("x"))),
            patch.object(executor, "report_handled_failure"),
        ):
            vendors = await executor.load_exchange_vendors([_order("SCHD")], "tok", mock_cache)
        assert vendors == {("SCHD", "NYSE"): "0066"}

    @pytest.mark.asyncio
    async def test_domestic_only_skips_lookup(self, broker, mock_cache):
        assert await executor.load_exchange_vendors([_order("005930", "KOSPI")], "tok", mock_cache) == {}
        broker["balance"].assert_not_awaited()


class TestExecute:
    @pytest.mark.asyncio
    async def test_sell_clamped_to_held_quantity_despite_us_sentinel(self, broker, run):
        (result,) = await run(_order(side="SELL", quantity=5))

        assert (result.status, result.quantity) == ("SUCCESS", 3)

    @pytest.mark.asyncio
    async def test_buy_skipped_when_usd_short_without_kiwoom_hint(self, broker, run):
        broker["usd"].return_value = 10.0

        (result,) = await run(_order())

        assert result.status == "SKIPPED"
        assert "달러 예수금이 부족" in result.error_msg
        assert "키움" not in result.error_msg
        broker["overseas"].assert_not_awaited()

    @pytest.mark.asyncio
    async def test_sell_proceeds_fund_following_buy(self, broker, run):
        broker["usd"].return_value = 0.0

        results = await run(_order(side="SELL", quantity=3), _order("KO", price=70.0))

        assert [(r.side, r.status) for r in results] == [("SELL", "SUCCESS"), ("BUY", "SUCCESS")]

    @pytest.mark.asyncio
    async def test_domestic_buy_clamped_to_orderable_cash(self, broker, run):
        (result, *_) = await run(_order("005930", "KOSPI", quantity=1, price=70_000.0))

        assert result.status == "SUCCESS"
        broker["domestic"].assert_awaited_once()
        broker["prior"].assert_not_awaited()


class TestCheckedToken:
    @pytest.mark.asyncio
    async def test_expired_stored_token_is_refreshed_before_ordering(self, make_account, mock_db, mock_cache):
        account = make_account(asset_type="STOCK_MERITZ")
        get_token = AsyncMock(side_effect=["old", "new"])
        with (
            patch.object(execution_service, "load_meritz_credentials", return_value=("k", "s")),
            patch.object(execution_service, "meritz_get_access_token", get_token),
            patch.object(
                execution_service, "meritz_check_token", AsyncMock(side_effect=[MeritzTokenExpiredError(), None])
            ),
        ):
            token = await execution_service.get_checked_meritz_token(account, account.user_id, mock_db, mock_cache)

        assert token == "new"
        assert [c.kwargs["force_refresh"] for c in get_token.await_args_list] == [False, True]

    @pytest.mark.asyncio
    async def test_check_does_not_need_overseas_permission(self, make_account, mock_db, mock_cache):
        """해외 권한이 없는 계좌(0760)도 국내 주문·취소는 할 수 있어야 한다 — 확인은 원화 예수금 조회로."""
        paths = []

        async def _request(method, path, **kwargs):
            paths.append(path)
            if "overseas" in path:
                raise MeritzApiError("0760", "권한이 없습니다.")
            return {"data": {}}

        account = make_account(asset_type="STOCK_MERITZ")
        with (
            patch.object(execution_service, "load_meritz_credentials", return_value=("k", "s")),
            patch.object(execution_service, "meritz_get_access_token", AsyncMock(return_value="tok")),
            patch("app.meritz.balance.meritz_request", new=_request),
        ):
            token = await execution_service.get_checked_meritz_token(account, account.user_id, mock_db, mock_cache)

        assert (token, paths) == ("tok", ["/accounts/v1/me/deposit"])

    def test_missing_credentials(self, make_account):
        with pytest.raises(BadRequestError, match="메리츠"):
            execution_service.load_meritz_credentials(make_account(asset_type="STOCK_MERITZ"))

    def test_credentials_decrypted(self, make_account):
        account = make_account(meritz_app_key="a", meritz_app_secret="b")
        with patch("app.services.accounts.credential_service.decrypt", side_effect=lambda v: v * 2):
            assert execution_service.load_meritz_credentials(account) == ("aa", "bb")


class TestAccountGroupRouting:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("strategy", ["FULL", "TWO_PHASE"])
    async def test_meritz_routes_to_meritz(self, make_account, mock_db, mock_cache, strategy):
        account = make_account(asset_type="STOCK_MERITZ", is_mock_mode=True)  # 컬럼 기본값
        meritz = AsyncMock(return_value=[])
        kis = AsyncMock()
        with (
            patch.object(execution_service, "load_executable_account", AsyncMock(return_value=account)),
            patch.object(execution_service, "_execute_meritz_account_orders", meritz),
            patch.object(execution_service, "_execute_kis_account_orders", kis),
        ):
            result = await execution_service._execute_account_group(
                str(account.id), [_order()], account.user_id, mock_db, mock_cache, strategy
            )
        assert result.is_mock is False  # 실주문이 이력에 "모의"로 남지 않게
        meritz.assert_awaited_once()
        kis.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_unknown_type_never_reaches_kis(self, make_account, mock_db, mock_cache):
        account = make_account(asset_type="STOCK_TOSS")
        kis = AsyncMock()
        with (
            patch.object(execution_service, "load_executable_account", AsyncMock(return_value=account)),
            patch.object(execution_service, "_execute_kis_account_orders", kis),
            pytest.raises(BadRequestError),
        ):
            await execution_service._execute_account_group(
                str(account.id), [_order()], account.user_id, mock_db, mock_cache, "FULL"
            )
        kis.assert_not_awaited()


@pytest.mark.asyncio
async def test_usd_buying_power_uses_meritz_estimate(make_account, mock_db, mock_cache):
    from app.services.rebalancing.usd_buying_power import fetch_usd_buying_power

    account = make_account(asset_type="STOCK_MERITZ")
    with (
        patch.object(execution_service, "load_executable_account", AsyncMock(return_value=account)),
        patch.object(execution_service, "get_checked_meritz_token", AsyncMock(return_value="tok")),
        patch("app.meritz.balance.get_overseas_orderable_usd", AsyncMock(return_value=12.5)),
    ):
        assert await fetch_usd_buying_power(account.id, account.user_id, mock_db, mock_cache) == 12.5


@pytest.mark.asyncio
async def test_usd_buying_power_unknown_type_is_none_without_kis(make_account, mock_db, mock_cache):
    from app.services.rebalancing.usd_buying_power import fetch_usd_buying_power

    account = make_account(asset_type="STOCK_NEW", kis_app_key="k", kis_app_secret="s")
    with (
        patch.object(execution_service, "load_executable_account", AsyncMock(return_value=account)),
        patch.object(execution_service, "load_kis_credentials") as kis,
    ):
        assert await fetch_usd_buying_power(account.id, account.user_id, mock_db, mock_cache) is None
    kis.assert_not_called()


def test_auto_sell_orders_include_meritz_but_not_toss():
    """자동 매도는 주문 가능한 증권사 보유분만 나눠 판다(메리츠 포함, 토스 제외)."""
    from types import SimpleNamespace

    from app.services.rebalancing.order_builder import _build_sell_orders

    def holder(account_id: str, asset_type: str) -> SimpleNamespace:
        return SimpleNamespace(account_id=account_id, asset_type=asset_type, quantity=5, tax_type="GENERAL")

    item = SimpleNamespace(ticker="SCHD", name="SCHD", market="NYSE")
    holders = {"SCHD": [holder("m", "STOCK_MERITZ"), holder("t", "STOCK_TOSS")]}

    orders = _build_sell_orders(item, 10, holders, "MARKET", None)

    assert [(o.account_id, o.quantity) for o in orders] == [("m", 5)]
