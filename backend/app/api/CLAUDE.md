# API 라우터

> 공통 규칙은 `backend/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

## API 라우터 (`api/v1/`, `router.py`에서 등록 — `positions`는 `assets.py`, 알림 하위 라우터는 `alerts.py`를 거친다)

> 라우터 추가/prefix 변경 시 이 목록도 갱신.

```
assets.py                계좌 CRUD + 동기화 트리거, 브로커 자격증명 검증·삭제, ISA 누적손익 수동입력, 입출금·배당 자동 가져오기 설정(PATCH /{id}/tx-import), 평균 환전 환율 직접 입력(PATCH /{id}/fx-avg-rate), 매매 수수료율 저장(PATCH /{id}/trade-fee-rate, 국내/해외 따로 — 거래세 제외). 수정 PUT의 예수금·입출금 판정은 `accounts/account_update_service`(값이 바뀐 예수금만, 수정 전후 차이를 같은 환율로)
auth.py                  /me, /sync-profile, /password-reset-complete, /account/delete. 로그인·가입·refresh는 프론트가 Supabase에 직접 — 백엔드엔 없음
alerts.py                알림 발송 이력(`alert_type` 필터) = 수신함 — 행마다 `unread`·링크 재료(`push_type`·`push_data`), GET /alerts/unread-count, POST /alerts/seen(읽음은 사용자별 시각 하나) (+ 하위 /alerts/*: exchange_rate_alerts.py / stock_price_alerts.py / rebalancing_alerts.py)
backtest.py              백테스트
dashboard.py             대시보드 집계(구현은 asset_aggregator) + GET /dashboard/action-items
dividends.py             배당 요약·예상·균등화 — ?account_id= 미지정 시 전체 통합
invest.py                DCA 분석 + goal-feasibility·fx-plan·fx-gain(저장 없음) + fx-plan/alerts + fx-extra-needs CRUD + dip-buy 설정·규칙(주문 없음)
challenges.py            적립 챌린지 CRUD + 진행률 (/challenges/summary는 구버전 앱 배지 호환 — 현재 프론트는 목록으로 판정)
portfolios.py            포트폴리오 CRUD — 항목은 단독 종목 또는 지수 그룹(group). index-group-suggestions는 **항상 전체 계좌 기준**, 범위 밖 종목은 in_scope=False
portfolio_analysis.py    /portfolio/{overview,allocation-history,risk,rebalancing-strategy,index-exposure}. overview는 `account_id` 하나 또는 `account_ids` 반복(최대 50) — 여러 계좌는 한 요청으로(라우트 10/분)
rebalancing.py           리밸런싱 분석(portfolios/{id}/analyze) + 목표 역산 추천(goal-recommendation/{by-horizon,by-age}) + expected-metrics + candidates/overlap + broker-balance(/{id}, -all) + drift-summary + composite-signal
rebalancing_execution.py 주문 실행·이력 + 미체결 취소(POST /history/results/{id}/cancel)
direct_order.py          계좌별 직접 주문 POST /orders/direct(포트폴리오 없이 `execute_rebalancing`, 이력 `triggered_by=DIRECT`) + GET /orders/market-status(경고 표시용 — 장 밖 주문은 막지 않음)
rebalancing_plan.py      대기 플랜 조회/취소/승인 + 환전 대기 재매수(retry-fx) (인증 필요)
rebalancing_plan_public.py 이메일 링크 토큰 액션 — **인증 없음, Depends(get_current_user) 사용 금지**
settings.py              DART 키 + 목표/알림 설정 + GET /automation-health(서버 자동 점검 중단 구간, 전역 값) (브로커 자격증명은 assets.py 소관)
stocks.py                종목 검색 + /stocks/{index-region,exchange-rate,exchange-rate/on,price,prices-batch} — **전부 인증 필요**(기본 한도 키가 검증 안 한 JWT sub라 비인증이면 위조 토큰으로 우회). `exchange-rate/on?date=`은 지난 날짜 종가(수기 해외 매매 환산, 오늘·미래는 400)
tax.py                   /tax/{summary,overseas-positions,overseas-realized,isa-status,pension-contribution,action-plan}
transactions.py          입출금/배당 CRUD. 삭제는 증권사 가져오기 장부에 "지움"을 남긴다(다시 안 가져옴)
trades.py                매매 기록 CRUD + GET /trades/period-summary (기본 KST 이번 달, 미래 기간 400) + POST /trades/confirm-estimates(추정 → 기록. 값은 서버가 다시 계산, 이미 확정한 건 skipped. 매도의 `fee` 생략 = 계좌 요율 + 국내 주식 거래세, null = 비움) + GET /trades/sell-tax-rate(거래세율, 저장 없음)
economic_indicators.py   GET /economic-indicators/inflation-summary 하나뿐
insights.py              인사이트·진단
market_signals.py        복합 시장 신호
tactical.py              전술 배분. GET /tactical/market은 **/{portfolio_id}보다 먼저 선언**. POST /{id}/apply는 목표만 저장(**주문 없음**, fraction<1은 분할)
positions.py             포지션 CRUD + 현재가 sync (/assets/{id}/positions)
reports.py               연간 투자 결산(GET /reports/annual?year=, 미래 연도 400) — 계산만, 저장 없음
usage.py                 화면 사용 횟수 기록(POST /usage, 화면 키별 일 합산)·요약(GET /usage/summary) — 내부 계측, 외부 전송 없음
external.py              자매 앱 nestlio 전용(같은 Supabase JWT, growlio 프론트 미사용). 조회는 services/external_queries.py. POST /external/transactions의 external_ref는 멱등 키(재전송 → duplicate=True). 자동 가져오기를 켠 계좌에 이미 증권사에서 가져온 같은 입출금이 있으면 새로 안 만들고 그 행에 키를 붙인다. GET /external/goal은 요약 실패 시 그 필드만 None. `/external/accounts`는 합산 제외 계좌도 내려주고 `include_in_total`로 표시(거르는 건 nestlio), 목표 `actual_return_basis`는 실제 수익률이 어느 지표인지(누적은 연 단위 아님)
_account_deps.py         계좌 소유권 검증(get_owned_account) + get_owned_or_404 재노출. 선택 `?account_id=` 필터(전체 통합 기본)는 `check_optional_account` — 서비스 SQL이 user_id로 걸러도 빈 결과 대신 404
_alert_crud.py           환율/주가 알림 공용 reactivate·delete 팩토리, `count_user_alerts`(생성 상한)
```
