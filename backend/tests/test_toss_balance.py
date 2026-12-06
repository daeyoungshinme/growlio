"""app/toss/balance.py 테스트 — accountSeq 해석 · holdings/buying-power 파싱."""

from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import ProviderCredentialError
from app.toss import balance as toss_balance


@pytest.fixture
def cache():
    c = AsyncMock()
    c.get = AsyncMock(return_value=None)
    c.setex = AsyncMock()
    return c


class TestResolveAccountSeq:
    @pytest.mark.asyncio
    async def test_matches_by_account_no(self, cache):
        accounts = {
            "result": [
                {"accountNo": "111-11", "accountSeq": 1, "accountType": "BROKERAGE"},
                {"accountNo": "222-22", "accountSeq": 2, "accountType": "PENSION_SAVINGS"},
            ]
        }
        with patch("app.toss.balance.toss_request", AsyncMock(return_value=accounts)):
            seq = await toss_balance.resolve_account_seq("t", account_id="a", account_no="22222", cache=cache)
        assert seq == "2"
        cache.setex.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_falls_back_to_single_brokerage(self, cache):
        accounts = {
            "result": [
                {"accountNo": "111-11", "accountSeq": 9, "accountType": "BROKERAGE"},
                {"accountNo": "222-22", "accountSeq": 2, "accountType": "PENSION_SAVINGS"},
            ]
        }
        with patch("app.toss.balance.toss_request", AsyncMock(return_value=accounts)):
            seq = await toss_balance.resolve_account_seq("t", account_id="a", account_no="99999", cache=cache)
        assert seq == "9"

    @pytest.mark.asyncio
    async def test_multiple_brokerage_no_match_raises(self, cache):
        accounts = {
            "result": [
                {"accountNo": "111-11", "accountSeq": 1, "accountType": "BROKERAGE"},
                {"accountNo": "222-22", "accountSeq": 2, "accountType": "BROKERAGE"},
            ]
        }
        with (
            patch("app.toss.balance.toss_request", AsyncMock(return_value=accounts)),
            pytest.raises(ProviderCredentialError),
        ):
            await toss_balance.resolve_account_seq("t", account_id="a", account_no="00000", cache=cache)

    @pytest.mark.asyncio
    async def test_uses_cache_when_present(self, cache):
        cache.get = AsyncMock(return_value="42")
        with patch("app.toss.balance.toss_request", AsyncMock()) as req:
            seq = await toss_balance.resolve_account_seq("t", account_id="a", account_no="1", cache=cache)
        assert seq == "42"
        req.assert_not_called()


class TestGetBalance:
    @pytest.mark.asyncio
    async def test_parses_holdings_and_deposits(self, cache):
        holdings = {
            "result": {
                "totalPurchaseAmount": {"krw": 700000, "usd": 500},
                "marketValue": {"amount": {"krw": 750000, "usd": 600}},
                "items": [
                    {
                        "symbol": "005930",
                        "name": "삼성전자",
                        "marketCountry": "KR",
                        "currency": "KRW",
                        "quantity": 10,
                        "lastPrice": 75000,
                        "averagePurchasePrice": 70000,
                    },
                    {
                        "symbol": "AAPL",
                        "name": "Apple",
                        "marketCountry": "US",
                        "currency": "USD",
                        "quantity": 0,  # 0주 → 제외
                        "lastPrice": 200,
                        "averagePurchasePrice": 150,
                    },
                ],
            }
        }

        async def fake_request(method, path, **kwargs):
            if path == toss_balance.TOSS_ACCOUNTS_PATH:
                return {"result": [{"accountNo": "1", "accountSeq": 7, "accountType": "BROKERAGE"}]}
            if path == toss_balance.TOSS_HOLDINGS_PATH:
                return holdings
            if path == toss_balance.TOSS_BUYING_POWER_PATH:
                cur = kwargs["params"]["currency"]
                return {"result": {"currency": cur, "cashBuyingPower": 123 if cur == "KRW" else 45}}
            raise AssertionError(path)

        with patch("app.toss.balance.toss_request", side_effect=fake_request):
            result = await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)

        assert cache.get.await_count  # accountSeq 캐시 조회
        assert len(result["positions"]) == 1
        assert result["positions"][0]["ticker"] == "005930"
        assert result["invested"] == {"krw": 700000.0, "usd": 500.0}
        assert result["market_value"] == {"krw": 750000.0, "usd": 600.0}
        assert result["deposit_krw"] == 123.0
        assert result["deposit_usd"] == 45.0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("item", "market", "currency"),
        [
            ({"marketCountry": "KR", "currency": "KRW"}, "KOSPI", "KRW"),
            ({"marketCountry": "US", "currency": "USD"}, "US", "USD"),
            ({"currency": "USD"}, "US", "USD"),  # marketCountry 누락 — 통화 기준
            ({"marketCountry": "US"}, "KOSPI", "KRW"),  # 통화 누락 → KRW로 보고 시장도 일치시킨다
        ],
    )
    async def test_market_follows_currency(self, cache, item, market, currency):
        """시장 판정이 provider 해외 보강 기준(currency)과 어긋나지 않는다 (docs/plans/39 #11)."""
        holdings = {"result": {"items": [{"symbol": "X", "name": "x", "quantity": 1, **item}]}}

        async def fake_request(method, path, **kwargs):
            if path == toss_balance.TOSS_ACCOUNTS_PATH:
                return {"result": [{"accountNo": "1", "accountSeq": 7, "accountType": "BROKERAGE"}]}
            if path == toss_balance.TOSS_HOLDINGS_PATH:
                return holdings
            return {"result": {"cashBuyingPower": 0}}

        with patch("app.toss.balance.toss_request", side_effect=fake_request):
            result = await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)

        pos = result["positions"][0]
        assert (pos["market"], pos["currency"]) == (market, currency)

    @pytest.mark.asyncio
    async def test_fractional_quantity_preserved(self, cache):
        """토스는 소수점 주식을 판다 — int로 자르면 0.5주가 0주(평가액 0)가 된다."""
        holdings = {
            "result": {
                "items": [
                    {"symbol": "AAPL", "name": "Apple", "quantity": "0.5", "currency": "USD", "lastPrice": 200},
                ]
            }
        }

        async def fake_request(method, path, **kwargs):
            if path == toss_balance.TOSS_ACCOUNTS_PATH:
                return {"result": [{"accountNo": "1", "accountSeq": 7, "accountType": "BROKERAGE"}]}
            if path == toss_balance.TOSS_HOLDINGS_PATH:
                return holdings
            return {"result": {"cashBuyingPower": 0}}

        with patch("app.toss.balance.toss_request", side_effect=fake_request):
            result = await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)

        assert result["positions"][0]["qty"] == 0.5

    @staticmethod
    def _fake_request(failing_currency: str):
        from app.toss.client import TossApiError

        async def fake_request(method, path, **kwargs):
            if path == toss_balance.TOSS_ACCOUNTS_PATH:
                return {"result": [{"accountNo": "1", "accountSeq": 7, "accountType": "BROKERAGE"}]}
            if path == toss_balance.TOSS_HOLDINGS_PATH:
                return {"result": {"items": []}}
            cur = kwargs["params"]["currency"]
            if cur == failing_currency:
                raise TossApiError("internal-error", "temporary")
            return {"result": {"currency": cur, "cashBuyingPower": 100}}

        return fake_request

    @pytest.mark.asyncio
    async def test_usd_buying_power_failure_is_unknown_not_zero(self, cache):
        """달러 조회 실패는 0이 아니라 None(미확인) — 기존 deposit_usd를 유지해야 한다 (plans/156 A2)."""
        with patch("app.toss.balance.toss_request", side_effect=self._fake_request("USD")):
            result = await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)

        assert result["deposit_krw"] == 100.0
        assert result["deposit_usd"] is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [400, 503])
    async def test_usd_buying_power_http_error_is_unknown(self, cache, status):
        """토스 오류가 HTTP 4xx/5xx로 오면 `broker_request`는 `TossApiError`가 아니라 `HTTPStatusError`를 던진다 —
        실제 공통 헬퍼를 거쳐도 달러는 미확인(None)이고 원화·보유종목은 저장돼야 한다."""
        import httpx

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith(toss_balance.TOSS_ACCOUNTS_PATH):
                return httpx.Response(200, json={"result": [{"accountNo": "1", "accountSeq": 7}]})
            if path.endswith(toss_balance.TOSS_HOLDINGS_PATH):
                return httpx.Response(200, json={"result": {"items": []}})
            if request.url.params.get("currency") == "USD":
                return httpx.Response(status, json={"error": {"code": "internal-error", "message": "temporary"}})
            return httpx.Response(200, json={"result": {"currency": "KRW", "cashBuyingPower": 100}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with (
            patch("app.providers.http_client._get_client", return_value=client),
            patch("app.providers.http_client.asyncio.sleep", new=AsyncMock()),
        ):
            result = await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)

        assert result["deposit_krw"] == 100.0
        assert result["deposit_usd"] is None

    @pytest.mark.asyncio
    async def test_krw_buying_power_failure_fails_sync(self, cache):
        """원화 조회 실패를 0으로 저장하면 그날 스냅샷 현금이 통째로 빠진다 — 동기화 실패로 올린다."""
        from app.toss.client import TossApiError

        with (
            patch("app.toss.balance.toss_request", side_effect=self._fake_request("KRW")),
            pytest.raises(TossApiError),
        ):
            await toss_balance.get_balance("t", account_id="a", account_no="1", cache=cache)


class TestRawPositionFractionalQty:
    def test_usd_position_keeps_fractional_qty_and_value(self):
        from app.providers.base import raw_to_position

        pos = raw_to_position(
            {
                "ticker": "AAPL",
                "name": "Apple",
                "market": "NASDAQ",
                "currency": "USD",
                "qty": 0.5,
                "current_price": 200,
            },
            usd_krw_rate=1400.0,
        )

        assert pos.qty == 0.5
        assert pos.value_krw == 0.5 * 200 * 1400.0
