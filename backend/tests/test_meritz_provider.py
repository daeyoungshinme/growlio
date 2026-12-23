"""providers/meritz_provider.py — 국내+해외 합산·토큰 재발급·오류 매핑 (plans/166)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.exceptions import ProviderApiError, ProviderCredentialError
from app.providers.meritz_provider import MeritzProvider

_DOMESTIC = {
    "positions": [
        {
            "ticker": "005930",
            "name": "삼성전자",
            "market": "KOSPI",
            "qty": 10.0,
            "avg_price": 70_000.0,
            "current_price": 75_000.0,
            "value_krw": 750_000.0,
            "currency": "KRW",
        }
    ],
    "total_value_krw": 750_000.0,
    "invested_krw": 700_000.0,
    "deposit_krw": 100_000.0,
    "orderable_krw": 90_000.0,
}
_OVERSEAS = {
    "positions": [
        {
            "ticker": "QQQ",
            "name": "INVESCO QQQ TRUST",
            "market": "NASDAQ",
            "qty": 1.5,
            "avg_price": 400.0,
            "current_price": 500.0,
            "value_usd": 750.0,
            "currency": "USD",
        }
    ],
    "total_value_usd": 750.0,
    "deposit_usd": 10.0,
}


def _meritz_account(make_account, **over):
    kwargs = {
        "data_source": "MERITZ_API",
        "asset_type": "STOCK_MERITZ",
        "meritz_app_key": "enc_key",
        "meritz_app_secret": "enc_secret",
    }
    kwargs.update(over)
    return make_account(**kwargs)


def _patches(domestic=None, overseas=None, token=None):
    return (
        patch("app.providers.meritz_provider.decrypt", side_effect=lambda v: v.removeprefix("enc_")),
        patch("app.meritz.auth.get_access_token", new=token or AsyncMock(return_value="tok")),
        patch("app.meritz.balance.get_domestic_balance", new=domestic or AsyncMock(return_value=dict(_DOMESTIC))),
        patch("app.meritz.balance.get_overseas_balance", new=overseas or AsyncMock(return_value=dict(_OVERSEAS))),
        patch("app.providers.meritz_provider.sync_usd_krw_rate", new=AsyncMock(return_value=1300.0)),
        patch(
            "app.providers.meritz_provider.enrich_overseas_positions",
            new=AsyncMock(side_effect=lambda positions, cache, **_: positions),
        ),
    )


async def _sync(account, cache, **patch_kwargs):
    p = _patches(**patch_kwargs)
    with p[0], p[1], p[2], p[3], p[4], p[5]:
        return await MeritzProvider().sync(account, db=AsyncMock(), cache=cache)


class TestMeritzProviderSync:
    @pytest.mark.asyncio
    async def test_combines_domestic_and_fractional_overseas(self, override_settings, make_account, mock_cache):
        result = await _sync(_meritz_account(make_account), mock_cache)

        assert {p.ticker for p in result.positions} == {"005930", "QQQ"}
        qqq = next(p for p in result.positions if p.ticker == "QQQ")
        assert qqq.qty == 1.5
        assert qqq.market == "NASDAQ"
        assert result.deposit_krw == 100_000.0
        assert result.deposit_foreign == 10.0
        assert result.orderable_krw == 90_000.0
        assert result.total_value_krw == pytest.approx(750_000 + 750 * 1300 + 100_000 + 10 * 1300)
        # 소수 수량 매입원가를 int로 자르지 않는다(1.5주 → 1주면 원가 과소)
        assert result.invested_krw == pytest.approx(700_000 + 400 * 1.5 * 1300)
        assert result.extra["source"] == "MERITZ_API"

    @pytest.mark.asyncio
    async def test_account_no_is_optional(self, override_settings, make_account, mock_cache):
        result = await _sync(_meritz_account(make_account, meritz_account_no=None), mock_cache)

        assert result.deposit_krw == 100_000.0

    @pytest.mark.asyncio
    async def test_missing_credentials(self, override_settings, make_account, mock_cache):
        with pytest.raises(ProviderCredentialError):
            await MeritzProvider().sync(
                _meritz_account(make_account, meritz_app_key=None), db=AsyncMock(), cache=mock_cache
            )

    @pytest.mark.asyncio
    async def test_refreshes_token_once_on_expiry(self, override_settings, make_account, mock_cache):
        from app.meritz.client import MeritzTokenExpiredError

        token = AsyncMock(side_effect=lambda *a, **kw: "new" if kw.get("force_refresh") else "old")

        async def _domestic(tok):
            if tok == "old":
                raise MeritzTokenExpiredError()
            return dict(_DOMESTIC)

        result = await _sync(
            _meritz_account(make_account), mock_cache, token=token, domestic=AsyncMock(side_effect=_domestic)
        )

        assert result.deposit_krw == 100_000.0
        assert [c.kwargs.get("force_refresh") for c in token.await_args_list] == [False, True]

    @pytest.mark.asyncio
    async def test_overseas_failure_keeps_usd_unknown(self, override_settings, make_account, mock_cache):
        from app.meritz.client import MeritzApiError

        result = await _sync(
            _meritz_account(make_account),
            mock_cache,
            overseas=AsyncMock(side_effect=MeritzApiError("9999", "일시 오류")),
        )

        assert result.overseas_known is False
        assert result.deposit_foreign is None

    @pytest.mark.asyncio
    async def test_invalid_key_maps_to_credential_error(self, override_settings, make_account, mock_cache):
        from app.meritz.client import MeritzApiError

        with pytest.raises(ProviderCredentialError, match="App Key"):
            await _sync(
                _meritz_account(make_account),
                mock_cache,
                token=AsyncMock(side_effect=MeritzApiError("EGW00103", "유효하지 않은 client_id")),
            )

    @pytest.mark.asyncio
    async def test_domestic_api_error_maps_to_provider_error(self, override_settings, make_account, mock_cache):
        from app.meritz.client import MeritzApiError

        with pytest.raises(ProviderApiError, match="5018"):
            await _sync(
                _meritz_account(make_account),
                mock_cache,
                domestic=AsyncMock(side_effect=MeritzApiError("5018", "입력값 오류")),
            )


class TestMeritzCashEvents:
    async def _fetch(self, make_account, mock_cache, get_rows):
        from datetime import date

        with (
            patch("app.providers.meritz_provider.decrypt", side_effect=lambda v: v.removeprefix("enc_")),
            patch("app.meritz.auth.get_access_token", new=AsyncMock(return_value="tok")),
            patch("app.meritz.history.get_cash_rows", new=get_rows),
        ):
            return await MeritzProvider().fetch_cash_events(
                _meritz_account(make_account), AsyncMock(), mock_cache, date(2026, 12, 1), date(2026, 12, 8)
            )

    async def test_maps_rows_with_broker_rate(self, override_settings, make_account, mock_cache):
        from datetime import date

        from app.meritz.history import MeritzCashRow

        row = MeritzCashRow("DIVIDEND", date(2026, 12, 1), 1.36, "USD", 1360.0, "SCHD", "SCHWAB", "k", False)
        events = await self._fetch(make_account, mock_cache, AsyncMock(return_value=[row]))
        assert [(e.kind, e.amount, e.currency, e.fx_rate, e.ticker) for e in events] == [
            ("DIVIDEND", 1.36, "USD", 1360.0, "SCHD")
        ]

    async def test_api_error_maps_to_provider_error(self, override_settings, make_account, mock_cache):
        from app.meritz.client import MeritzApiError

        with pytest.raises(ProviderApiError, match="거래내역 조회"):
            await self._fetch(make_account, mock_cache, AsyncMock(side_effect=MeritzApiError("5018", "입력값 오류")))


class TestMeritzAccountCreateSchema:
    """메리츠 API는 계좌번호를 쓰지 않지만 계좌 구분용으로 키움처럼 필수로 받는다(2026-12-02 사용자 결정)."""

    _BASE = {"name": "메리츠", "asset_type": "STOCK_MERITZ", "data_source": "MERITZ_API"}

    def test_requires_account_no(self):
        from pydantic import ValidationError

        from app.schemas.asset import AssetAccountCreate

        with pytest.raises(ValidationError, match="메리츠 계좌번호"):
            AssetAccountCreate(**self._BASE, meritz_account_no="  ", meritz_app_key="k", meritz_app_secret="s")

    def test_requires_key_and_secret(self):
        from pydantic import ValidationError

        from app.schemas.asset import AssetAccountCreate

        with pytest.raises(ValidationError, match="App Key"):
            AssetAccountCreate(**self._BASE, meritz_account_no="12345678-01", meritz_app_key="k")

    def test_valid(self):
        from app.schemas.asset import AssetAccountCreate

        acc = AssetAccountCreate(
            **self._BASE, meritz_account_no="12345678-01", meritz_app_key="k", meritz_app_secret="s"
        )
        assert acc.meritz_account_no == "12345678-01"

    def test_create_route_spec_requires_account_no(self):
        from app.services.accounts.asset_credential_service import BROKER_CREDENTIAL_SPECS

        assert BROKER_CREDENTIAL_SPECS["MERITZ_API"].required_account_no_attr == "meritz_account_no"
