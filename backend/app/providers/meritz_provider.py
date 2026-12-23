"""메리츠증권 Open API 브로커 프로바이더 (잔고 동기화 — 주문은 `services/rebalancing/_meritz_order_executor.py`).

키움 provider와 구조가 같다: 국내 잔고 + 해외 잔고(`fetch_overseas_cached` — 실패는 미확인 처리)를 합친다.
모의투자가 없어 `is_mock_mode`를 쓰지 않고, 앱키가 계좌에 묶여 계좌번호도 쓰지 않는다(표시용).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import date
from typing import TYPE_CHECKING

import httpx
import structlog

from app.exceptions import ProviderApiError, ProviderCredentialError, ProviderNetworkError
from app.providers._error_mapping import map_http_status_error, map_network_error
from app.providers._fx_history import read_fx_history
from app.providers._overseas_cache import fetch_overseas_cached
from app.providers._overseas_name_enrichment import enrich_overseas_positions
from app.providers._retry import with_token_refresh
from app.providers.base import (
    SYNC_TIMEOUT_SECONDS,
    BalanceResult,
    BrokerCashEvent,
    BrokerProvider,
    FxConversion,
    combine_domestic_overseas,
)
from app.providers.http_client import MaxRetriesExceededError
from app.services.accounts.credential_service import decrypt
from app.utils.cache_keys import fx_history_key
from app.utils.currency import sync_usd_krw_rate
from app.utils.kst import today_kst

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache_store import CacheStore
    from app.models.asset import AssetAccount

logger = structlog.get_logger()

# 잘못된 client_id(오타·폐기·약정 해지)
_INVALID_KEY_CODES = frozenset({"EGW00103"})

_TRANSLATED_ERRORS: tuple[type[Exception], ...] = (
    httpx.HTTPStatusError,
    httpx.ConnectError,
    httpx.TimeoutException,
    RuntimeError,
)


def _provider_error(e: Exception, action: str) -> Exception:
    """메리츠 호출 예외 → 동기화와 같은 계층의 Provider 예외."""
    from app.meritz.client import MeritzApiError, MeritzTokenExpiredError

    if isinstance(e, MeritzApiError):
        if e.code in _INVALID_KEY_CODES:
            return ProviderCredentialError(
                "메리츠 App Key가 유효하지 않습니다. 키를 폐기·재발급했거나 약정이 해지됐는지 확인하세요."
            )
        return ProviderApiError(f"메리츠 {action} 실패: {e.message} (코드={e.code})")
    if isinstance(e, MeritzTokenExpiredError):
        return ProviderCredentialError("메리츠 토큰이 거부되었습니다. App Key/Secret을 확인하세요.")
    if isinstance(e, httpx.HTTPStatusError):
        return map_http_status_error(e, broker_name="메리츠", message_key="rsp_msg")
    if isinstance(e, (httpx.ConnectError, httpx.TimeoutException)):
        return map_network_error("메리츠")
    if isinstance(e, MaxRetriesExceededError):  # RuntimeError 하위라 아래 일반 분기보다 먼저
        return ProviderApiError("메리츠 API 속도 제한 초과. 잠시 후 다시 시도하세요.", http_status=429)
    if isinstance(e, RuntimeError):
        return ProviderApiError(str(e), http_status=502)
    return e  # _TRANSLATED_ERRORS 밖은 부르는 쪽이 잡지 않는다


class MeritzProvider(BrokerProvider):
    PROVIDER_ID = "MERITZ_API"
    PROVIDER_NAME = "메리츠증권 Open API"

    async def sync(self, account: AssetAccount, db: AsyncSession, cache: CacheStore | None) -> BalanceResult:
        from app.meritz.auth import get_access_token as meritz_get_access_token
        from app.meritz.balance import get_domestic_balance, get_overseas_balance
        from app.meritz.client import MeritzApiError, MeritzTokenExpiredError

        if not account.meritz_app_key or not account.meritz_app_secret:
            raise ProviderCredentialError("메리츠 API 자격증명(App Key/Secret)이 설정되지 않았습니다")
        if cache is None:
            raise ProviderApiError("캐시 연결이 필요합니다.")

        app_key = decrypt(account.meritz_app_key)
        app_secret = decrypt(account.meritz_app_secret)
        account_id = str(account.id)
        logger.info("meritz_sync_start", account_id=account_id)

        async def _get_token(force_refresh: bool) -> str:
            return await meritz_get_access_token(
                app_key,
                app_secret,
                cache=cache,
                db=db,
                user_id=str(account.user_id),
                account_id=account_id,
                force_refresh=force_refresh,
            )

        async def _fetch(token: str) -> tuple[dict, dict]:
            return await asyncio.gather(
                get_domestic_balance(token),
                fetch_overseas_cached(
                    lambda: get_overseas_balance(token),
                    account.id,
                    cache,
                    token_expired_exc=MeritzTokenExpiredError,
                    broker_name="메리츠",
                ),
            )

        async def _do() -> tuple[dict, dict]:
            return await with_token_refresh(
                _fetch,
                _get_token,
                MeritzTokenExpiredError,
                on_expired=lambda: logger.warning("meritz_token_expired_refreshing", account_id=account_id),
            )

        try:
            domestic, overseas = await asyncio.wait_for(_do(), timeout=SYNC_TIMEOUT_SECONDS)
        except TimeoutError as e:
            logger.error("meritz_sync_timeout", account_id=account_id)
            raise ProviderNetworkError(
                f"메리츠 API 응답 시간 초과 (약 {int(SYNC_TIMEOUT_SECONDS)}초). 잠시 후 다시 시도하세요."
            ) from e
        except _TRANSLATED_ERRORS + (MeritzApiError, MeritzTokenExpiredError) as e:
            raise _provider_error(e, "계좌 조회") from e

        usd_krw_rate = await sync_usd_krw_rate(
            cache, needs_usd=bool(overseas["positions"] or overseas.get("deposit_usd") or account.deposit_usd)
        )

        overseas_positions = await enrich_overseas_positions(
            overseas["positions"], cache, db=db, user_id=account.user_id
        )
        result = combine_domestic_overseas(
            domestic,
            overseas,
            overseas_positions,
            usd_krw_rate,
            "MERITZ_API",
            orderable_krw=domestic.get("orderable_krw"),
        )
        logger.info("meritz_sync_done", account_id=account_id, total_krw=result.total_value_krw)
        return result

    async def fetch_cash_events(
        self,
        account: AssetAccount,
        db: AsyncSession,
        cache: CacheStore | None,
        start: date,
        end: date,
    ) -> list[BrokerCashEvent]:
        """거래내역(`/accounts/v1/me/transactions`)에서 입출금·배당·이자를 고른다(plans/203)."""
        from app.meritz.history import get_cash_rows

        rows = await self._read_with_token(
            account, db, cache, lambda token: get_cash_rows(token, start, end), "거래내역 조회"
        )
        return [
            BrokerCashEvent(
                kind=r.kind,
                day=r.day,
                amount=r.amount,
                currency=r.currency,
                broker_key=r.broker_key,
                ticker=r.ticker,
                ticker_name=r.ticker_name,
                fx_rate=r.fx_rate,
                is_cancellation=r.is_cancellation,
            )
            for r in rows
        ]

    async def fetch_fx_conversions(
        self, account: AssetAccount, db: AsyncSession, cache: CacheStore | None
    ) -> list[FxConversion]:
        from app.meritz.forex import get_conversions

        today = today_kst()
        # 계좌번호는 표시용이고 앱키에 계좌가 묶인다 — 앱키가 바뀌면 처음부터 다시 읽는다
        return await read_fx_history(
            db,
            fx_history_key("meritz", account.user_id, account.id, account.meritz_app_key),
            today,
            lambda start: self._read_with_token(
                account, db, cache, lambda token: get_conversions(token, start, today), "환전 내역 조회"
            ),
        )

    async def _read_with_token[T](
        self,
        account: AssetAccount,
        db: AsyncSession,
        cache: CacheStore | None,
        read: Callable[[str], Awaitable[T]],
        action: str,
    ) -> T:
        """토큰 준비(만료 시 1회 재발급) 후 조회하고, 실패를 Provider 예외로 바꾼다."""
        from app.meritz.auth import get_access_token as meritz_get_access_token
        from app.meritz.client import MeritzApiError, MeritzTokenExpiredError

        if not account.meritz_app_key or not account.meritz_app_secret:
            raise ProviderCredentialError("메리츠 API 자격증명(App Key/Secret)이 설정되지 않았습니다")
        if cache is None:
            raise ProviderApiError("캐시 연결이 필요합니다.")
        app_key = decrypt(account.meritz_app_key)
        app_secret = decrypt(account.meritz_app_secret)

        async def _get_token(force_refresh: bool) -> str:
            return await meritz_get_access_token(
                app_key,
                app_secret,
                cache=cache,
                db=db,
                user_id=str(account.user_id),
                account_id=str(account.id),
                force_refresh=force_refresh,
            )

        try:
            return await with_token_refresh(read, _get_token, MeritzTokenExpiredError)
        except _TRANSLATED_ERRORS + (MeritzApiError, MeritzTokenExpiredError) as e:
            raise _provider_error(e, action) from e
