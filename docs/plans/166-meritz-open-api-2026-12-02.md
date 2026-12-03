# 계획 166 — 메리츠증권 Open API 연동 (2026-12-02)

## Context
메리츠증권이 2026-10-26 Open API를 정식 출시했다. 베타는 10-12~10-25였다.
- REST `https://openapi.imeritz.com:9443`, WebSocket `wss://openapi.imeritz.com:29443/websocket`
- 이용료 없음, 개인 실계좌 전용, 모의투자 없음
- 공식 자료: 포털 `https://openapi.imeritz.com`(명세 JSON `/api-spec/download/json`), GitHub `meritz-securities/open-api-studio`(CLI·예제)

Growlio는 KIS·키움(조회+주문), 토스(조회 전용)를 지원한다. 메리츠를 네 번째 증권사로 붙인다.

**사용자 결정(2026-12-02)**
- 단계 분리: 배치 A(조회 전용) PR → 배치 B(주문 실행) PR. 계획서는 이것 하나.
- 계좌번호는 키움처럼 등록 시 필수(2026-12-02 변경 — 처음엔 선택 입력). API가 앱키에 계좌를 묶어 계좌번호 파라미터가 없으므로 표시·구분용으로만 쓴다.

## 메리츠 API 사실 (명세 기준, [미확인]은 배치 0에서 실측)

**인증**
- `POST /oauth2/token`, form-urlencoded: `grant_type=client_credentials`, `client_id`(App Key), `client_secret`(App Secret), `scope=login`.
- 응답 `access_token`, `expires_in`(초, 명세 예시 604800=7일), `token_type=Bearer`.
- 폐기 `POST /oauth2/revoke`.
- 오류 코드: 만료 `EGW00123`, 무효 `EGW00121`, 잘못된 client_id `EGW00103`.
- App Secret은 포털 발급 화면에서만 확인된다. 약정 해지 시 키 자동 폐기.
- [미확인] 재발급 횟수 제한, IP 화이트리스트.

**공통**
- 헤더: `authorization: Bearer …`, `mac_address`(12자리, **없으면 거부**), `content-type: application/json; charset=utf-8`.
- 조회는 GET+쿼리, 주문은 POST+JSON. `tr_id` 헤더 없음 — 경로로 구분한다.
- 응답: `data`, `rsp_cd`, `rsp_msg`, `rsp_sub_msg`, `tr_cont`, `tr_cont_key`.
- **오류는 종류와 상관없이 HTTP 500**이다. 판정은 본문 `rsp_cd`로 한다.
- **성공 코드가 API마다 다르다**: 시세 `0000`, 계좌조회 완료 `5766`, 연속 있음 `5762`, 자료 없음 `5820`/`5822`(data가 올 수도 있음), 주문 접수 `0001`, 예약주문 `5620`.
- 연속조회: 쿼리 `tr_cont=1`+직전 `tr_cont_key`(공백 포함 — 자르지 말고 URL 인코딩). 응답 `tr_cont` "1"=다음 있음, "0"=마지막. 보유종목 30건/페이지.
- [미확인] 초당 호출 제한 수치, rate-limit 응답 코드. 포털은 "과부하 시 유량 제어·주문 거부"만 언급.

**조회**
- 예수금 `GET /accounts/v1/me/deposit`: `tfam`(예수금), `oder_able_cash_amt`(주문가능 현금), `drng_able_amt`, `oder_able_intg_amt`.
- 자산평가 `GET /accounts/v1/me/valuation`.
- 보유종목 `GET /accounts/v1/me/holdings`(쿼리 `nthn_rmnd_incu_yn`): `iscd`(A+6), `isnm`, `rmnd_qty`, `byng_unpr`, `psnt_prc`, `vltn_amt`, `byng_amt`, `pros_trgt_cls_code`(1=국내, **J=해외 행도 섞여 옴**).
- 해외 보유 `GET /accounts/v1/me/overseas/holdings`, 외화잔고 `GET /accounts/v1/me/overseas/currencies`. [미확인] 필드.
- 해외 주문가능금액 `GET /trading/v1/overseas/orders/estimate?intg_marg_iqry_yn=Y|N`: 통화별 배열 `crcd`, `stnd_deps_camt`(외화예수금), `exrt`, `oder_crnc_oder_able_camt`.
- 국내 현재가 `GET /market/v1/prices`. 해외 현재가 `/market/v1/overseas/prices`는 [미확인].

**주문 (배치 B)**
- 국내 `POST /trading/v1/orders/{buy,sell,modify,cancel}`
  - 필드 `iscd`(A005930), `odqt`, `oder_unpr`, `oder_cls_code`(01 지정가, 05 시장가 — 단가 0), `oder_cond_cls_code`, `exch_kind_code`, `orgl_oder_no`(신규 "0"), `whol_rctf_cncl_yn`, `warn_cnfr_yn`. 숫자도 문자열로 보낸다.
  - **`exch_kind_code`는 주문내역 응답에 없다** → 취소하려면 주문 시 저장해야 한다.
- 해외 `POST /trading/v1/overseas/orders/{buy,sell,modify,cancel}`
  - 필드 `ovrs_stck_symb_iscd`, `ovrs_exch_vndr_idno`(NYSE 0321, NASDAQ 0537, AMEX 0066), `oder_cls_code`, `odqt`(정수), `ovrs_stck_oder_prc`(현지 통화, 소수 4자리까지 — 초과 시 `IGW50002`).
  - 취소 필수: `oder_date`, `orgl_oder_no`, `oder_cls_code`, `odqt`.
- 응답 `data.oder_no`. **`warn_cls_code≠0`이면 접수되지 않은 것**(1 경고, 2 보류, 3 미국 PTP 과세 확인).
- 미체결: 국내 `GET /trading/v1/orders/history`(`oder_date`, `cntg_cls_code=2`), 해외 `GET /trading/v1/overseas/orders/today`(`cntg_cls_code=2`).
- [미확인] 원화 해외주문, 소수점 주문.

**계좌·신청 조건**
- 메리츠 비대면 계좌 필요. 주식 증거금 미징수 계좌, 선물옵션 사후 증거금 계좌는 신청 불가.
- 국내 주식 계좌는 거래소에 알고리즘 계좌로 등록된다.
- [미확인] ISA·연금 계좌 지원.

## 배치 0 — 실계좌 탐침 (구현 전)
커밋하지 않는 읽기 전용 스크립트를 사용자가 자기 키로 실행한다(토큰 발급 POST 외에는 GET만). 확인할 것:
1. 임의 고정 `mac_address` 값이 통과하는지. Render 서버에는 의미 있는 MAC이 없다. 헤더 누락 시 응답 코드도 기록.
2. 서버 IP 등록 요구 여부(토스처럼 403/edge-blocked인지).
3. `expires_in` 실제값.
4. holdings의 `J` 행과 overseas/holdings의 중복 여부, 해외 평단가 통화, 소수점 수량, overseas/currencies 필드.
5. 짧은 간격 연속 호출 시 rate-limit 응답 코드.

결과에 따라 배치 A의 파싱·설정 기본값을 확정하고 이 절에 기록한다.

**실측 결과(2026-12-02, 사용자 실계좌 — 국내 보유 0, 미국 ETF 3종목)**
- 토큰: `expires_in=43200`(12시간, 명세 예시 7일과 다름) + `expires_date`. 유효기간 안에 재발급하면 **같은 토큰**이 오고 옛 토큰도 유효. 잘못된 토큰은 HTTP 500 `EGW00121`.
- `mac_address`: 아무 값이나 통과("ABC"도). 누락 시 HTTP 500 `IGW50024` → 고정 더미값 `settings.meritz_mac_address`.
- IP 등록: 로컬 IP에서 등록 없이 조회됨 — 토스 같은 IP 관리 단계 없음(Render IP는 배포 후 확인).
- rate limit: 간격 없는 연속 호출(~15/s)은 HTTP 500 `EGW00200`("초당 거래건수를 초과"), 4/s는 무오류 → `meritz_rate_per_second=3.0`, `_is_rate_limit_body`에 `EGW00200`.
- 오류 응답 Content-Type에 charset이 없지만 본문은 UTF-8.
- 통합 보유종목(`/accounts/v1/me/holdings`)의 해외 행: `iscd="QQQ.OQ"`, `pros_trgt_cls_code="J"`, 단가는 USD·금액은 KRW → **버리고** 해외 전용 API 사용(중복 확인).
- 해외 보유(`/overseas/holdings`): `ovrs_stck_symb_iscd`, `ovrs_exch_vndr_idno`, `crcd`, `rmnd_dqty`(소수 문자열), `avrg_unpr`, `psnt_prc`, `frcr_vltn_amt`. **VOO·SCHD(NYSE Arca)를 AMEX(0066)로 준다** → AMEX는 `"US"` 센티널로 Yahoo 보강(다른 계좌는 NYSE로 저장돼 매칭 키가 갈림).
- 예수금: `tfam=0`인데 `d2_aft_tfam`이 실제 → `deposit_krw=d2_aft_tfam`(D+2 규칙), `orderable_krw=oder_able_cash_amt`.
- 달러: `/overseas/currencies` USD `frcr_amt=1,339` vs `estm_frcr_amt=20,975`. 자산평가 `aset_vltn_amt` = 원화 예수금 + 해외 평가 + `frcr_tfam`(=20,975×환율)로 맞는 쪽이 `estm_frcr_amt` → `deposit_usd=estm_frcr_amt`(없으면 `frcr_amt`). 메리츠 앱의 달러 예수금도 $20,975로 사용자 확인(2026-12-02).
- 해외 현재가 `/market/v1/overseas/prices`는 파라미터 미확인(`IGW50025`/`IGW50004`) — 시세는 기존 `fetch_prices_batch`를 쓰므로 배치 A 범위 밖.

## 배치 A — 조회 전용 연동 (PR 1)
토스 도입 커밋 `b8a3d371`의 범위를 본뜬다.

**백엔드**
- `app/enums.py`: `AssetType.STOCK_MERITZ`, `DataSource.MERITZ_API`. String 컬럼이라 enum 마이그레이션은 필요 없다.
- `app/constants.py`: `POSITION_STOCK_ASSET_TYPES`·`BROKER_API_ASSET_TYPES`·`BROKER_API_DATA_SOURCES`에 추가. `ORDER_EXECUTABLE_ASSET_TYPES`에는 넣지 않는다.
- 모델·마이그레이션 `mr1`
  - `AssetAccount`: `meritz_account_no`(nullable), `meritz_app_key`, `meritz_app_secret`(String(512), `credential_service.encrypt`).
  - `MeritzToken`(`meritz_tokens`, account_id unique — `TossToken` 형태).
  - 선례 `f0551a2b3c4d_add_toss_securities_support.py`. 버전 테이블은 `growlio_alembic_version`. **운영 DB에는 코드 배포 전에 수동 적용.**
- 신규 `app/meritz/`
  - `constants.py`: 베이스 URL, 성공 코드 집합, 토큰 오류 코드.
  - `client.py`: `meritz_request`. `broker_request` 위에서 `mac_address` 헤더를 붙이고, **HTTP 500을 5xx 재시도 대상으로 보지 않고 본문 `rsp_cd`로 해석**한다. `MeritzApiError`/`MeritzTokenExpiredError`, 모듈 `_semaphore`+`AsyncRateLimiter`.
  - `auth.py`: `get_access_token`, `verify_credentials`.
  - `balance.py`: 보유종목 연속조회(상한 도달 시 부분 목록 대신 raise — 부분 목록이면 나머지가 "매도됨"이 된다), 국내/해외 분리와 중복 제거, `deposit_krw`=예수금, `deposit_usd`=외화잔고(실패 시 None → 기존값 유지).
- 신규 `app/providers/meritz_provider.py`: `BrokerProvider.sync`. `_token_cache.get_or_fetch_token`/`store_token`, `_retry.with_token_refresh`, `base.raw_to_position`/`combine_domestic_overseas`, `_error_mapping`을 재사용한다.
- 등록 지점
  - `services/accounts/asset_service.py` `_PROVIDERS`/`_CIRCUITS`, `utils/circuit_breaker.py` `meritz_circuit`
  - `services/accounts/asset_credential_service.py` `BROKER_CREDENTIAL_SPECS`
  - `api/v1/assets.py` `verify-meritz-credentials` 라우트, 자격증명 삭제 루프
  - `services/rebalancing/broker_balance_service.py` 실시간 잔고 분기
  - `providers/http_client._is_rate_limit_body`(배치 0에서 확인한 코드), `core/logging.public_error_message`
  - `api/v1/auth.py` 탈퇴 시 토큰 캐시 키
  - `core/config.py`(`meritz_rate_per_second` 보수적 1.0, `meritz_semaphore_limit`, `meritz_mac_address`)와 `render.yaml` env
  - 라벨 dict: `services/portfolio/portfolio_service.py`, `portfolio_history_service.py`, `services/notifications/email_templates/reports.py`
  - `services/tax/tax_service.py` `is_paper_account`가 메리츠를 실계좌로 보는지 확인
- 주문 경로의 "키움 아니면 KIS" else 분기는 건드리지 않는다. 메리츠는 `ORDER_EXECUTABLE_ASSET_TYPES` 밖이라 그 경로에 들어가지 않는다.

**프론트엔드**
- `constants/brokerCredentials.ts`: `MERITZ_API`(계좌번호·App Key·App Secret 필수 — 키움과 같은 폼).
- `constants/index.ts`: 라벨 "주식 (메리츠)"/"메리츠", `STOCK_TYPES`·`BROKER_BALANCE_ASSET_TYPES`·`SYNCABLE_DATA_SOURCES`.
- `components/assets/StockAccountModal.tsx`: 옵션, `sourceToAssetType`, 검증 분기, `has_own_*`.
- 검증 훅: `createCredentialVerify` 팩토리, `useBrokerCredentialVerify.ts`.
- `api/assets.ts`(`CredentialBroker`, verify 함수, 필드), `schemas/assets.ts`.
- `CredentialDisconnectButton.tsx`, `dashboard/AllocationHistoryChart.tsx` 색상, `StockAccountCard.tsx` 계좌번호(없으면 생략).
- `BrokerCredentialFields.tsx`: 메리츠 안내(포털 신청, App Secret은 발급 화면에서만 보임, 모의투자 없음, 배치 0 결과에 따라 IP 등록 안내).

**테스트**
- `tests/test_meritz_{client,auth,balance,provider}.py`: 토스 테스트 패턴(`patch`+`AsyncMock`), 요청 모양은 `pytest_httpx`.
- 케이스: HTTP 500+`rsp_cd` 판정, 성공 코드 다양성, 토큰 만료 재발급, 연속조회, 상한 raise, J 행 중복 제거.
- `conftest.make_account`에 `meritz_*`. `test_assets_api*`·`test_broker_balance_service`·`test_token_encryption` 확장.
- 프론트 `components.stockAccountModal.credentials.test.tsx`, `api.assets.test.ts`, `utils/__tests__/accounts.test.ts`.

**문서**: `backend/CLAUDE.md`(목록과 `meritz/` 함정 — HTTP 500 오류, 성공 코드 다양, mac_address, 모의 없음), `frontend/CLAUDE.md` 목록.

## 배치 B — 주문 실행 (PR 2, 배치 A 머지 후)
- 신규 `app/meritz/order.py`: 국내/해외 매수·매도·취소, 미체결 조회.
  - 주문은 `retry_on_request_error=False`.
  - `warn_cls_code≠0`은 `BrokerOrderRejectedError`. 경고 자동 재확인(`warn_cnfr_yn=Y`)은 하지 않는다.
  - 거래소 벤더코드 매핑은 `meritz/constants.py`.
- 신규 `services/rebalancing/_meritz_order_executor.py`: `_broker_order_flow.BrokerOrderOps`를 채운다(KIS·키움 executor 패턴). 해외 매수 자금은 overseas estimate 외화예수금 기준, 정수 수량.
- 취소용 `exch_kind_code` 저장: 기존 주문 기록 모델 컬럼(`order_org_no` 류) 재사용 가능 여부를 보고, 안 되면 마이그레이션 `mr2`.
- **"키움 아니면 KIS" else 분기를 명시 분기로 바꾸고 메리츠 추가**
  - `execution_service.py`: `load_executable_account`, `_execute_account_group`
  - `order_cancel_service.py`: `_get_broker_token`, `_request_broker_cancel`
  - `order_cancel_rules.py`, `usd_buying_power.py`
  - `services/tax/overseas_realized_service.py` `_unsupported_reason`(메리츠는 미지원 사유)
- `ORDER_EXECUTABLE_ASSET_TYPES`(백엔드·프론트)에 추가. "KIS/키움만" 문구 갱신: `AlertModeSection`, `AlertQuickDcaSection`, `NoTradableAccountNotice`, `RebalancingConfirmStep`, `RebalancingTable`, `SettingsPage`, `TaxPlannerSection`, `StockPositionsModal`.
- 테스트: `test_meritz_order_executor.py`, `test_broker_order_requests.py`에 메리츠 요청 모양, 취소·미체결·경고 거부.
- 실계좌 검증: 사용자가 1주 지정가 국내·해외 주문 → 미체결 취소를 직접 확인한 뒤 AUTO를 켠다.

### 배치 B 구현 결과(2026-12-03)
위 배치 B 초안과 다르면 이 절이 맞다. 공식 명세(2026-12-03 생성본)와 `open-api-studio` 정정표를 다시 확인했다.

**사용자 결정**
- 수동 실행·취소만 먼저 연다. 자동 실행은 실계좌 검증 뒤 배치 C에서 연다.
- 해외 매수는 달러만 쓴다(부족하면 SKIPPED). 통합증거금은 쓰지 않는다.

**초안과 달라진 점**
- `mr2`는 없다. 국내는 `exch_kind_code="01"`(KRX) 고정, 해외 취소의 주문일자·잔량은 `overseas/orders/history`에서 얻는다(`ncnt_odqt`는 믿지 않고 주문-체결로 계산).
- `AUTO_EXECUTABLE_ASSET_TYPES`(KIS·키움)를 새로 뒀다. `ORDER_EXECUTABLE_ASSET_TYPES`만 넓히면 이미 켜 둔 AUTO가 배포 즉시 메리츠 보유분을 팔 수 있다(`order_builder._build_sell_orders`).
- `EGW00002`(서버측 오류)는 확정 거부가 아니라 "접수 여부 불명"으로 처리한다.
- Arca ETF는 앱에 NYSE로 저장되지만 메리츠 주문은 AMEX(0066)다 — 잔고의 `exchange_vendor` 우선, 없으면 `resolve_kis_overseas_market`.
- 주문·취소 전에 조회 1회로 토큰을 확인한다(`get_checked_meritz_token`).

**[미확인] — 머지 전 실계좌 조회(GET만)로 확인**
1. `overseas/orders/estimate`의 `oder_crnc_oder_able_camt`(N 기준)가 결제 전 매도 대금을 이미 포함하는지. 포함이면 `meritz_ops`의 `pending_sell_usd` 가산을 뺀다(지금은 더한다 — 과대면 증권사가 거부한다).
2. `overseas/orders/history`의 `oder_date`가 KST인지 현지일인지(지금은 ±1일 조회라 어느 쪽이든 동작).

**실측(2026-12-03, 사용자 실계좌 조회)**
- USD `stnd_deps_camt=23,315.65`, `stnd_evdn_camt=1,339.10`, `oder_crnc_oder_able_camt=21,976.55`(=예수금-증거금, `estm_frcr_amt`와 같은 값), `camt=0`. 통합증거금 Y·N 응답이 같다.
- 조회 시점에 `camt`가 0이라 **1번(결제 전 매도 대금 포함 여부)은 판정하지 못했다.** 가산을 유지한다 — 과대면 증권사가 거부할 뿐이고, 빼면 매도→매수가 거짓 SKIPPED될 수 있다. 해외 매도 직후 같은 조회로 확정한다.
- 2번: `oder_date`는 **미국 현지일**(KST 10-02 02:10 주문이 20261001). 취소 조회·폴백 날짜를 미국 동부일로 바꿨다(배치 C).
- Arca ETF 접미사는 `.AX`(SCHD.AX·VOO.AX).

## 배치 C — 자동 실행 개방 (2026-12-03 구현, 사용자가 1주 시험 확인)
- 검증(사용자, 장중): 체결되지 않을 낮은 지정가로 미국 ETF 1주 매수 → 앱에서 취소 → 메리츠 앱에서 확인. Arca ETF(SCHD 등) 1건 포함, 국내 1주도 같은 방식.
- `AUTO_EXECUTABLE_ASSET_TYPES`(백엔드·프론트)에 `STOCK_MERITZ` 추가, "메리츠는 수동 주문만" 문구 정리(`AlertModeSection`·`NoTradableAccountNotice`·`AlertQuickDcaSection`·`rebalancing_alerts` 422).

## 범위 밖 (이관)
- 통합증거금(원화로 해외 매수), 소수점 주문, 환전 API, 해외 실현손익 자동 집계(`/accounts/v1/me/overseas/profit-loss` — 거래소 코드 체계가 주문과 다름)
- 거래내역 API(`/accounts/v1/me/transactions`)로 입금·실현손익 자동 집계
- 예약주문, 원화 해외주문(명세 미확인), 실시간 WebSocket

## 검증
- 배치마다 CI 기준: `make lint`, `make typecheck`, `make test-backend-cov`, `make test-frontend`(Windows는 루트 CLAUDE.md의 직접 명령), 로컬 DB로 `uv run alembic check`.
- 배치 A 실동작: 메리츠 계좌 추가 → 자격증명 검증 → 동기화 → 홈·투자현황에 보유종목·예수금 반영, 리밸런싱 탭 실시간 잔고 표시, 메리츠 계좌가 주문 대상에서 빠지는지.
- 운영 반영: 코드 배포 전에 `mr1`(배치 B에 `mr2`가 생기면 그것도)을 공유 Supabase에 수동 적용.
