# 메리츠증권 Open API 상수 (https://openapi.imeritz.com, 2026-10-26 출시)
#
# - 모의투자 도메인 없음 — 단일 운영 도메인.
# - 앱키 하나가 계좌 하나에 묶인다 — 요청에 계좌번호를 보내지 않는다.
# - 오류는 종류와 상관없이 HTTP 500 + 본문 `rsp_cd`/`rsp_msg`로 온다. 성공 코드도 API마다 다르다
#   (시세 0000, 계좌조회 5766, 연속 있음 5762, 주문 접수 0001) — HTTP 200이면 성공으로 본다.
# - 모든 요청에 `mac_address` 헤더가 필수(누락 시 IGW50024). 값은 검증하지 않는다(plans/166 배치 0 실측).

import re

MERITZ_BASE_URL = "https://openapi.imeritz.com:9443"

MERITZ_TOKEN_PATH = "/oauth2/token"  # nosec B105 — API 경로, 비밀번호 아님
MERITZ_DEPOSIT_PATH = "/accounts/v1/me/deposit"
MERITZ_HOLDINGS_PATH = "/accounts/v1/me/holdings"
MERITZ_OVERSEAS_HOLDINGS_PATH = "/accounts/v1/me/overseas/holdings"
MERITZ_OVERSEAS_CURRENCIES_PATH = "/accounts/v1/me/overseas/currencies"

# 주문(plans/166 배치 B) — 뒤에 /buy·/sell·/cancel을 붙인다
MERITZ_DOMESTIC_ORDER_PATH = "/trading/v1/orders"
MERITZ_OVERSEAS_ORDER_PATH = "/trading/v1/overseas/orders"
MERITZ_OVERSEAS_HISTORY_PATH = "/trading/v1/overseas/orders/history"
MERITZ_OVERSEAS_ESTIMATE_PATH = "/trading/v1/overseas/orders/estimate"
MERITZ_ORDER_ACCEPTED_CODE = "0001"
# 주문이 접수되지 않은 것이 확실한 오류 코드 — 숫자 4자리 업무 코드, IGW* 입력 검증, 권한·앱키 오류.
# 그 밖(EGW00002 서버측 오류, 문서에 없는 EGW*, 손상된 코드)은 접수 여부를 모르는 것으로 본다(plans/167 A2)
MERITZ_ORDER_REJECTED_CODE = re.compile(r"\d{4}|IGW\d{5}|EGW00103|EGW00202")
MERITZ_DOMESTIC_EXCHANGE_KRX = "01"

MERITZ_TOKEN_CACHE_KEY = "meritz_token:account:{account_id}"  # nosec B105 — 캐시 키 템플릿

# 토큰 만료(EGW00123)·무효(EGW00121) — 재발급 후 1회 재시도
MERITZ_TOKEN_ERROR_CODES = frozenset({"EGW00121", "EGW00123"})

# 연속조회: 응답 tr_cont "1"과 rsp_cd 5762가 함께 다음 페이지를 알린다(요청에 tr_cont=1 + tr_cont_key).
# 보유종목 30건/페이지
MERITZ_MORE_PAGES_CODE = "5762"
MERITZ_MAX_PAGES = 20

# 통합 보유종목 응답에서 해외 행 표식 — 해외는 전용 API(통화·거래소 정보 포함)로 따로 읽는다
OVERSEAS_ROW_FLAG = "J"

# 해외 거래소 벤더 코드 → 시장 (미국만 — 그 외 시장은 동기화에서 제외하고 경고 로그).
# 메리츠는 NYSE Arca ETF(VOO·SCHD 등)를 AMEX(0066)로 준다(실측). 다른 계좌는 Yahoo 판정으로 NYSE라
# 그대로 저장하면 "{ticker}-{market}" 매칭 키가 갈린다 — AMEX는 "US" 센티널로 두고 Yahoo 보강에 맡긴다.
OVERSEAS_EXCHANGE_MARKETS: dict[str, str] = {"0537": "NASDAQ", "0321": "NYSE", "0066": "US"}

# 주문용 시장 → 벤더 코드. Arca ETF는 앱에 NYSE로 저장돼 있어 AMEX 보정 뒤에 쓴다(`_meritz_order_executor`)
OVERSEAS_ORDER_VENDORS: dict[str, str] = {"NASDAQ": "0537", "NYSE": "0321", "AMEX": "0066"}
