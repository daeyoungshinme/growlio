"""KIS(한국투자증권) 브로커 프로바이더."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import TYPE_CHECKING

import httpx
import structlog

from app.exceptions import BalancePaginationError, ProviderApiError, ProviderCredentialError, ProviderNetworkError
from app.kis.auth import get_access_token
from app.kis.balance import get_domestic_balance, get_overseas_balance
from app.kis.client import KisApiError, KisTokenExpiredError
from app.providers._error_mapping import map_http_status_error, map_network_error
from app.providers._overseas_cache import fetch_overseas_cached
from app.providers._overseas_name_enrichment import enrich_overseas_positions
from app.providers._retry import with_token_refresh
from app.providers.base import (
    SYNC_TIMEOUT_SECONDS,
    BalanceResult,
    BrokerCashEvent,
    BrokerProvider,
    combine_domestic_overseas,
)
from app.providers.http_client import MaxRetriesExceededError
from app.services.accounts.credential_service import decrypt
from app.utils.currency import sync_usd_krw_rate
from app.utils.masking import mask_account_no

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.cache_store import CacheStore
    from app.models.asset import AssetAccount

logger = structlog.get_logger()


class KISProvider(BrokerProvider):
    PROVIDER_ID = "KIS_API"
    PROVIDER_NAME = "한국투자증권 KIS API"

    async def sync(self, account: AssetAccount, db: AsyncSession, cache: CacheStore | None) -> BalanceResult:
        if not account.kis_app_key or not account.kis_app_secret:
            raise ProviderCredentialError(
                "KIS 자격증명이 설정되지 않았습니다. 계좌 설정에서 App Key와 App Secret을 입력해주세요."
            )
        if not account.kis_account_no:
            raise ProviderCredentialError("KIS 계좌번호가 설정되지 않았습니다.")
        if cache is None:
            raise ProviderApiError("캐시 연결이 필요합니다.")
        account_no: str = account.kis_account_no
        app_key = decrypt(account.kis_app_key)
        app_secret = decrypt(account.kis_app_secret)
        is_mock = account.is_mock_mode
        account_id_str = str(account.id)
        user_id_str = str(account.user_id)

        logger.info("kis_sync_start", account_no=mask_account_no(account_no), is_mock=is_mock)

        last_token: str | None = None

        async def _get_token(force_refresh: bool) -> str:
            nonlocal last_token
            last_token = await get_access_token(
                app_key,
                app_secret,
                is_mock=is_mock,
                cache=cache,
                db=db,
                user_id=user_id_str,
                account_id=account_id_str,
                force_refresh=force_refresh,
            )
            return last_token

        async def _fetch(access_token: str) -> tuple[dict, dict]:
            return await asyncio.gather(
                get_domestic_balance(
                    app_key,
                    app_secret,
                    access_token,
                    account_no,
                    is_mock=is_mock,
                ),
                fetch_overseas_cached(
                    lambda: get_overseas_balance(app_key, app_secret, access_token, account_no, is_mock=is_mock),
                    account.id,
                    cache,
                    token_expired_exc=KisTokenExpiredError,
                    broker_name="KIS",
                ),
            )

        try:
            # 키움/토스와 동일한 전체 동기화 상한 — 해외 3거래소 순차 조회 + 토큰 재발급까지 겹치면
            # 요청이 무기한 늘어질 수 있다.
            domestic, overseas = await asyncio.wait_for(
                with_token_refresh(
                    _fetch,
                    _get_token,
                    KisTokenExpiredError,
                    on_expired=lambda: logger.warning(
                        "kis_token_expired_refreshing", account_no=mask_account_no(account_no)
                    ),
                ),
                timeout=SYNC_TIMEOUT_SECONDS,
            )
        except TimeoutError as e:
            logger.error("kis_sync_timeout", account_no=mask_account_no(account_no))
            raise ProviderNetworkError(
                f"KIS API 응답 시간 초과 (약 {int(SYNC_TIMEOUT_SECONDS)}초). 잠시 후 다시 시도하세요."
            ) from e
        except KisApiError as e:
            raise ProviderApiError(
                f"KIS 계좌 조회 실패: {e.msg} (rt_cd={e.rt_cd}). 계좌 유형 또는 API 권한 오류."
            ) from e
        except MaxRetriesExceededError as e:
            raise ProviderApiError("KIS API 속도 제한 초과. 잠시 후 다시 시도하세요.", http_status=429) from e
        except BalancePaginationError as e:
            # 키움은 RuntimeError 일반 분기로 같은 502를 낸다 — 매핑이 없으면 전역 500 "서버 오류"로 떨어진다
            raise ProviderApiError(str(e), http_status=502) from e
        except httpx.HTTPStatusError as e:
            raise map_http_status_error(e, broker_name="KIS", message_key="msg1") from e
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise map_network_error("KIS") from e

        if last_token is None:
            raise RuntimeError("last_token이 설정되지 않음: _get_token이 호출되지 않았습니다.")
        # 해외 시세(HHDFS00000300)의 output.rate는 등락률(%)이지 환율이 아니다 — 키움·토스와 같은 공용 환율을 쓴다
        usd_krw_rate = await sync_usd_krw_rate(
            cache, needs_usd=bool(overseas["positions"] or overseas.get("deposit_usd") or account.deposit_usd)
        )

        overseas_positions = await enrich_overseas_positions(overseas["positions"], cache)
        result = combine_domestic_overseas(domestic, overseas, overseas_positions, usd_krw_rate, "KIS_API")
        logger.info("kis_sync_done", account_id=str(account.id), total_krw=result.total_value_krw)
        return result

    async def fetch_cash_events(
        self,
        account: AssetAccount,
        db: AsyncSession,
        cache: CacheStore | None,
        start: date,
        end: date,
    ) -> list[BrokerCashEvent]:
        """국내 배당·분배금만(기간별계좌권리현황조회, plans/203 배치 D). KIS엔 입출금·해외 배당 계좌 조회가 없다."""
        from app.constants import uses_mock_trading
        from app.kis.rights import get_dividend_rows

        if uses_mock_trading(account):
            return []
        if not account.kis_app_key or not account.kis_app_secret or not account.kis_account_no:
            raise ProviderCredentialError("KIS 자격증명 또는 계좌번호가 설정되지 않았습니다.")
        if cache is None:
            raise ProviderApiError("캐시 연결이 필요합니다.")
        account_no: str = account.kis_account_no
        app_key = decrypt(account.kis_app_key)
        app_secret = decrypt(account.kis_app_secret)

        async def _get_token(force_refresh: bool) -> str:
            return await get_access_token(
                app_key,
                app_secret,
                is_mock=False,
                cache=cache,
                db=db,
                user_id=str(account.user_id),
                account_id=str(account.id),
                force_refresh=force_refresh,
            )

        try:
            rows = await with_token_refresh(
                lambda token: get_dividend_rows(app_key, app_secret, token, account_no, start, end),
                _get_token,
                KisTokenExpiredError,
            )
        except KisApiError as e:
            raise ProviderApiError(f"KIS 권리현황 조회 실패: {e.msg} (rt_cd={e.rt_cd})") from e
        except MaxRetriesExceededError as e:
            raise ProviderApiError("KIS API 속도 제한 초과. 잠시 후 다시 시도하세요.", http_status=429) from e
        except BalancePaginationError as e:
            raise ProviderApiError(str(e), http_status=502) from e
        except httpx.HTTPStatusError as e:
            raise map_http_status_error(e, broker_name="KIS", message_key="msg1") from e
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise map_network_error("KIS") from e
        return [
            BrokerCashEvent(
                kind="DIVIDEND",
                day=r.day,
                amount=r.amount,
                currency="KRW",
                broker_key=r.broker_key,
                ticker=r.ticker,
                ticker_name=r.ticker_name,
            )
            for r in rows
        ]
