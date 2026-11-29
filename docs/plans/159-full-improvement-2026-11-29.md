# 159 — 전체 개선 점검 (2026-11-29)

## 배경

158(목적 적합성 검토)은 "B 실검증이 끝날 때까지 새 '첫 감사'는 만들지 말자"고 제안했다. 그래서 이번 점검은 직전 계획만 다시 보는 감사가 아니다. 세 방향을 함께 봤다.
- 158 A·C·D와 후속 #349·#350의 첫 감사
- 백엔드: 보안·잡 신뢰성·데이터 정확성
- 프론트엔드·CI: 정확성·오류 상태·정리

`docs/remaining-tasks.md`에 이미 있는 항목과 "의도적으로 남긴 것"은 다시 올리지 않았다.

핵심 결과는 세 가지다.
1. 실버그 9건: 백엔드 5, 프론트 4. 이 가운데 두 건을 코드에서 직접 다시 확인했다.
   - 이메일 링크의 주문 승인 토큰이 `http_request` 로그에 평문으로 남는다.
   - 리밸런싱 알림 테스트 메일에 하루 발송 상한이 없다.
2. 158 C의 사용 계측이 부풀거나 고르지 않게 쌓인다. 이 데이터는 4~6주 뒤 정리 근거로 쓰기로 했으므로, 쌓이기 전에 바로잡아야 한다.
3. 158 A의 홈 "자동 실행 멈춤" 항목이 무료 Render에서는 거의 항상 뜬다. 그러면 경고로서 쓸모가 없다.

결과물은 이 계획서·README 행·배치별 PR이다.

## 배치 0 — 문서 (완료)
- 이 계획서를 썼다. `docs/plans/README.md`에 159 행을 추가한다.
- `docs/remaining-tasks.md`를 갱신한다.
  - P3-H에 `jobs/challenge_deposit_reminder.py`를 추가한다. 이 잡은 같은 claim 방식(savepoint 미커밋 INSERT → 발송 → 커밋)이라 커밋이 실패하면 다시 보낸다.
  - "사용자 단위 생성 개수 상한 없음"(계좌·포트폴리오·챌린지·전술·리밸런싱 알림)을 관찰 항목으로 적는다.

## 배치 A — 백엔드 실버그·보안 (마이그레이션 없음) — 구현(PR #351)

> 구현 결과: A1은 요청 로그 경로를 `redact_url_path`로, Sentry는 `before_send`(`scrub_event`)와 `before_send_span`(`scrub_span`)으로 가린다 — sentry-sdk 3.0에는 `before_send_transaction`이 없고 트랜잭션 대신 span이 따로 나간다. A2는 두 라우트가 `shared_limit(scope="rebalancing_alert_test")` 한 버킷. A4 미래 날짜 검증은 `_validators.NotFutureDate`로 합쳐 매매·입출금·nestlio가 같이 쓴다(patch 경로 `app.schemas._validators.today_kst`). A5는 소프트 삭제라 남아 있는 **기존 연결은 저장을 막지 않는다**(빼면 범위가 "전체 계좌"로 넓어질 수 있어 거부만 새 연결에), `_claim_target`도 활성 계좌만. A6 상한: 수기 포지션 500, 계좌 id 목록·순서 변경 200.
- **A1. 주문 승인 토큰이 로그에 남는다.** `app/main.py:162`의 `http_request` 로그가 `path=request.url.path`를 그대로 남긴다.
  - 그래서 `/rebalancing/plan-actions/{token}` 경로(`api/v1/rebalancing_plan_public.py`)의 원문 토큰이 로그에 찍힌다. DB에는 해시만 있으므로, 로그를 읽을 수 있는 사람은 SELL leg를 승인할 수 있다.
  - 수정: 로그에는 이미 계산하는 `_route_label(request)`를 쓰거나, 이 경로의 토큰 구간을 마스킹한다.
  - Sentry 요청 URL에도 같은 경로가 담기는지 확인한다. 담기면 `before_send`에서 마스킹한다(157의 Sentry 마스킹 패턴을 재사용).
  - 테스트: 로그 캡처에 토큰이 없어야 한다.
- **A2. 알림 테스트 메일에 하루 상한이 없다.** `api/v1/rebalancing_alerts.py:238`·`:389`는 `3/minute`만 걸려 있다.
  - `/settings/test-email`(`api/v1/settings.py:413`)과 같은 `3/minute;10/hour;20/day`로 맞춘다. 두 라우트가 한 버킷을 쓰도록 공유 한도를 검토한다.
- **A3. 인증 없는 `/stocks` 조회 3개.** `api/v1/stocks.py`의 `/search`·`/index-region`·`/exchange-rate`에 해당한다.
  - 기본 `rate_limit_key`가 서명을 검증하지 않은 JWT `sub`를 쓴다. 그래서 위조 토큰으로 한도를 우회해 Naver·Yahoo 호출과 executor를 소진시킬 수 있다.
  - 수정: `get_current_user` 의존성을 붙인다.
  - 먼저 로그인 전 화면(로그인·가입)에서 이 경로를 부르는 곳이 없는지 `frontend/src/api`에서 확인한다.
  - `limiter.py:61-62`의 주석을 새 동작에 맞게 고친다.
- **A4. 미래 날짜 입출금이 수익률을 왜곡한다.** `schemas/transaction.py`의 Create·Update와 `schemas/external.py:72`가 대상이다.
  - `schemas/trade.py`의 `_not_future` 검증기를 공용 검증기(`schemas/_validators.py`)로 옮겨 재사용한다. 오늘 날짜는 KST 기준이다.
  - 프론트 `TransactionForm.tsx`·`TransactionModal.tsx` 날짜 입력에 `max={localToday()}`를 넣는다.
- **A5. 삭제된 계좌가 포트폴리오에 연결된다.** `services/portfolio/portfolio_crud_service.py:43` `validate_owned_account_ids`에 `is_active` 조건을 추가한다.
- **A6. 요청 목록에 길이 상한이 없다.** 기존 패턴대로 `max_length`를 붙인다. 대상은 `api/v1/positions.py:100`의 `positions`, `schemas/asset.py:309` `account_ids`, `schemas/portfolio.py:51,68,87`이다.

## 배치 B — 프론트 실버그 — 구현(PR #352)

> 구현 결과: B1은 공용 `portfolioOverviewQuery`를 `fetchQuery`로(자산탭 `PortfolioPage`도 같은 정의). 후속(사용자 결정)으로 일부 계좌만 고른 포트폴리오는 그 계좌 보유로만 채운다 — 전체 조회 overview라 합산 제외 계좌만 고르면 보유가 비어 보인다. B2는 연속 3회 `idle`(시작 직후 기록 전 idle 한두 번은 기다림). B4는 `isFetchedAfterMount`로 편집·저장을 막는다.
- **B1. "현재 보유 종목으로 채우기".** `components/portfolio-analysis/UnifiedPortfolioEditor.tsx:297`이 `qc.getQueryData(portfolioOverview())`를 쓴다.
  - 이 캐시는 자산 › 투자현황 › 전체를 거쳐야 생긴다. 그래서 리밸런싱으로 바로 들어오면 "보유 종목 데이터가 없습니다"가 뜬다.
  - 수정: `await qc.fetchQuery(portfolioOverviewQuery…)`(기존 `queryOptions.ts` 재사용)로 바꾸고, 로딩 중에는 버튼을 비활성화한다.
  - 편집기에서 고른 계좌로 한정하는 것은 같은 PR에서 검토한다. 기존 동작과 범위가 다르므로 테스트를 먼저 쓴다.
- **B2. 전체 갱신 폴링이 끝나지 않는다.** `hooks/useSyncAllWatcher.ts`는 `idle`을 처리하지 않는다. 서버가 재시작돼 상태 기록이 사라지면 2초 폴링이 영영 계속된다.
  - 수정: `idle`이 연속 N회(예: 3회) 오면 종료하고 데이터를 무효화한다.
- **B3. 조회 실패가 "없음"으로 보인다.** 아래 세 곳에 오류 상태와 재시도를 넣고, `components.loadFailureNotShownAsEmpty.test.tsx`에 케이스를 추가한다.
  - `hooks/useAlertCrud.ts:23`이 `isError`를 버린다. 그래서 환율·주가 알림 목록이 사라져 보이고, 사용자가 중복 등록할 수 있다.
  - `PerAccountRebalancingAlertList`가 실패하면 모든 계좌를 "미설정"으로 표시한다. AUTO가 켜진 계좌에도 그렇게 보인다.
  - `useOptimizationSuggestions` → `MonthlyOptimizationCard`가 실패해도 "배당이 균등하게 분배되어 있습니다"를 보여 준다.
- **B4. 후보 ETF가 옛 목록으로 저장된다.** `GoalCandidateManagerModal.tsx:50-53`의 가드가 `isFetching` 중에도 저장을 허용한다. 그러면 백엔드가 방금 자동으로 추가한 ETF가 덮인다. 가드에 `isFetching`을 추가한다.

## 배치 C — 158 후속 (계측 신뢰도·홈 경고) — 구현(PR #353)

> 구현 결과: C1은 `useTrackToolUsage`를 없애고 펼칠 때 `trackUsage`. C2는 기본 보기를 직접 분석 실행 때 센다. C4는 접두사 패턴 + 사용자·하루 키 200개(`MAX_SCREENS_PER_DAY`), 프론트도 같은 접두사만 모은다. C5는 `missed_auto_run_days`가 잡과 같은 tick 조건을 다시 세워 그날 tick이 전부 중단 안일 때만 — 문구는 "서버가 멈춰 자동 실행이 빠졌어요".
- **C1. 도구 카운터가 "열려 있음"을 셉다.**
  - 대상: `TacticalBacktestSection.tsx:73`(열림 상태 localStorage 유지)과 `SavingsSimulatorCard.tsx:270`(마운트마다 셈).
  - 지금은 한 번 열어 두면 방문할 때마다 사용으로 집계된다. 사용자가 직접 열거나 실행한 순간에만 세도록 바꾼다.
- **C2. 분석 패널 보기 카운터.** `AnalysisPanel.tsx:115`는 기본 보기(리밸런싱 분석)를 세지 않고, 같은 보기를 다시 눌러도 센다. 보기가 바뀔 때만 세고, 첫 표시도 센다.
- **C3. 옛 URL이 이중·오기록된다.** `utils/usageTracking.ts`의 `screenKeyFromLocation`이 모르는 탭 값을 첫 탭으로 기록한다. 그 뒤 페이지가 `replace`로 URL을 고치면 같은 방문이 한 번 더 기록된다.
  - 수정: 모르는 값은 기록하지 않는다(정규화된 URL에서만 센다).
  - `atab=시장 신호 알림` 매핑을 확인한다.
- **C4. 화면 키 종류에 상한이 없다.** `POST /usage`(`schemas/usage.py`·`services/usage_service.py`)에 허용 접두사(`rebalancing:`·`plan:`·`assets:`·`tool:` 등) 검사를 넣는다. 필요하면 사용자·일별 키 개수 상한도 둔다.
- **C5. 홈 `AUTOMATION_PAUSED`가 늘 뜬다.**
  - 지금 조건은 "7일 안에 30분 이상 중단"이다(`services/action_items_service.py`). 무료 플랜은 15분 무요청이면 잠들기 때문에 이 조건이 사실상 항상 참이다.
  - 수정: **AUTO 실행 예정 시각(알림의 실행 시각·스케줄일)이 중단 구간 안에 들어가 실제로 실행을 놓친 경우**에만 띄운다.
    - 기존 `is_alert_execution_time`·`is_auto_schedule_day`를 재사용한다.
    - 깨운 요청 자체가 "진행 중 중단"으로 잡히는 경계도 함께 처리한다.
  - 설정 › 알림의 `AutomationHealthNote`는 지금처럼 전체 중단을 보여 준다.

## 배치 D — 신뢰성·정리 (위험 낮음) — 구현(PR #354)

> 구현 결과: D4는 `toLocaleString()` 47곳 전부. D2는 후속으로 sync-prices·nestlio 입금 테스트가 무효화 인자를 검사한다. 3초 재탭 확인은 후속으로 `useTapToConfirm` 하나로 합쳤다(3곳). 하지 않은 것: 환율 알림 쿼리 이동(이미 같은 키·같은 설정이고 `useAlertCrud`에 넘기려면 타입 캐스트만 는다), `holdings.ts` 배당 표시 포매터(반올림 vs `fmtKrwPrice` 절사 — 표시값이 바뀐다).
- **D1. 외부 HTTP 호출 중에 DB 커넥션을 잡고 있는 잡.** `jobs/dca_cash_shortfall.py:59`, `jobs/goal_achievement.py:186`이 해당한다. 발송 전에 `release_read_connection`이나 `commit()`으로 커넥션을 반납한다(124·125 패턴).
- **D2. 가격만 바뀌었는데 비싼 캐시를 지운다.** `api/v1/positions.py:241`(`sync-prices`)와 `api/v1/external.py:352`(nestlio 입금)가 `invalidate_asset_account_caches`를 기본값으로 부른다. 그래서 MVO·팩터·프론티어·리스크와 KIS 실현손익 캐시까지 지워진다. `positions_changed=False`를 넘긴다.
- **D3. CI fetch-depth.** `build-android.yml` checkout의 `${{ github.event_name == 'push' && 0 || 1 }}`는 항상 1이 된다(GitHub 표현식에서 `0`은 거짓으로 취급된다). `fromJSON`이나 문자열로 고친다.
- **D4. 숫자 형식이 기기 로캘을 따른다.** `utils/format.ts`의 `fmtKrw`·`fmtKrwPrice`와 형식 지정 없는 `toLocaleString()`을 `ko-KR`로 고정한다.
- **D5. 스크롤 한 번 효과가 스크롤 전에 완료 처리된다.** `RebalancingPage.tsx:128`과 `AnalysisPanel.tsx:92`는 ref를 먼저 세운 뒤 타이머를 건다. ref는 타이머 콜백 안에서 세운다.
- **D6. 정리.**
  - 어디서도 import하지 않는 export를 제거한다: `ACCOUNT_SORT_MODES`, `SCENARIO_SPREAD_PCT`, `foldIntoPortfolioGroups`, `buildTaxRecommendations`, `RELATIVE_THRESHOLD_OPTIONS`.
  - `ExchangeRateAlertSection`의 쿼리를 `queryOptions.ts`로 옮긴다.
  - `holdings.ts:25`는 `fmtKrwPrice`를 쓴다.
- 이번 범위에서 뺀 것과 그 이유:
  - CI 경로 필터: 필수 체크와 `checksPass` 배포가 얽혀 있다.
  - 3초 재탭 확인 훅 통합: 동작은 바뀌지 않고 정리만 된다.
  - `vercel.json` immutable 캐시 헤더: 실측 근거가 없다.

## 순서와 PR
- 0 → A → B → C → D 순서로 배치마다 PR을 낸다.
- 스택 PR이 머지된 뒤 force push는 거부되므로, rebase하지 말고 main 대상으로 다시 연다(메모리 규칙).
- A1·A2·A3·B1·B3·C5가 사용자 영향이 크다. 시간이 부족하면 이 여섯 건만 먼저 한다.
- 158 B(실계좌 검증)와 `us1_usage_daily` 운영 적용은 그대로 사용자 몫이다. C는 계측 데이터가 쌓이기 전에 들어가야 의미가 있으므로 us1 적용 전후 어느 쪽이든 먼저 머지하기를 권한다.

## 검증
- 공통(CI와 같은 기준)
  - `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov`: 91% 게이트를 통과해야 한다.
  - `cd D:\project\growlio\frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test`: 드라이브 문자는 대문자로 쓴다.
- 배치별 회귀 테스트
  - A1: 로그 캡처에 토큰 원문이 없다.
  - A2: 하루 상한에 걸리면 429가 난다.
  - A3: 비인증 요청은 401을 받는다.
  - A4: 미래 날짜는 422로 거부된다.
  - A5: 비활성 계좌를 넣으면 거부된다.
  - B1: 캐시가 비어 있어도 채우기가 성공한다.
  - B2: `idle` 3회 뒤 폴링이 끝난다.
  - B3: 실패 시 오류 문구가 뜬다.
  - C1~C3: `usageTracking`·`useUsageTracking` 테스트를 확장한다.
  - C5: 중단 구간이 실행 시각과 겹칠 때만 항목이 나온다.
- 실화면: `bash dev.sh --keep-port`로 띄워 확인한다.
  - 리밸런싱에 직접 진입한 뒤 "보유 종목으로 채우기"가 동작한다.
  - 알림 목록 API를 막았을 때 오류 상태가 보인다.
- 마이그레이션은 없다(C4가 스키마 검사만 하면 그대로 없다).
- 파일 추가·삭제가 생기면 `backend/CLAUDE.md`·`frontend/CLAUDE.md` 목록을 갱신한다.
