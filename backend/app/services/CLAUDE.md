# 서비스

> 공통 규칙은 `backend/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

## Services (`services/`)

> 접미사 관례: `*_service.py`(DB/외부 API 유스케이스), `*_calculator.py`/`*_aggregator.py`(순수 계산), 접미사 없음(도메인 유틸). 강제 아님. 파일 추가/삭제 시 이 목록도 갱신.
> 도메인 패키지(`accounts/`·`portfolio/`·`market_data/`·`notifications/`·`goal/`·`etf/`·`tactical/`·`tax/`·`market_signal/`·`backtest/`·`rebalancing/`·`alerts/`·`dividend/`)는 re-export shim 없이 `app.services.<pkg>.<module>`로 import·patch한다. 평면에 남은 건 단일 도메인 모듈뿐(아래 "기타").

**계좌·동기화 (`accounts/`)**
- `credential_service.py` — AES-256 암복호화
- `asset_service.py` — 계좌별 sync + `sync_account_now`(assets `/sync` 전용 — 사용자가 누른 동기화라 "해외 없음" 표식 `has_overseas_key`를 지우고 다시 조회한다. 정기 잡·전체 갱신은 표식을 쓴다)
- `asset_credential_service.py` — 브로커 자격증명 검증·삭제
- `account_update_service.py` — 계좌 수정 PUT·삭제의 판정과 기록(값이 바뀐 예수금만 처리·달러 걸린 변경의 실환율은 **계좌를 바꾸기 전에**·수기 예수금 스냅샷과 현금 계좌 입출금·자동화 중단). commit은 라우터
- `transaction_import_service.py` — 증권사 입출금·배당 자동 가져오기(동기화 커밋 뒤 `sync_account`가 부르고 **실패는 삼켜 Sentry만**). 매번 10일 겹쳐 읽고 장부로 멱등, 직접 입력·nestlio 행과 같은 계좌·유형·금액·±3일이면 새로 안 만들고 연결. 달러는 증권사 환율 → 그날 종가, 둘 다 없으면 저장 안 함(다음 동기화가 재시도). **이자는 (월·통화)별 한 행**(장부 키 `interest-month:…`, 그 달 금액을 고쳐 간다) — 합계가 달 전체여야 해서 조회 시작일이 겹침 시작일의 1일이다. 이 시작일을 늦추면 월 합계가 줄어든다. 시작일이 그보다 앞이면 동기화마다 두 달씩 앞 기간을 더 읽는다(진행 위치 `app_state` `tx_import_backfill:{계좌}:{시작일}`) — 한 번에 1년을 읽으면 메리츠가 프론트 60초 제한을 넘는다. 같은 종목·날짜 증권사 배당 두 건은 한 행에 합산(배당 유니크) — 두 번째 줄은 장부 `MATCHED`, 한 줄 취소는 그 금액만 빼고 `MATCHED` 하나를 지운다(`IMPORTED`를 지우면 남은 줄 취소가 행을 못 찾는다). 배당 취소는 가져올 때와 같은 종목 해석으로 **종목까지** 맞춘다(금액만 보면 같은 날 다른 종목 행을 지운다). 배당 행이 바뀌지 않은 가져오기는 종목별 배당 캐시를 남긴다(`ImportResult.dividends_changed` — 새 배당 경로를 만들면 이 표시도)
- `broker_api_gate.py` — 이 서버가 부르지 않는 증권사 판정(운영의 키움, `KIWOOM_SYNC_ENABLED`). **서버 설정이라 같은 계좌도 서버마다 다르다** — DB에 저장하지 않는다. 계좌 묶음 판정 `any_broker_api_paused`는 사용자로 한정
- `sync_all_service.py` — "전체 갱신" 백그라운드 배치(락·진행상태는 in-memory 캐시). `sync_accounts`(세마포어 3)는 `jobs/asset_sync`도 재사용. 계좌별로 **짧게 스코프된 `AsyncSessionLocal()`을 새로 연다** — 풀 고갈 방지. 넘겨받은 계좌는 `merge` 말고 `db.get`으로 다시 읽는다(merge는 stale 컬럼을 커밋해 대기 중 삭제·수정을 되돌림). 계좌 수만큼 동시 호출하는 새 엔드포인트도 이 패턴
- `snapshot_service.py` — 스냅샷 upsert·포지션 sync 헬퍼. 수동 계좌 예수금 변경 → 오늘 스냅샷 재작성은 `write_manual_deposit_snapshot`(포지션 복사 포함 — 빠뜨리면 오늘 스냅샷에서 보유종목이 사라진다)
- 쿼리 헬퍼: `_snapshot_queries.py`(최신 스냅샷 서브쿼리), `_account_queries.py`(활성 계좌 — `active_accounts_stmt()`/`active_broker_accounts_stmt()`)

**포트폴리오·자산 집계 (`portfolio/`)**
- `asset_aggregator.py` — 대시보드 집계, XIRR·벤치마크, 월별 추이(`get_monthly_trend`). 홈 전용 필드(`stock_pnl`·`goal_expected_month`)는 `get_home_dashboard`에만 — **공용 요약 `get_dashboard_summary`(챌린지·인사이트·nestlio·잡 공유)에 넣지 말 것**. `dashboard_home_extras_key`는 요약 키를 지우는 곳에서 함께 지운다. 홈은 배당 요약·종목별 배당 캐시가 **둘 다** 없을 때만(동기화마다 요약만 지워진다) 배당 칸만 비운 부분 요약을 바로 주고(`dividend_pending`, **공용 요약 키에 넣지 않는다**) 전체 요약은 자기 세션으로 데운다. **요약 dict에 월별 추이는 없다**(월간 리포트는 `get_monthly_trend` 직접)
- `portfolio_service.py` — overview 집계. 부분집합 총자산 반복 계산은 `prefetch_accounts_snapshot_positions()`/`compute_total_assets_krw()`로 1회 조회 재사용. **합산 제외 계좌는 기본값에선 총자산만 빠지고 주식 합계·손익·`all_positions`엔 섞인다** — 자산탭·위험 카드 경로(`/portfolio/overview`·index-exposure)만 `exclude_out_of_total=True`(전체 조회일 때만, 캐시 suffix `in_total`)
- `portfolio_crud_service.py`(캐시 무효화는 라우터. `target_source`는 항목·비중이 실제로 바뀌었거나 출처를 명시했을 때만 기록 — 편집기는 이름만 고쳐도 items를 보낸다) · `portfolio_history_service.py` · `position_aggregator.py` · `returns_calculator.py`(XIRR 입출금은 `flows_for_anchoring`을 거칠 것 — 첫 스냅샷 전 자동 가져오기 행이 남으면 기초 잔액이 빠진다)
- `account_valuation.py` — **계좌 한 개의 금액(총자산·매입원가·손익·주식/예수금 분리)은 `value_account` 하나** — `build_asset_totals`(홈·적립·챌린지)와 overview(자산탭·추천)가 공유. 계좌 금액 규칙을 엔진 쪽에서 따로 고치지 말 것. 홈 주식 수익률의 원가는 보유종목 행이 있는 계좌만(평가액이 보유종목 기준)
- `composition_calculator.py` — 자산 구성. `exclude_real_estate()`는 목표 진행률·필요수익률 등 "투자자산" 계산 전용(대시보드 총자산 표시엔 미적용)
- `annual_report_service.py` — 연간 결산(plans/261 E). 월별 값은 월별 추이와 같은 "그달 마지막 동기화" 규칙·계좌 조건(활성·합산)이라 **조건을 바꾸면 `asset_aggregator`와 함께** — 어긋나면 시장 손익에 계좌 이동분이 섞인다. 전년 12월이 없으면 그해 첫 기록 달이 기초(그 달까지의 입금은 기초에 포함). 수익률은 Modified Dietz(연환산 아님). 캐시는 무효화 없이 짧은 TTL
- `period_purchase_service.py` — 기간별 매수 수익률·매도 손익·추정 확정(`confirm_estimates`). 추정·기록 병합은 `trade_timeline.py`(순수) — 기록한 **수량만큼만** 추정에서 뺀다(종목 통째로 바꾸면 한 건 확정에 나머지 추정이 사라진다). **해외는 `avg_price_usd`로 역산**(원화 평단은 매일 재환산돼 역산 불가). 스냅샷 market은 날마다 흔들려(키움 미확정 시장 → NASDAQ) `unify_markets`로 맞춘 뒤 비교하고, 기록·브로커 market은 `position_key_aligner`로 정렬
- 쿼리 헬퍼: `_position_queries.py`, `_portfolio_queries.py`

**시세 (`market_data/`)**
- `price_service.py` — 현재가 단일 경로 `fetch_prices_batch`(`backend/CLAUDE.md` 횡단 관심사). 실패 표식 규칙은 `resolve_misses`(일시 장애 한 번으로 10분 공백을 만들지 않음). `/stocks/price`·`prices-batch`의 KIS 폴백은 **요청에 지정된 소유 계좌만**(`kis_accounts`)
- `yahoo_price.py` — **브로커 잔고는 국내 market을 전부 "KOSPI"로 채운다** → `to_yf_symbol()`이 `_kosdaq_tickers`(FDR)로 `.KQ` 교정. 저장된 market은 매칭 키라 바꾸지 않음. pykrx 상장목록은 KRX 로그인 요구로 사용 불가. 기간 수익률·CAGR(`get_historical_returns`)은 **원화 기준**(미국 상장은 환율 포함) — 추천·분석이 국내 종목과 평균 낸다. 이력 1년 미만은 `cagr_pct=None`(누적만) — 조회 실패(항목 자체가 없음)와 구분할 것
- `price_sync_sources.py` — 국내 Naver/pykrx 폴백 (Yahoo 클라우드 IP 차단 대비). Naver `basic` 한 번으로 (현재가, 등락률)을 받는 `sync_naver_quote` — 현재가·등락률 경로가 받은 쪽 값을 서로의 캐시(같은 15분)에도 채운다
- `stock_search_service.py` — 네이버(한글)/Yahoo(영문·티커) 검색
- `krw_series.py` — 원화 주간 수익률·원화 종가 프레임(위험 지표·백테스트·효율 분석·목표 추천 공용, 심볼별 1일 캐시). **종가는 날짜로 맞추고 원화로 바꾼다 — 순번 정렬 금지**(같은 지수 SPY–TIGER 상관이 0.83 → 0.25로 사라진다). 환율이 없는 달러 종목은 결과에서 빠진다
- `fx_official.py` — 과거 원화 환산용 일별 환율(연준 공표 `DEXKOUS` + 공표가 늦은 최근 며칠만 Yahoo). **Yahoo `USDKRW=X` 일봉을 과거 수익률에 바로 곱하지 말 것** — 2004~14년에 하루만 2~5% 튀는 값이 많고 이후엔 날짜가 하루 밀려 변동성이 부푼다. 동기 계산이 모듈 상태를 읽으므로 비동기 호출부가 `ensure_official_fx()`를 먼저 부른다
- `market_data_fetcher.py` — 팩터·리스크용 배치 종가·`.info` (개별 현재가와 별개)
- `daily_change.py` — 종목 현황 전일 대비 등락률(국내 Naver `fluctuationsRatio` → Yahoo 5일 마지막 두 종가). **0%도 값**이라 캐시 쓰기를 `if pct:`로 거르지 말 것, 해외는 현지 통화 기준. 못 받는 종목은 미스 표식(`resolve_misses`)으로 건너뛴다 — 없으면 캐시된 종목을 뺀 나머지만 Yahoo로 가 빈 결과가 공용 서킷 실패로 쌓인다
- `fx_history.py` — 지난 날짜 USD/KRW 종가(그날 이하 최근 거래일, 7일 캐시 — 최근 3일은 일봉이 장중·지연일 수 있어 1시간). 장중값이 아닌 종가라 대략의 환산이다

**리밸런싱 (`rebalancing/`)** · **목표 역산 추천 (`goal/`)** — 각 디렉터리의 `CLAUDE.md`

**ETF·지수 (`etf/`)**
- `etf_profile_service.py` — 총보수·기초지수(국내 Naver `totalFee`, 해외 yfinance `netExpenseRatio` — 둘 다 이미 % 단위)
- `etf_overlap_service.py` — 후보 중복(SAME_INDEX + 주간 상관 ≥0.97 & 변동성비 ≤1.5). 상장시장이 다른 후보끼리는 비교 안 함(의도된 병존)
- `etf_index_classifier.py` — 보유 종목 → 추종 지수 분류. 지수 패턴은 `recommendation_universe.py`와 공유 — 수정 시 중복 분석·dedup에도 반영됨
- `index_exposure_service.py` — 지수별 비중 + 리밸런싱 지수 그룹 제안

**전술 배분 (`tactical/`, QQQ/SPY)**
- `tactical_allocation_service.py` — 시장 관측·전략 저장·상태·목표 교체(DB). `tactical_regime`·`tactical_apply` 심볼을 재노출 — 서브모듈 내부 호출을 가로채는 patch는 서브모듈 경로로
- `tactical_regime.py` — 국면 판정(서로 다른 KST 날짜 2회 확정, 백테스트도 같은 함수) + 제안 비중. `tactical_apply.py` — 적용 계획. **QQQ·SPY·DIA·SCHD는 지수 그룹 비중**(DIA·SCHD는 기본 0% 선택 자산, 국면 판정에 안 씀) — 적용 시 기존 그룹은 보존하고 비중만, QLD·SSO 0%면 짝 그룹의 레버리지 멤버로(전량 매도 방지). `ASSET_LABELS`는 프론트 `tacticalLabels.ASSET_LABEL`과 같게
- `tactical_tilt.py`(QQQ↔SPY 월 1회, 기본 끔) · `tactical_dip.py`(웅덩이 투입, 공격 국면만, 기본 끔) · `tactical_hints.py`(다음 전환 조건)
- `tactical_backtest.py` — 실시간과 같은 판정 함수 사용. 매크로는 VIX로만 근사(`macro_note` 고지). SCHD 상장(2011-10) 전은 VYM으로 채운다 — 새 자산을 그냥 넣으면 `dropna`가 기간 전체를 상장일 이후로 자른다. **계산 방식 변경 시 `tactical_backtest_key` 버전을 올려 캐시 무효화**

**세금 (`tax/`)**
- **세금 집계 함정**: 삭제 계좌도 포함한다(실제 소득·납입). 모의 계좌 판정은 `is_paper_account`(`uses_mock_trading` + 브로커 연동). 취득가는 현재 환율 환산이라 환차익이 빠진 추정이다(`OVERSEAS_FX_BASIS_NOTE`).
- `securities_transaction_tax.py` — 국내 주식 매도 거래세(순수). 세율은 **결제일(T+2) 연도** 기준, 표 `_RATES_BP`는 세율이 바뀌면 추가. ETF 제외는 종목명으로
- `tax_service.py` — 연도별 세금 추정·종합과세·건보 피부양자. 해외 실현손익은 직접 조회하지 않고 `overseas_realized_krw` 인자로 받음
- `overseas_realized_service.py` — 해외 실현손익. KIS 실전은 브로커, 그 외는 해외 SELL `TradeRecord`(KIS 실전 계좌 기록은 이중 집계 방지로 무시). sync 무효화는 종목 **또는 수량** 변화(`holdings_changed`). KIS 계좌는 **계좌별 짧은 세션**(토큰 발급이 commit — 요청 세션 공유 금지)
- `tax_action_service.py` — 절세 액션 플랜(조회·조합). 세법 수치 `_DEDUCTION_RULES` 연도별 테이블과 액션 빌더(순수)는 `tax_action_builders.py`, 해외 이익실현·손실수확·연말 귀속 마감일(12월 마지막 NYSE 거래일 − 2거래일)은 `tax_action_overseas.py`
- `pension_contribution_service.py` · `isa_service.py`(일반계좌 대비 절세액 — 국내상장 해외·채권형 ETF 평가이익은 과세(`is_taxable_domestic_listed_etf`), 시장 코드만 보면 KOSPI라 비과세로 샌다. 수기 누적손익 기준선 이후 가져온 **기준선 이전 날짜** 배당·이자는 수기 값에 이미 있어 뺀다 — 기준일이 날짜뿐이라 저장할 때도 `calc_isa_baseline_auto_pnl`로 같은 조건을 빼 짝을 맞춘다)

**알림 (`alerts/`)**
- `alert_service.py` — 공통 저장·조회·격리 루프(rollback 뒤 행 객체는 refresh 후 사용), `already_sent_alert_today`. 한 채널이라도 성공해야 발동 기록. 주가 알림 목표가는 `currency`대로 — 미국 종목 새 알림은 **USD**(원시가 `fetch_prices_batch`, 환율 무관), 국내·옛 해외 알림은 KRW(해외는 `fetch_prices_batch_krw(require_live_rate=True)`, 실환율 없으면 판정 건너뜀). 통화를 안 보내는 구버전 앱은 KRW. 체크 함수 re-export 없음
- `alert_inbox_service.py` — 수신함 조회·새 알림 수·확인 처리. 새 알림 = `UserSettings.alerts_seen_at` 뒤 이력(없으면 최근 7일). **새 발송·이력 경로는 `save_alert_history`에 푸시 `push_type`·`push_data`를 넘길 것**(리밸런싱 계획 이력은 `plan_execution._plan_push_data`) — 안 넘기면 수신함에서 눌러도 `alert_type`으로만 해석된다
- `exchange_rate_service.py` · `stock_price_service.py` · `calculator.py`(조건 판단)
- `market_signal_alert_service.py` — 등급 전환 즉시 알림 + 08:30 요약. `check_composite_signal`을 alert_check·diagnosis와 공유
- `_dispatch.py` — 이메일+푸시 2채널, 하나라도 성공하면 AlertHistory 저장. 단독 푸시는 `send_push_safely`(예외 로깅 후 삼킴). 발송 전 `claim_durable`로 선점하는 잡은 `commit=False` + `commit_after_send` — 커밋 실패가 예외로 올라가면 "안 보냄"으로 보고 선점을 풀어 재발송된다
- `tax_reminder_service.py` · `recommendation_drift_alert_service.py`(추천 변화 3%p↑ — 프론트와 임계값 동일)

**시장 신호 (`market_signal/`)**
- `market_signal_service.py` — 8종 지표 복합 점수. `get_confirmed_composite_level()`(hysteresis 2회)은 AUTO 게이트·알림 전용, raw는 배너용. 지표 조회는 `market_signal_indicators.py`, 점수는 `market_signal_scoring.py` — 외부는 `market_signal_service`에서 import. VIX·하이일드·금리커브는 수준 점수에 속도 가산(`momentum_points`)이 붙고 지표 상한 안에서만 쌓인다 **지표끼리 내부 호출하므로 patch는 `market_signal_indicators.*` 경로**
- `economic_indicator_service.py`(CPI)
- `market_outlook.py` — 즉시 매크로 등급 × QQQ·SPY·DIA 추세 폭 종합 판단(`GET /market-signals/outlook`). **표시 전용** — 자동 실행 게이트·전술 국면은 쓰지 않는다
- `technical_indicators.py`(순수, pandas는 함수 내부 import — 기동 시 로드 방지) · `technical_signal_service.py`(QQQ/SPY/DIA 6h 캐시. **정규장이 끝난 거래일 종가만** — `fetch_close_history`가 장중 일봉을 버리고, 캐시 키에 `last_completed_us_session`이 들어간다)

**기타**
- `factor_service.py` · `insight_service.py` · `portfolio_optimizer.py`(효율 분석의 현재·목표 위험-수익 위치 — 두 위치를 **같은 종목 집합의 추정치 한 벌**로 계산, 기대수익률은 종목별 자기 이력·공분산은 공통 주, `shrink_expected_returns`엔 % 단위로 넘긴다)
- `risk_service.py` — 진단 위험 지표. 종가를 **날짜로** 맞추고(국내·미국 휴장일 차이) 미국 상장은 환율을 곱해 원화 환산, 증권 계좌 예수금은 수익률 0 자산, 베타는 주간 수익률. 날짜 없는 수익률 list로 되돌리면 순번 정렬 버그가 돌아온다
- `estimation.py` — Ledoit-Wolf 공분산·James-Stein 기대수익률 축소(고정 노이즈분산 사용 — 표본분산 재사용 시 축소 상쇄 버그, 변동 0인 합성 현금은 축소에서 뺀다 — 넣으면 행렬이 NaN). `goal/goal_portfolio_optimizer`·`portfolio_optimizer` 공용이라 평면
- `action_items_service.py` — 홈 "지금 할 일" 최대 5건, 소스별 실패 격리. `REBALANCE_GROUP_ID`·`TIMING_LABEL`은 프론트(`api/dashboard.ts`·`rebalancingTiming`)와 같은 값. `RECOMMENDATION_DRIFT`는 **캐시에 있는 추천만**(`peek_drifted_portfolios` — 홈에서 계산 안 함), 적용한 추천 종류를 저장하지 않으므로 캐시된 추천 **모두와** 3%p 넘게 다를 때만. 세금 소스만 15분 캐시 — 세금 입력이 바뀌는 새 경로는 `invalidate_tax_action_items_cache`도 부를 것
- `usage_service.py` — 화면 사용 횟수 upsert(복합 PK `user_id·day·screen`, `count` 가산)·기간 요약. 키 형식은 `schemas/usage.SCREEN_KEY_PATTERN`(정해진 접두사만, 프론트 `utils/usageTracking`과 같게), 사용자·하루 키 `MAX_SCREENS_PER_DAY`(넘는 새 키는 버림)
- `scheduler_health_service.py` — 스케줄러 하트비트·중단 구간(`app_state` 전역 키 2개, 20분 이상 간격만 중단). **하트비트를 쓰는 비운영 서버만 키에 `:<app_env>` 접미사**(`state_keys`) — 공유 DB를 가리키는 로컬이 하트비트를 쓰면 운영 슬립을 가린다. `SCHEDULER_SCOPE` broker·off는 하트비트를 안 써서 운영 기록을 읽는다(`reads_production_record` — 제 키를 읽으면 "중단"이 상시 뜬다). 조회는 마지막 하트비트가 오래됐으면 진행 중 구간을 더한다(깨어난 직후 첫 기록 전 요청). 홈 `AUTOMATION_PAUSED`는 중단 구간이 AUTO 실행 기회를 통째로 삼킨 날이 있을 때만(`missed_auto_run_days` — 잡과 같은 tick 조건을 다시 세운다. 무료 플랜은 슬립이 상시라 "중단 있음"만으로 띄우면 늘 뜬다). 시작점은 알림 `auto_enabled_at`(AUTO 전환·재활성·실행 날짜/시각 변경 때 `rebalancing_alerts._apply_alert_fields`가 찍음, 없으면 `created_at`)
- `challenge_service.py` — 스트릭 단위는 "월 순입금>0"(목표액 수정해도 과거 스트릭 불변). `deadline_month`가 지나면 그 달까지만 세고(`is_expired`, status는 그대로) 독려·결산·배지 쿼리는 `not_expired_clause`로 거른다. **다음 달 1일 결산은 `compute_progress(as_of_month=지난달)`** — 오늘 기준이면 지난달 마감 챌린지가 이미 만료라 진행률이 비어 완료를 못 본다
- `dca_service.py` · `dca_cash_shortfall_service.py`(적립 자동매수 전 예수금 부족 판정, 잡·action-items 공유 — 원화·달러를 따로 비교하고 분할은 실행과 같은 규칙) · `backtest/`(`backtest_service.py` + `backtest_metrics.py` — 중간 상장 종목은 상장 전 비중을 현금으로 둔다(재정규화하면 상장일에 가짜 낙폭). 전부 원화 기준이고 목표의 현금 몫은 수익 0으로 남긴다(그런 목표가 있으면 현재 보유에도 예수금을 넣는다). 환율 기록 앞 구간은 **전 종목을** 함께 자른다. 계산이 바뀌면 `backtest_key` 버전을 올린다) · `dart_service.py`
- `fx_plan_service.py` — 환율 1년 위치와 해외 적립 필요 달러의 분할 환전 구간(**예측 아님**). 진입점·DB 조회·patch 대상은 여기, 순수 계산은 `fx_plan_position.py`(위치·구간)·`fx_plan_verdict.py`(판정 문구), 보유 달러 계산은 `fx_plan_holdings.py` — 옮긴 심볼은 그 모듈에서 import한다. 보유 달러는 **활성 증권 계좌 전체의 동기화 `deposit_usd`** — 로딩 경로에서 증권사 실시간 조회 금지. `WAITING_FX` 부족분은 **그 leg 실행 계좌 달러로만** 상쇄. 구간 알림은 `fx_plan_alerts.sync_fx_plan_alerts`(`source=FX_PLAN`) — **MANUAL 알림은 건드리지 않고**, 범위(`portfolio_id`/`fx_need_id`)끼리 서로 안 건드린다(`_in_scope`, 프론트 `utils/fxPlanAlerts`와 같은 규칙). 포트폴리오 계획끼리 목표 환율이 같으면 알림은 하나(`skipped_shared`). 링크 탭 이름은 프론트 `INVEST_PLAN_TABS`와 같아야 함. 판정(`verdict`)은 1·3·5년 가중 백분위 + 20일선 급등락이고 `FxPosition.level`로 "지금" 비중도 정한다(추가 환전도 같은 위치를 쓴다) — **거시 참고(달러인덱스·금리차)는 단계에 넣지 않는다**, 급함(대기 매수·7일 안 적립 부족)은 단계를 바꾸지 않고 `urgent_usd`로만
- `dip_buy_calculator.py`(순수) · `dip_buy_service.py` — 낙폭 추매 안내(**주문 없음, 포트폴리오와 무관**). 사용자당 여윳돈 하나를 지수별 규칙이 배분 %로 나눈다. ETF는 **대안 목록**(분할 아님) — 조회 경로에서 후보 시딩 금지. 회복 리셋 기준(`reset_threshold_pct`)이 도달 기준과 같으면 기준선 근처 종가마다 기록이 지워진다. 여윳돈 출처는 `dip_buy_reserve.py`(직접 입력 / 고른 계좌 현금 − 남겨둘 금액) — 계좌 모드는 **저장된 잔액만**(실시간 조회 금지, Actions 백업도 같은 경로), 완료 기록이 여윳돈을 깎지 않고 `done_at`이 그 계좌 잔액 기준 시각(브로커 `last_synced_at` — 달러를 넣은 계좌는 `deposit_usd_synced_at`과 이른 쪽, 수기 `manual_updated_at` 없으면 계좌 생성 시각 — 매일 다시 쓰는 스냅샷 시각 금지)보다 늦은 추매만 뺀다. **`manual_updated_at`은 사용자가 계좌 금액을 고칠 때만 찍는다**(수정 PUT도 값이 실제로 바뀐 경우만 — 모달은 안 고친 예수금도 보낸다) — 시세 재평가·보유종목 저장·nestlio 차액 반영이 찍으면 안 뺀 추매가 반영된 것으로 보인다. 사이클 기준액·완료 금액처럼 **저장되는 값**은 계좌 달러를 실환율로만(`live_usd_rate_for_stored_reserve`, 없으면 503) — 폴백 1300으로 저장하면 설정이 바뀔 때까지 남는다
- `fx_extra_need_service.py` — 추가 환전 항목(여행 등). **증권 계좌 달러로 상쇄하지 않는다**. 항목 알림은 `fx_need_id` **CASCADE**. `reserved_account_id`는 **계좌가 소프트 삭제라 FK SET NULL이 안 걸려 계좌 삭제 라우트가 직접 해제**. 보관 달러 차감은 **적립 환전 계획에만** 적용(총자산·리밸런싱·자동매수 현금은 그대로)
- `fx_gain_service.py` — 평균 환전 환율(메리츠·키움은 동기화 때 환전 내역 전체로 재계산 — 10일 넘게 지난 내역은 `app_state`에 확정 저장하고 그 뒤만 조회(90일마다, 비었으면 7일 뒤 처음부터 다시 — 부분 응답이 굳지 않게). 달러 없는 계좌는 읽지 않고, 평균이 있는데 내역이 비면 평균을 지킨다. 그 외 직접 입력 — `MANUAL`은 동기화가 덮지 않는다)과 환차손익. **총자산·평가손익에 더하지 말 것**(이미 현재 환율로 들어 있다). 실환율이 없으면 손익은 None. 동기화 쪽 호출(`_refresh_fx_rate_safely`)은 실패해도 rollback하지 않는다 — 계좌·스냅샷 객체가 만료돼 성공한 동기화가 깨진다
- `dividend/` — `fetcher.py`(폴백 체인 Naver(ETF 전용 — 404면 일반주라는 답. 일반주용 `summary` 주소는 없어졌고, `integration`의 배당은 특별배당이 섞여 쓰지 않는다. 배당월은 Yahoo 이력 우선 — Naver는 올해 **기준월**만 준다. 배당월 조회 실패(`None`)는 "이력 없음"(`[]`)과 달리 10분만 캐시 — `Ticker.dividends`는 연결 실패를 빈 이력으로 삼키므로 배당월은 `history(raise_errors=True)`로 받는다. Yahoo는 지급일 이력이 없어 지급월은 배당락일에 종류별 규칙(`payment_months` — 미국·국내 ETF·국내 일반주)을 적용하고 최근 1년 배당락만 본다 — 빈 배당월은 월별 예상 배당에서 그 종목을 통째로 뺀다) → yfinance → KIS ETF → KIS → DART → 정적), `sync_sources.py`, `orchestrator.py`(`get_ticker_dividend_summary`), `aggregator.py`, `calculator.py`(순수), `plan_service.py`, `drip_service.py`, `constants.py`, `_dividend_queries.py`, `ticker_label.py`(배당 `ticker`는 종목코드·이름은 `ticker_name` — 생성·수정은 `resolve_dividend_ticker`로. 옛 이름 행이 남아 종목별 합계의 이름→코드 정규화는 유지)
- `auth_service.py` — Supabase JWT 검증(JWKS, aud=authenticated) + 탈퇴 재인증. 자체 JWT 발급 없음
- `external_queries.py` — nestlio 전용 조회(멱등 조회, 월 순입금, 계좌 범위 XIRR) · `_settings_queries.py`

**알림 발송 채널 (`notifications/`)**
- `email_service.py` · `email_templates/`(`_shared`·`alerts`·`rebalancing`·`rebalancing_blocked`·`market_signal`·`reports`, `__init__.py` 전체 재노출) · `push_service.py`(폐기 토큰 별도 세션 삭제, 토큰은 기기 단위)
