# 250. KIS 달러 예수금을 체결기준현재잔고에서 읽기

## 배경

2026-12-22 실계좌 확인(244)에서 KIS 해외잔고(`TTTS3012R`) 응답의 `output2`에 `frcr_dncl_amt_2`(외화예수금) 칸이 없음을 확인했다. 9칸이 모두 매입·손익 합계였다. 앱은 이 칸이 없으면 "미확인"(None)으로 두므로 다음 문제가 있었다.

- 동기화가 KIS 달러 예수금을 한 번도 확정하지 못한다. `deposit_usd_synced_at`이 11/13~14에 멈춰 있다.
- 리밸런싱·정액 적립의 KIS 해외 매수는 실시간 달러 조회가 None이라 **달러 잔고를 확인하지 않고 주문**한다. 부족하면 증권사가 거부한다. 환전 대기(`WAITING_FX`)와 환전 계획에서도 KIS 계좌의 달러가 빠진다.
- 지금은 KIS 달러·해외 보유가 없어 영향이 없다. 해외 매매를 시작하면 바로 드러난다.

계획 109 B2가 "공식 컬럼 매핑상 `frcr_dncl_amt_2`는 present-balance 칸"이라고 적어 두었지만 고치지 않은 채 남아 있었다.

KIS 공식 예제(`koreainvestment/open-trading-api` `examples_llm/overseas_stock/inquire_present_balance`)로 다음을 확인했다.

- 해외주식 체결기준현재잔고: `GET /uapi/overseas-stock/v1/trading/inquire-present-balance`, TR 실전 `CTRP6504R`, 모의 `VTRP6504R`
- 요청 칸: `WCRC_FRCR_DVSN_CD`(01 원화·02 외화), `NATN_CD`(840 미국), `TR_MKET_CD`(00 전체), `INQR_DVSN_CD`(00 전체)
- `output2`는 통화별 행이고, `crcy_cd`·`frcr_dncl_amt_2`(외화예수금액2)·`frcr_drwg_psbl_amt_1`(외화출금가능금액1) 등을 담는다.

## 변경

- `kis/balance.get_overseas_deposit_usd`: 체결기준현재잔고를 외화 기준·미국으로 **한 번** 조회해 USD 행의 `frcr_dncl_amt_2`를 읽는다. 전에는 거래소별 해외잔고를 최대 세 번 불렀다.
- 판정
  - USD 행이 없거나 칸이 비면 None(미확인)으로 둔다. 0으로 확정하면 기존 저장값을 지운다.
  - `output2`가 단일 객체로 와도 읽는다.
- `get_overseas_balance`(동기화): 보유종목은 지금처럼 해외잔고로 읽는다. 달러는 위 함수로 따로 읽는다. 달러 조회만 실패하면 보유종목은 그대로 쓰고, 달러는 미확인으로 두어 저장값을 보존한다.
- 확인 스크립트: `[250]` 체결기준현재잔고의 통화별 행을 출력한다. `[109]`에서 거래소별 `frcr_dncl_amt_2` 확인을 뺐다.
- 모델·마이그레이션은 바뀌지 않는다.

## 테스트

- `tests/test_kis_balance.py`
  - USD 행을 한 번의 호출로 읽는다(TR·외화 기준·국가 코드).
  - 모의 계좌는 모의 TR을 쓴다.
  - 파싱 경우: 0, 단일 객체, 대소문자·공백, 빈 목록, 다른 통화만 있는 경우, 빈 칸, 칸 없음, None
  - 달러 조회만 실패하면 보유종목은 유지하고 달러는 None이다.
- `tests/test_probe_account_checks.py`: 통화별 행 요약, 스크립트 출력

## 남은 확인

- 머지 전에 확인 스크립트를 KIS 실계좌에 읽기 전용으로 실행한다. `[250]`의 응답 모양을 보고, 특히 달러가 없는 계좌에 USD 행이 0으로 오는지 확인한다.
  - 행이 오지 않으면 그 계좌는 계속 미확인이다. 달러가 없으니 영향은 없다.
  - 행이 0으로 오면 동기화가 0을 확정하고 `deposit_usd_synced_at`이 갱신된다.
