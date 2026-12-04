"""브로커 계좌(KIS/키움/토스/메리츠) 실시간 잔고 조회 — api/v1/rebalancing.py의 broker-balance 엔드포인트 전용 헬퍼.

네 브로커 모두 이 헬퍼에 도달한다(엔드포인트 게이트·`active_broker_accounts_stmt()`·프론트
필터가 STOCK_TOSS 포함). 단 **주문 실행**은 별개다 — 토스 Open API에 주문 클라이언트가
없어 `execution_service.py`/`order_builder.py`는 KIS/키움/메리츠만 통과시킨다(토스는 진단·잔고까지만).
"""

from __future__ import annotations

import structlog

from app.constants import uses_mock_trading
from app.core.database import AsyncSessionLocal
from app.kis.auth import get_access_token
from app.kis.balance import get_orderable_cash
from app.models.asset import AssetAccount
from app.providers.base import BrokerProvider
from app.providers.kis_provider import KISProvider
from app.providers.kiwoom_provider import KiwoomProvider
from app.providers.meritz_provider import MeritzProvider
from app.providers.toss_provider import TossProvider
from app.schemas.rebalancing import KisBalancePosition, KisBalanceResponse
from app.services.accounts.broker_api_gate import BROKER_QUERY_PAUSED_MESSAGE, ensure_broker_api_available
from app.services.accounts.credential_service import decrypt_kis_credentials

logger = structlog.get_logger()


async def fetch_broker_balance(
    account: AssetAccount,
    cache,
) -> KisBalanceResponse:
    """브로커 계좌(KIS/키움/토스/메리츠) 실시간 잔고를 조회해 KisBalanceResponse로 반환한다.

    실제 조회는 BrokerProvider(KISProvider 등)에 위임한다 — 자격증명 검증,
    토큰 갱신-재시도, 원화 포지션 변환은 sync_account()가 쓰는 것과 동일한 provider
    경로를 공유한다. 실패 시 SyncError 계층 예외(ProviderCredentialError 등)가 그대로
    전파되며 main.py 전역 핸들러가 HTTP 응답으로 변환한다.

    호출자의 요청 스코프 세션이 아닌 별도의 짧게 스코프된 세션을 사용한다 — 브로커 HTTP 호출
    동안 요청의 DB 커넥션 풀 슬롯을 오래 붙잡지 않기 위함. account는 여기서 변경/커밋되지
    않으므로 db.merge() 없이 그대로 전달해도 안전하다.
    """
    ensure_broker_api_available(account, BROKER_QUERY_PAUSED_MESSAGE)
    if account.asset_type == "STOCK_KIS":
        provider: BrokerProvider = KISProvider()
    elif account.asset_type == "STOCK_KIWOOM":
        provider = KiwoomProvider()
    elif account.asset_type == "STOCK_TOSS":
        provider = TossProvider()
    elif account.asset_type == "STOCK_MERITZ":
        provider = MeritzProvider()
    else:
        raise ValueError(f"지원하지 않는 계좌 유형: {account.asset_type}")

    async with AsyncSessionLocal() as db:
        result = await provider.sync(account, db, cache)

        orderable_krw: float | None = None
        if account.asset_type == "STOCK_TOSS":
            # 토스는 sync 시 deposit_krw에 cashBuyingPower(주문가능 현금)를 그대로 담는다.
            orderable_krw = result.deposit_krw
        elif account.asset_type in ("STOCK_KIWOOM", "STOCK_MERITZ"):
            # 키움은 kt00001의 100stk_ord_alow_amt, 메리츠는 deposit의 oder_able_cash_amt(주문가능 현금)를 채운다.
            orderable_krw = result.orderable_krw
        if (
            account.asset_type == "STOCK_KIS"
            and account.kis_app_key
            and account.kis_app_secret
            and account.kis_account_no
        ):
            try:
                creds = decrypt_kis_credentials(account)
                if creds is None:
                    raise ValueError("KIS credentials are not configured for this account")
                app_key, app_secret = creds
                access_token = await get_access_token(
                    app_key,
                    app_secret,
                    is_mock=account.is_mock_mode,
                    cache=cache,
                    db=db,
                    user_id=str(account.user_id),
                    account_id=str(account.id),
                )
                orderable_krw = await get_orderable_cash(
                    app_key, app_secret, access_token, account.kis_account_no, is_mock=account.is_mock_mode
                )
            except Exception as e:
                logger.warning("orderable_cash_fetch_failed", account_id=str(account.id), error=str(e))

    positions = [
        KisBalancePosition(
            ticker=p.ticker,
            name=p.name,
            market=p.market,
            quantity=p.qty,
            avg_price=p.avg_price,
            current_price=p.current_price,
            value_krw=p.value_krw,
        )
        for p in result.positions
    ]
    return KisBalanceResponse(
        account_id=str(account.id),
        account_name=account.name,
        is_mock=uses_mock_trading(account),
        positions=positions,
        deposit_krw=result.deposit_krw,
        orderable_krw=orderable_krw,
        overseas_known=result.overseas_known,
        deposit_usd=result.deposit_foreign,
    )
