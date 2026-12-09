"""앱 전용 예외 클래스. 서비스 레이어에서 raise → main.py의 전역 핸들러가 HTTP 응답으로 변환."""

from __future__ import annotations


class AppError(Exception):
    """기본 앱 예외. status_code와 detail을 지정하면 전역 핸들러가 HTTP 응답으로 변환."""

    status_code: int = 500
    detail: str = "서버 오류가 발생했습니다."
    # 화면이 문구 대신 분기에 쓰는 기계용 코드 — 있으면 응답 본문에 `code`로 실린다(plans/212 A6)
    code: str | None = None

    def __init__(self, detail: str | None = None) -> None:
        self.detail = detail or self.__class__.detail
        super().__init__(self.detail)


class BadRequestError(AppError):
    status_code = 400
    detail = "잘못된 요청입니다."


class NotFoundError(AppError):
    status_code = 404
    detail = "대상을 찾을 수 없습니다."


class ConflictError(AppError):
    status_code = 409
    detail = "요청이 현재 상태와 충돌합니다."


class OrderAlreadyAcceptedError(ConflictError):
    """같은 멱등 키의 주문이 이미 처리됨 — 접수 여부를 알 수 없으니 화면은 키를 유지하고 이력 확인을 안내한다."""

    detail = "이미 접수된 주문입니다. 실행 이력에서 결과를 확인해주세요."
    code = "ORDER_ALREADY_ACCEPTED"


class UnprocessableError(AppError):
    status_code = 422
    detail = "처리할 수 없는 요청입니다."


class ExternalAPIError(AppError):
    status_code = 502
    detail = "외부 API 오류가 발생했습니다"


class ServiceUnavailableError(AppError):
    status_code = 503
    detail = "일시적으로 처리할 수 없습니다. 잠시 후 다시 시도해주세요."


class KisAuthError(ExternalAPIError):
    status_code = 401
    detail = "KIS 인증에 실패했습니다. 자격증명을 확인하세요"


class KiwoomAuthError(ExternalAPIError):
    status_code = 401
    detail = "키움 인증에 실패했습니다. 자격증명을 확인하세요"


# ── 증권사 동기화 오류 계층 ─────────────────────────────────────────────────────
# asset_service / BrokerProvider 구현체에서 raise → API 레이어에서 HTTPException 변환


class SyncError(Exception):
    """증권사 동기화 최상위 예외."""


class ProviderCredentialError(SyncError):
    """자격증명 누락 또는 불일치."""


class ProviderTokenError(SyncError):
    """토큰 만료/발급 실패."""


class ProviderApiError(SyncError):
    """증권사 API가 비정상 응답을 반환."""

    def __init__(self, detail: str, http_status: int = 400) -> None:
        self.detail = detail
        self.http_status = http_status
        super().__init__(detail)


class ProviderNetworkError(SyncError):
    """연결 실패 또는 타임아웃."""


class BrokerOrderRejectedError(RuntimeError):
    """증권사가 주문을 거부(rt_cd/return_code != 0) — 메시지는 증권사 사유라 사용자에게 그대로 보여 준다.

    RuntimeError 하위라 기존 호출부와 호환된다. 일반 RuntimeError는 원문을 노출하지 않으므로 거부 사유를
    잃지 않으려면 이 타입이어야 한다(`public_error_message`).
    """


class BalancePaginationError(RuntimeError):
    """잔고 연속조회가 페이지 상한을 넘거나 같은 연속키를 반복 — 부분 목록으로 동기화하지 않는다."""


class BalanceResponseError(BalancePaginationError):
    """잔고 응답을 신뢰할 수 없음(합계 누락·숫자 해석 불가) — 0으로 저장하면 보유종목이 지워져 동기화를 실패시킨다."""
