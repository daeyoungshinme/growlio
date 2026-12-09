"""계좌별 직접 주문 라우터(plans/208) — `POST /orders/direct`, `GET /orders/market-status`."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.rebalancing import DirectOrderRequest


def _body(account_id: uuid.UUID | None = None, **order) -> DirectOrderRequest:
    return DirectOrderRequest(
        account_id=account_id or uuid.uuid4(),
        order={"ticker": "005930", "name": "삼성전자", "market": "KOSPI", "side": "BUY", "quantity": 1, **order},
        idempotency_key="abcdefgh-1234",
    )


def _account(asset_type: str = "STOCK_KIS") -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), asset_type=asset_type)


async def _call(api, body, *, account=None, claim=True, execute=None, mock_db=None, mock_request=None, user_id=None):
    execute = execute or AsyncMock(return_value=([], uuid.uuid4()))
    with (
        patch.object(api, "get_owned_account", new=AsyncMock(return_value=account or _account())),
        patch.object(api, "claim_durable", new=AsyncMock(return_value=claim)),
        patch.object(api, "execute_rebalancing", new=execute),
    ):
        await api.place_direct_order(
            request=mock_request,
            body=body,
            current_user=SimpleNamespace(id=user_id or uuid.uuid4()),
            db=mock_db,
            cache=None,
        )
    return execute


class TestDirectOrderSchema:
    def test_order_account_is_forced_to_body_account(self):
        account_id = uuid.uuid4()
        body = DirectOrderRequest(
            account_id=account_id,
            order={
                "ticker": "005930",
                "name": "삼성전자",
                "market": "KOSPI",
                "side": "BUY",
                "quantity": 1,
                "account_id": str(uuid.uuid4()),
            },
            idempotency_key="abcdefgh-1234",
        )
        assert body.order.account_id == str(account_id)

    @pytest.mark.parametrize("quantity", [0, -1])
    def test_rejects_non_positive_quantity(self, quantity):
        with pytest.raises(ValidationError):
            _body(quantity=quantity)

    @pytest.mark.parametrize("market", ["KOSPI", "KOSDAQ", "KRX", "NYSE", "nasdaq", "AMEX"])
    def test_accepts_markets_the_executor_routes(self, market):
        assert _body(market=market).order.market == market

    @pytest.mark.parametrize("market", ["TSE", "HKEX", "LSE", "NASDAQ_US", "US", "MEX", ""])
    def test_rejects_markets_the_executor_would_send_to_krx(self, market):
        # 실행기는 NYSE·NASDAQ·AMEX 밖의 해외 시장을 국내(KRX) 주문으로 보낸다(plans/209)
        with pytest.raises(ValidationError, match="국내·미국"):
            _body(ticker="7203", market=market)

    def test_limit_requires_price(self):
        with pytest.raises(ValidationError):
            _body(order_type="LIMIT")

    def test_idempotency_key_required(self):
        with pytest.raises(ValidationError):
            DirectOrderRequest(
                account_id=uuid.uuid4(),
                order={"ticker": "AAPL", "name": "Apple", "market": "NASDAQ", "side": "SELL", "quantity": 1},
            )


class TestPlaceDirectOrder:
    @pytest.mark.asyncio
    async def test_executes_single_order_without_portfolio(self, mock_db, mock_request):
        from app.api.v1 import direct_order as api

        account_id = uuid.uuid4()
        user_id = uuid.uuid4()
        body = _body(account_id, side="SELL", quantity=3)
        execute = await _call(api, body, mock_db=mock_db, mock_request=mock_request, user_id=user_id)

        execute.assert_awaited_once()
        kwargs = execute.await_args.kwargs
        assert kwargs["portfolio_id"] is None
        assert kwargs["triggered_by"] == "DIRECT"
        assert kwargs["strategy"] == "FULL"
        assert kwargs["account_id"] == account_id
        assert kwargs["user_id"] == user_id
        [order] = kwargs["orders"]
        assert order.side == "SELL"
        assert order.quantity == 3
        assert order.account_id == str(account_id)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("asset_type", ["STOCK_TOSS", "CASH"])
    async def test_non_order_account_returns_400(self, asset_type, mock_db, mock_request):
        from app.api.v1 import direct_order as api

        execute = AsyncMock()
        with pytest.raises(HTTPException) as exc_info:
            await _call(
                api, _body(), account=_account(asset_type), execute=execute, mock_db=mock_db, mock_request=mock_request
            )
        assert exc_info.value.status_code == 400
        execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_duplicate_key_returns_409_without_ordering(self, mock_db, mock_request):
        from app.api.v1 import direct_order as api
        from app.exceptions import OrderAlreadyAcceptedError

        execute = AsyncMock()
        with pytest.raises(OrderAlreadyAcceptedError) as exc_info:
            await _call(api, _body(), claim=False, execute=execute, mock_db=mock_db, mock_request=mock_request)
        assert exc_info.value.status_code == 409
        execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_not_owned_account_returns_404(self, mock_db, mock_request):
        from app.api.v1 import direct_order as api

        execute = AsyncMock()
        with (
            patch.object(
                api, "get_owned_account", new=AsyncMock(side_effect=HTTPException(status_code=404, detail="x"))
            ),
            patch.object(api, "execute_rebalancing", new=execute),
            pytest.raises(HTTPException) as exc_info,
        ):
            await api.place_direct_order(
                request=mock_request,
                body=_body(),
                current_user=SimpleNamespace(id=uuid.uuid4()),
                db=mock_db,
                cache=None,
            )
        assert exc_info.value.status_code == 404
        execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_paused_broker_conflict_propagates(self, mock_db, mock_request):
        """운영 서버의 키움 계좌 — 실행기의 차단(ConflictError)이 그대로 올라가 화면에 문구가 보인다."""
        from app.api.v1 import direct_order as api
        from app.exceptions import ConflictError

        execute = AsyncMock(side_effect=ConflictError(detail="paused"))
        with pytest.raises(ConflictError):
            await _call(
                api,
                _body(),
                account=_account("STOCK_KIWOOM"),
                execute=execute,
                mock_db=mock_db,
                mock_request=mock_request,
            )


class TestMarketStatus:
    @pytest.mark.asyncio
    async def test_reports_both_markets(self):
        from app.api.v1 import direct_order as api

        with (
            patch.object(api, "is_korean_market_open", return_value=True),
            patch.object(api, "is_us_market_open", return_value=False),
        ):
            result = await api.get_market_status(current_user=SimpleNamespace(id=uuid.uuid4()))
        assert result.kr_open is True
        assert result.us_open is False


class TestDirectExecutionHistory:
    @pytest.mark.asyncio
    async def test_history_saved_without_portfolio(self, mock_db):
        """실행 이력이 portfolio_id=None·DIRECT로 저장된다(포트폴리오 캐시 무효화는 건너뜀)."""
        from app.services.rebalancing import execution_service as svc

        account_id = uuid.uuid4()
        order = _body(account_id).order
        group_result = svc.ExecutionResult(
            account_id=str(account_id),
            account_name="KIS",
            is_mock=True,
            orders=[],
            success_count=0,
            fail_count=0,
            executed_at="2026-12-08T00:00:00+00:00",
        )
        save = AsyncMock(return_value=uuid.uuid4())
        invalidate = AsyncMock()
        with (
            patch.object(svc, "any_broker_api_paused", new=AsyncMock(return_value=False)),
            patch.object(svc, "_execute_account_group", new=AsyncMock(return_value=group_result)),
            patch.object(svc, "_save_execution_history", new=save),
            patch.object(svc, "invalidate_rebalancing_analysis_cache", new=invalidate),
        ):
            await svc.execute_rebalancing(
                user_id=uuid.uuid4(),
                account_id=account_id,
                orders=[order],
                db=mock_db,
                cache=object(),
                portfolio_id=None,
                triggered_by="DIRECT",
            )

        args = save.await_args.args
        assert args[2] is None  # portfolio_id
        assert args[3] == "DIRECT"
        invalidate.assert_not_awaited()


class TestDirectOrderHttp:
    """라우트 등록·인증·레이트리밋·오류 본문까지 HTTP로 확인한다(plans/212 A7)."""

    URL = "/api/v1/orders/direct"

    @staticmethod
    def _payload(**order) -> dict:
        return {
            "account_id": str(uuid.uuid4()),
            "order": {"ticker": "005930", "name": "삼성전자", "market": "KOSPI", "side": "BUY", "quantity": 1, **order},
            "idempotency_key": "abcdefgh-1234",
        }

    @staticmethod
    def _client(claim: bool = True):
        from contextlib import ExitStack

        from fastapi.testclient import TestClient

        from app.api.v1 import direct_order as api
        from tests.api_helpers import make_mock_db, make_user, setup_app

        app = setup_app(make_user(), make_mock_db())
        stack = ExitStack()
        execute = AsyncMock(return_value=([], uuid.uuid4()))
        stack.enter_context(patch.object(api, "get_owned_account", new=AsyncMock(return_value=_account())))
        stack.enter_context(patch.object(api, "claim_durable", new=AsyncMock(return_value=claim)))
        stack.enter_context(patch.object(api, "execute_rebalancing", new=execute))
        client = stack.enter_context(TestClient(app, raise_server_exceptions=False))
        return stack, client, execute

    def test_requires_auth(self, override_settings):
        from fastapi.testclient import TestClient

        from app.api.deps import get_current_user
        from app.main import app

        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(self.URL, json=self._payload())
        assert resp.status_code == 401

    def test_places_order(self, override_settings):
        stack, client, execute = self._client()
        with stack:
            resp = client.post(self.URL, json=self._payload())
        assert resp.status_code == 200
        assert resp.json() == []
        execute.assert_awaited_once()

    def test_duplicate_key_body_carries_code(self, override_settings):
        """화면은 문구가 아니라 `code`로 '접수 불명'을 가른다 — 키움 차단 409와 구분된다."""
        stack, client, execute = self._client(claim=False)
        with stack:
            resp = client.post(self.URL, json=self._payload())
        assert resp.status_code == 409
        assert resp.json()["code"] == "ORDER_ALREADY_ACCEPTED"
        assert "이미 접수된 주문" in resp.json()["detail"]
        execute.assert_not_awaited()

    def test_paused_broker_conflict_has_no_code(self, override_settings):
        from app.exceptions import ConflictError

        stack, client, execute = self._client()
        execute.side_effect = ConflictError(detail="paused")
        with stack:
            resp = client.post(self.URL, json=self._payload())
        assert resp.status_code == 409
        assert "code" not in resp.json()

    def test_limit_without_price_is_422(self, override_settings):
        stack, client, execute = self._client()
        with stack:
            resp = client.post(self.URL, json=self._payload(order_type="LIMIT"))
        assert resp.status_code == 422
        execute.assert_not_awaited()

    def test_rate_limited_after_five_per_minute(self, override_settings):
        stack, client, _execute = self._client()
        with stack:
            codes = [client.post(self.URL, json=self._payload()).status_code for _ in range(6)]
        assert codes[:5] == [200] * 5
        assert codes[5] == 429
