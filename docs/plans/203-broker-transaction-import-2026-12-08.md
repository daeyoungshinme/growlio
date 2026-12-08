# 계획203 — 증권사 입출금·배당 내역 자동 연동

## Context
지금은 증권 계좌의 입금·출금·배당을 사용자가 `transactions`에 직접 입력해야 한다. 브로커 동기화는 잔고·예수금·포지션만 가져온다. 빠뜨린 입력이 생기면 다음 값이 어긋난다.
- XIRR·연간 순입금·홈 "어제보다" 변동: 증권 계좌 입금이 변동에 섞인다(계획198 문서화 한계).
- 배당 실수령, 배당 목표 알림, 금융소득·ISA·연금 납입 집계.

동기화 때 증권사 거래내역 API로 이 내역을 자동으로 가져와 위 집계를 정확하게 만드는 것이 목표다.

### 증권사별 가능 여부(조사 결과)
| 증권사 | API | 입출금 | 배당 | 비고 |
|---|---|---|---|---|
| 토스 | `GET /api/v1/transactions` (`from`/`to` 결제일 기준, cursor) | ✅ `DEPOSIT`/`WITHDRAWAL` | ✅ `DIVIDEND`(`netAmount`=세후), `INTEREST` | 금액에 부호 없음. 취소는 `isCancellation=true`이고 원거래는 목록에서 빠진다. `exchangeRate` 제공 |
| 키움 국내 | `kt00015` 위탁종합거래내역 (`/api/dostk/acnt`, `tp=1` 입출금) | ✅ | ✅ `tp=1`에 배당·분배금·이자도 온다(적요 `rmrk_nm`으로 판별, 배치 B 실계좌 확인) | 로컬 서버 전용 |
| 키움 미국 | `ust21100` (`/api/us/acnt`, `tp=1` 입출금 — 배당 포함, `krw_repl_skip_yn` 필수) | ✅ | ✅ | 로컬 서버 전용 |
| 메리츠 | `/accounts/v1/me/transactions` (`from`·`to`, 페이지당 10건) | ✅ | ✅ 원화·달러, 세후 계산 가능 | 이자가 매일 와서 월별로 합친다(배치 C) |
| 한국투자 | 입출금 TR 없음. 국내 "기간별계좌권리현황조회"(`CTRGA011R`) | ❌ 수기 유지 | △ 국내 배당·분배금만(해외 배당 계좌 조회 없음, 배치 D) | 기간이 권리 기준일 기준 |

### 사용자 결정(2026-12-08)
- **계좌별 "연동 시작일" 이후 내역만 가져온다.** 그 전 기록은 지금 입력값 그대로 둔다.
- **동기화 때 바로 저장한다.** 확인 대기열은 두지 않는다. 화면에 "자동" 표시를 하고, 사용자가 지운 건은 다시 들어오지 않는다.
- 대상 증권사: 키움 → 메리츠 → KIS 배당. **토스는 이번에 제외**(2026-12-08 사용자 결정 — 명세는 위 표대로 가능하니 나중에 어댑터만 붙이면 된다).

## 설계

### 데이터(마이그레이션 `bx1_broker_transaction_import` — 공유 Supabase에 **코드 배포 전** 수동 적용)
- `transactions.source` `String(20)`, server_default `'MANUAL'`
  - 값: `MANUAL` / `BROKER`
  - nestlio 행은 기존 `external_ref` 접두사로 계속 판별한다.
  - 화면의 "자동" 배지와 중복 대조 대상 판별에 쓴다.
- `asset_accounts` 컬럼 3개
  - `tx_import_enabled` Boolean, 기본 False
  - `tx_import_since` Date: 연동 시작일. 켤 때 기본값은 KST 오늘
  - `tx_imported_at` DateTime: 마지막 성공 시각. 화면 표시용
- 새 테이블 `broker_transaction_imports`: 본 적 있는 증권사 거래를 기록하는 장부
  - 컬럼: `id`, `user_id`(CASCADE), `account_id`(CASCADE), `broker_key` String(64), `transaction_id`(FK SET NULL), `status`, `created_at`
  - `status` 값: `IMPORTED` / `MATCHED` / `DELETED`
  - `(account_id, broker_key)` unique
  - `broker_key`는 증권사 행의 안정 필드를 sha256한 값이다. 토스는 id가 없어 `type·settlementDate·transactionTime·currency·amount·symbol`을 쓴다. 키움은 `entra_remn`(예수금잔고)을 포함해 같은 날 같은 금액 두 건도 구분한다.
  - 사용자가 자동 행을 지우면 장부를 `DELETED`로 남겨 다시 들어오지 않게 한다. `transactions`에 소프트 삭제를 넣지 않는 이유는 모든 집계 쿼리를 고쳐야 하기 때문이다.
- 모델은 `app/models/`에 추가하고 `__table_args__`에 인덱스를 선언한다. `models/__init__.py` import도 추가한다.

### 공통 가져오기 서비스 `services/accounts/transaction_import_service.py`
1. 대상과 조회 기간
   - `tx_import_enabled`이고 활성이며 증권사 연동인 계좌만 대상이다.
   - 조회 기간: `max(tx_import_since, 오늘−10일)` ~ 오늘(KST).
   - 매번 10일을 겹쳐 다시 읽는다. 장부가 있어 같은 건이 두 번 들어가지 않고, 환율 조회에 실패해 건너뛴 행은 다음 날 다시 시도된다.
2. 증권사 어댑터가 공통 DTO `BrokerCashEvent`를 돌려준다.
   - 필드: `kind`(DEPOSIT/WITHDRAWAL/DIVIDEND/INTEREST), `date`, `amount`, `currency`, `fx_rate|None`, `ticker|None`, `ticker_name|None`, `broker_key`, `is_cancellation`
   - 매매·환전·수수료·증권 입출고는 어댑터에서 버린다.
3. 원화 환산(금액은 항상 KRW로 저장)
   - USD는 증권사가 준 환율을 먼저 쓰고, 없으면 `market_data/fx_history.fetch_usd_krw_on(date)`를 쓴다.
   - 둘 다 없으면 **저장하지 않고 건너뛴다**. fallback 1300으로 영구 기록을 만들지 않는다.
4. 중복 대조(연동 시작일 이후만)
   - 장부에 같은 `broker_key`가 이미 있으면 skip.
   - DIVIDEND는 기존 부분 유니크 `uq_div_account_ticker_date`를 그대로 쓴다. `ON CONFLICT DO NOTHING` 뒤 기존 행을 찾아 `MATCHED`로 연결한다.
   - DEPOSIT/WITHDRAWAL/INTEREST는 같은 계좌·같은 유형·같은 금액(±1원)이면서 날짜 ±3일인 비-BROKER 행 중 장부에 아직 연결되지 않은 것을 찾는다. 있으면 `MATCHED`, 없으면 새 행(`source=BROKER`)을 만든다. 이렇게 해서 nestlio가 넣은 입금과 사용자가 먼저 입력한 기록이 두 번 잡히지 않는다.
   - 배당 `ticker`는 `dividend/ticker_label.resolve_dividend_ticker`로 종목코드 체계를 맞춘다.
5. 취소 건(토스 `isCancellation`)
   - 같은 유형·금액·날짜의 `IMPORTED` 행을 찾아 transaction을 지우고 장부를 `DELETED`로 바꾼다.
   - 찾지 못하면 경고 로그만 남긴다.
6. 커밋과 캐시
   - 계좌 단위로 커밋하고 `tx_imported_at`을 갱신한다.
   - 캐시는 `api/v1/transactions.py`의 `_invalidate_tx_caches`가 지우는 키와 같게 지운다. 이 함수를 `utils/cache_invalidation.py`로 옮겨 라우터와 서비스가 같이 쓴다(서비스는 API 계층을 import하지 않는다).

### 호출 위치
- `asset_service.sync_account`가 동기화를 커밋한 **뒤** 별도 단계로 부른다.
  - 실패는 `report_handled_failure`로 Sentry에 남기고 삼킨다. 내역 가져오기 실패가 잔고 동기화를 실패로 만들면 안 된다.
  - 증권사 HTTP 호출 전에 읽기 트랜잭션을 끝낸다(`release_read_connection`, 계획124 풀 고갈 교훈).
- 정기 잡(18:00 전체·15:30)과 수동 동기화가 모두 이 경로를 탄다. 따라서 키움은 `broker_api_gate`가 이미 막는 운영에서는 돌지 않고, 로컬 서버(`SCHEDULER_SCOPE=broker`)에서만 돈다. 새 게이트는 필요 없다.
- 증권사 호출은 기존 요청 함수와 연속조회 헬퍼를 재사용한다.
  - 요청 함수: `toss_request` / `kiwoom_request` / `meritz_request` / `kis_request`
  - 연속조회 헬퍼: `kiwoom/balance.py:39`, `meritz/balance.py:57`
  - 연속조회가 상한에 닿으면 raise한다(부분 목록 금지 규칙과 동일).

### nestlio 반대 방향
- `POST /external/transactions`(`api/v1/external.py:269`)에서, 같은 계좌·유형·금액·±3일의 `BROKER` 행 중 nestlio에 아직 연결되지 않은 것이 있으면 새로 만들지 않는다.
  - 그 행의 `external_ref`를 nestlio 키로 채우고 `duplicate=True`를 돌려준다. 이렇게 해야 `/external/net-deposits`의 "nestlio가 아는 입금" 필터가 그대로 맞는다.
  - 증권사 계좌의 예수금 조정은 다음 동기화가 덮어쓰므로 지금 동작을 유지한다.

### API·프론트
- API
  - `PUT /assets/{id}`(또는 전용 `PATCH /assets/{id}/tx-import`)로 `tx_import_enabled`·`tx_import_since`를 설정한다. 소유권 검증은 `get_owned_account`.
  - 계좌 응답에 `tx_import_enabled`·`tx_import_since`·`tx_imported_at`·`tx_import_supported`를 추가한다. `tx_import_supported`는 증권사별 지원 여부이고, KIS는 배당만 지원하게 되면 `"DIVIDEND_ONLY"`로 준다.
  - `DELETE /transactions/{id}`: `BROKER` 행이면 장부를 `DELETED`로 남긴다.
- 프론트(`components/assets/`)
  - 계좌 수정 모달에 "입출금·배당 자동 가져오기" 토글과 시작일을 둔다. 마지막 가져온 시각을 표시하고, 키움은 "PC 서버가 켜져 있을 때만" 안내를 붙인다.
  - 거래 목록의 BROKER 행에 "자동" 배지를 단다.
  - 자동 연동 중인 계좌를 수기 입력 폼(`TransactionForm`·`TransactionModal`, 공용 `useTransactionFormState`)에서 고르면, 시작일 이후 날짜에 "자동으로 들어옵니다(중복 주의)" 안내를 보여준다.

## 배치(PR 단위, 스택)
- **배치 0 — 응답 확인 (사용자 실계좌, 읽기 전용)**
  - 응답을 마스킹해 출력하는 `backend/scripts/probe_broker_transactions.py`를 만든다(주문 없음).
  - 확인할 것:
    - 토스 `/transactions`
    - 키움 `kt00015 tp=0`: 배당이 어떤 `trde_kind_nm`으로 오는지. `ust21100 tp=8`도 함께
    - 메리츠 `/accounts/v1/me/transactions`
    - KIS 기간별계좌권리현황조회
  - 각 응답의 금액이 세전인지 세후인지, 날짜가 결제일인지, 통화 필드가 무엇인지 확인해 계획서에 기록한다.
- **배치 A — 공통 기반 + 키움 (2026-12-08 구현)**: 마이그레이션 bx1, 모델, 장부, 가져오기 서비스(대조·환산·취소), 캐시 헬퍼 이동, nestlio 반대 방향, API·프론트 토글·배지, 키움 어댑터(`kiwoom/history.py`). 토스 어댑터는 빠졌다.
- **배치 B — 키움 실계좌 확인**: 로컬 서버에서 조회 스크립트로 `kt00015 tp=0`의 배당 적요 문구와 `ust21100` 필드를 확인하고, 다르면 `kiwoom/history.py`의 판별 문자열만 고친다. 그다음 토글을 켜고 수동 동기화로 실동작을 본다.
- **배치 C — 메리츠**: 배치 0 응답 필드 기준으로 어댑터를 만든다.
- **배치 D — KIS 배당**: 권리현황이 실지급액을 주면 DIVIDEND만 구현한다. 주지 않으면 "KIS는 수기 입력" 안내로 종결한다. 입출금은 어느 쪽이든 수기로 유지한다.

## 문서
- `docs/plans/203-broker-transaction-import-2026-12-08.md`(자기완결)를 만들고 `docs/plans/README.md` 인덱스에 행을 추가한다.
- CLAUDE.md는 한 줄 + 함정만 갱신한다.
  - `backend/CLAUDE.md` 데이터 모델의 `Transaction`·`TradeRecord` 줄: "브로커 sync는 체결내역을 가져오지 않음"을 "입출금·배당은 연동 시작일 이후 자동, 장부 `broker_transaction_imports`"로 정정한다.
  - `services/CLAUDE.md`에 새 서비스를 추가한다.
  - `api/CLAUDE.md`의 transactions·external 줄을 갱신한다.
- 운영 메모: 마이그레이션 bx1을 배포 전에 적용한다.

## 검증
- 백엔드 단위 테스트(mock):
  - 어댑터별 응답 → DTO 매핑. 매매·환전 제외, 부호, 세후 금액
  - 장부 멱등: 두 번 실행해도 행 수가 같다
  - 수기·nestlio 행과 대조해 `MATCHED`
  - 배당 유니크 충돌 시 `MATCHED`
  - 사용자 삭제 후 재실행해도 다시 들어오지 않는다
  - 환율이 없으면 건너뛴 뒤 다음 실행에서 저장된다
  - 취소 건 처리
  - 가져오기 예외가 동기화 결과에 영향을 주지 않는다
  - 키움이 게이트로 막힌 서버에서는 호출하지 않는다
- `@pytest.mark.db` 실 Postgres 테스트(`tests/test_real_db_upserts.py`): 부분 유니크 `ON CONFLICT`와 장부 unique.
- `uv run alembic check`(로컬 DB). CI 기준 명령은 lint·typecheck·`pytest --cov`(91%)·frontend test.
- 실동작:
  - 로컬에서 토스 계좌 토글을 켜고 시작일을 며칠 전으로 둔 뒤 수동 동기화한다. 입금·배당 행이 "자동" 배지로 보이는지, 홈 연간 입금·배당 실수령·XIRR이 바뀌는지 확인한다.
  - 같은 입금을 수기로 먼저 넣어 두면 중복이 생기지 않는지 확인한다.
  - 키움은 로컬 서버에서 같은 절차로 확인한다.

## 참고 (조사 출처, 2026-12-08)
- 토스 Open API 명세: https://openapi.tossinvest.com/openapi-docs/latest/openapi.json
- 키움 REST API 공식 예제: https://github.com/Kiwoom-Securities/Kiwoom-REST-API (`examples/국내주식/계좌/get_domestic_brokerage_account_transaction_history.py`, `examples/미국주식/계좌/get_overseas_transaction_history.py`)
- 한국투자 Open API 예제·포털: https://github.com/koreainvestment/open-trading-api , https://apiportal.koreainvestment.com/apiservice
- 메리츠 거래내역 API는 계획166 "범위 밖"에 경로만 기록됨

## 구현 기록 (배치 A, 2026-12-08)
- 지원 증권사는 `constants.TX_IMPORT_DATA_SOURCES = {"KIWOOM_API"}` 하나다. 프론트는 계좌 응답 `tx_import_supported`로 판정한다(상수를 따로 두지 않음).
- 증권사 공통 인터페이스는 `BrokerProvider.fetch_cash_events(account, db, cache, start, end)`, DTO는 `BrokerCashEvent`(`providers/base.py`)다.
- 키움 분류(`kiwoom/history.py`)
  - 국내 `tp=1`은 입출금만, `tp=0`에서는 배당·이자만 고른다. 적요에 "배당"·"분배금"이 있으면 배당, "이용료"·"이자"가 있으면 이자다. "주식배당"·"무상"·"입고"·"출고"는 버린다.
  - 원화 행만 쓴다. 해외 상품 행은 `ust21100`과 겹치기 때문이다.
  - 금액은 정산금액(`exct_amt`)을 먼저 쓰고, 없으면 거래금액이다. 정산금액이 세후 금액이라는 가정이라 실계좌로 확인해야 한다.
  - 모의 계좌는 미국 조회를 건너뛴다.
- 가져오기 실패는 `report_handled_failure("broker_tx_import_failed")`로 남기고, 동기화는 성공으로 둔다.
- 사용자가 자동 행을 지우면(`DELETE /transactions/{id}`) 장부가 `DELETED`가 된다. 같은 동기화가 다시 가져오지 않는다.
- 프론트
  - 계좌 수정 모달에 `TxImportSection`을 두었다. 저장과 별개로 바로 반영된다.
  - 거래 목록의 자동 행에 "자동" 배지를 단다.
  - 직접 입력 폼은 시작일 이후 날짜를 고르면 중복 안내(`TxImportDuplicateNotice`)를 보여준다. 입력을 막지는 않는다.
- 남은 일
  - 로컬에 Docker가 없어 실 DB 테스트(`TestBrokerTransactionImport`)와 `alembic check`는 CI에서 확인
- 운영 반영: 코드 배포 **전에** `bx1_broker_transaction_import`를 공유 Supabase에 적용한다(루트 CLAUDE.md 절차). 2026-12-08 적용됨.

## 구현 기록 (배치 B — 키움 실계좌 확인, 2026-12-08)
배치 A의 키움 분류는 실계좌에서 네 군데가 틀려 저장되기 전에 고쳤다(장부 0건 상태라 키 형식 변경도 안전).
- **입금이 출금으로 분류됐다.** 국내 `trde_kind_nm`·미국 `deal_kind_nm`이 전부 "입출금"인데, 그 안의 "출금"을 먼저 보았다. 유형은 적요 `rmrk_nm`("이체입금(지급결제)"·"수익분배금입금"·"예탁금이용료(이자)입금"·"배당금(외화)입금"), 방향은 국내 `io_tp`(1 입금·2 출금)로 정한다. 거래종류명은 보지 않는다. `io_tp_nm`이 매수·매도인 행은 버린다.
- **미국 금액이 0이었다.** `deal_amt`·`exct_amt`는 원화 칸이라 0이고, 달러는 `fc_exct_amt`(세후 — 원천세 `frgn_pay_txam`을 뺌)·`fc_deal_amt`(세전)다. 통화 필드는 `crnc_code`.
- **내역이 없는 기간은 오류였다**(return_code 20, `501724` "조회자료·관련자료가 없습니다") — 빈 목록으로 본다.
- **미국 조회에 필수 `krw_repl_skip_yn`이 빠져 있었다** — `"N"`.
- 조회는 국내·미국 모두 `tp=1` 하나로 줄였다. 국내 `tp=1`에 배당·분배금·이자가 다 오고, `tp=0`은 매매까지 섞인다. 미국 `tp=1`과 `tp=8`은 배당 행이 같다.
- 국내 금액 `exct_amt`는 세후다(이자 5,217 → 4,417). 국내 응답의 달러 행(`crnc_cd=USD`)은 원화 칸이 0이라 버리고 미국 조회에서 가져온다.
- 키에 거래번호(`trde_no`·`deal_no`)를 넣었다.
- 확인 결과(세 계좌, 최근 90일): 국내 분배금·배당(SK하이닉스·ACE·삼성전자), 예탁금 이자, 이체 입출금, 미국 배당(SPYG·VOO·QQQ·SPY, 세후 USD)이 맞는 유형으로 나왔다. 1원 입금(계좌 인증)도 실제 입금이라 그대로 가져온다.
- 남은 확인: 연동을 켠 계좌로 로컬 서버 수동 동기화를 해 자동 행·배지·대조가 화면에 맞게 보이는지.

## 구현 기록 (배치 C — 메리츠, 2026-12-08)
명세(포털 `/api-spec/download/json`, obrtp_tran_001r)와 실계좌 90일 응답(705행)으로 확인했다.
- 요청은 `from`(필수)·`to`(YYYYMMDD)다. 파라미터가 없으면 오류 없이 빈 목록이 온다. 자료가 없는 기간도 빈 `data`(200)로 온다. 명세의 5820·5822는 오류로 올 경우를 대비해 빈 목록으로 처리한다.
- 한 목록에 매매·환전·RP·입출금·배당·이자가 섞여 있다. 유형은 적요명 `smcd_name`으로, 방향은 `io_cls_code`(1 입금·2 출금)로 정한다. 실계좌 적요는 "전자계좌입금"·"전자계좌출금"·"외화이체출금"·"배당금"·"예탁금이용료"·"외화예탁금이용료"였다. 매수·매도·환전·RP가 든 적요는 버리고, 입금·출금이 들지 않은 출납도 버린다.
- 금액
  - 달러 행은 `frcr_tr_amt`(세전 USD)가 양수다. 이때 `tr_amt`는 원화 환산액이라 증권사 환율 = `tr_amt / frcr_tr_amt`다.
  - 세금은 행 통화로 된 `if_fee_excl_amt`다. 이름은 "수수료 정산금액"이지만 실제로는 원천징수 합계다(이자 5,917원 → 900 = 소득세 820 + 주민세 80, 달러 배당 1.60 → 0.24). 배당·이자는 둘의 차이(세후)로 저장하고, 예수금 잔액 변화로 맞음을 확인했다. 입출금은 거래금액 그대로다.
- 슈퍼365 계좌는 원화·달러 예탁금 이용료가 매일 들어와 90일에 57건이었다. RP 매수·매도까지 더하면 하루 평균 8건이라 90일도 200행(20쪽)을 넘는다. 그래서 7일씩 나눠 부르고, 조각마다 페이지 상한 40을 둔다(`fetch_all_pages(max_pages=)`).
- **이자는 월별 합산**(사용자 결정 2026-12-08)
  - 공통 서비스가 (월·통화)마다 한 행으로 합친다. 장부 키는 `interest-month:YYYY-MM:통화`이고, 그 달 이자가 늘면 같은 행의 금액·날짜·메모를 고친다.
  - 합계가 그 달 전체가 되도록 조회 시작일을 겹침 시작일이 속한 달의 1일로 당겼다. 키움도 같은 규칙을 따른다(아직 저장된 이자 행이 없었다).
  - 한 달에 환율을 못 구한 건이 하나라도 있으면 그 달은 통째로 다음 동기화로 미룬다. 직접 입력한 이자와는 대조하지 않는다. 사용자가 그 달 행을 지우면 다시 만들지 않는다.
- RP 매도 행의 이자 칸(`frcr_int_amt`)은 뜻이 확인되지 않아 가져오지 않는다(RP 이자는 금융소득에서 빠진다).
- `cnft_acnm`(상대 계좌명)에는 은행 계좌번호와 이름이 들어 있다. 읽지 않고, 조회 스크립트도 가린다.
- **배치 A 결함 수정 — 시작일을 과거로 둬도 예전 내역을 읽지 않았다.** 조회 기간이 `max(시작일, 오늘−10일)`뿐이라 시작일은 하한 역할만 했다. API 설명("첫 동기화가 연속조회를 너무 많이 부른다")이 뜻한 대로 앞 기간도 읽게 했다.
  - 다만 1년을 한 번에 읽으면 메리츠는 약 320번(3회/초, 2분) 호출해 프론트 요청 제한(60초)을 넘는다. 그래서 동기화마다 최근 구간 앞의 안 읽은 기간을 앞에서부터 두 달씩 더 읽는다(`backfill_window`, 달 경계에서 끊어 월별 이자 합계가 온전하다).
  - 진행 위치는 `app_state` 키 `tx_import_backfill:{계좌}:{시작일}`에 둔다(마이그레이션 없음). 시작일을 바꾸면 키가 달라져 처음부터 다시 읽는다. 진행 위치가 최근 구간 시작보다 뒤처지면(서버가 한 달 넘게 멈춘 경우) 그 틈도 같은 방식으로 메운다.
  - 증권사 호출 전에 `release_read_connection`으로 커넥션을 돌려준다.
- 확인 결과(최근 90일): 입금 20, 출금 47, 달러 출금 1(10,286 USD, 환율 1,343.9), 달러 배당 3(SCHD·VOO·QQQ, 세후), 이자 57건(월별 합산 전).

## 구현 기록 (배치 D — KIS 국내 배당, 2026-12-08)
KIS는 입출금 내역 TR이 없고, 해외 배당도 계좌 단위로 조회할 TR이 없다(`/uapi/overseas-price/v1/quotations/period-rights`는 종목 시세 API다). 그래서 **국내 배당·ETF 분배금만** 가져오고, 입출금·해외 배당은 직접 입력으로 둔다. 화면 안내에도 이렇게 적었다.
- API는 `GET /uapi/domestic-stock/v1/trading/period-rights`, TR `CTRGA011R`이다(공식 예제 `examples_llm/domestic_stock/period_rights`). 실계좌 8개로 확인했다.
- 조회구분 `INQR_DVSN`은 `03`만 동작한다. 01·02는 빈 목록이 오고, 00·04~06은 "query 오류"가 난다.
- **기간은 권리 기준일(`bass_dt`)로 거른다.** 기준일 9/30인 배당의 지급일이 11/27이었다(11월로 조회하면 0행). 그래서 기준일을 지급 구간보다 150일 앞부터 조회한다(12월 결산 배당은 4월에 지급된다). 거래일은 지급일 `cash_dfrm_dt`이고, 지급 구간 밖의 행은 버린다.
- 권리유형 `03`(배당)·`32`(ETF 분배금)만 가져온다. 그 밖에 현금이 있는 유형이 보이면 `kis_rights_type_skipped` 로그를 남긴다.
- 세후 금액 = `last_alct_amt` − `tax_amt`(예: 50,611 − 7,780 = 42,831). ISA 계좌에도 원천징수액이 왔다.
- 키에는 금액을 넣지 않는다. 지급 전 배정금액이 고쳐져도 같은 권리로 본다.
- 모의 계좌는 부르지 않는다(이 TR의 모의투자 지원은 확인하지 않았다).
- 확인 결과(8계좌, 최근 180일): 일반·ISA·연금 계좌에서 삼성전자(우)·ACE·TIGER 배당과 분배금 49건이 지급일 기준 세후 금액으로 나왔다.
