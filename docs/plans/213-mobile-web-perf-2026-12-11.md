# 계획 213 — 모바일 웹 로딩 속도 5차 (첫 실행·복귀·탭 이동)

> **상태 (2026-12-11)**: 배치 0·A·B·C 구현, D는 조건부 그대로(`remaining-tasks` P3-F). 실측(배포 전후 콜드·복귀·탭 이동)은 대기.
>
> 계획과 달라진 점
> - A2 `dividend_pending`은 선택 필드라 옛 persist 캐시와 호환 — `PERSIST_CACHE_BUSTER`는 올리지 않았다. 배당 값은 홈 "배당 목표" 칩에서만 쓰여 그 칩만 "예상 배당 계산 중"으로 보인다. 재조회는 15초 간격, 같은 쿼리 갱신 20회까지
> - A3은 "가져오기 경로에서 항상 `positions_changed=False`"가 아니라 **배당 행이 바뀌지 않았을 때만** 종목별 배당 캐시를 남긴다 — 그 캐시는 올해 받은 배당(`received_krw`)도 담아 배당이 바뀌면 지워야 한다
> - A4는 기술적 신호를 즉시 예열에 남겼다 — 홈 "지금 할 일"의 낙폭 추매가 쓴다. 환율 1년 일봉·전술 틸트만 20초 뒤
> - B3 preconnect는 정적 태그 대신 `main.tsx`에서 **저장 세션은 있는데 토큰이 만료된 부팅에만** 단다(유효 토큰 부팅은 Supabase를 바로 부르지 않는다)
> - B5 홈 `marketSignal` 지연은 하지 않았다 — persist 대상이고 응답이 가볍다
> - C3 모바일 배당 펼침 시 조회는 하지 않고, 배당 조회를 overview 응답 뒤로만 미뤘다(콜드 서버에서 외부 배당 체인이 overview와 다투지 않게)
> - C5 배너는 레이아웃을 흔들지 않게 그대로 두고 **탭 진입 시 배너 쿼리를 선발화**. `dcaAnalysis` 탭 게이팅·`GoalTimelineCard` 추천 조건은 바꾸지 않았다(목표 편집·"더 빨리 달성하려면?" 노출 규칙이 그 응답에 묶여 있다)
> - C6 `accountsReady` 대기는 분석 범위를 위해 유지 — 실행 탭 청크만 관리 탭 청크와 함께 받는다(계좌 목록은 탭 prefetch·persist로 대부분 즉시)

## Context

사용자는 **모바일 웹(브라우저, Vercel 배포)**으로 쓰고, **앱을 처음 열 때·돌아올 때·탭을 옮길 때** 모두 느리다고 느낀다.
이전 성능 라운드(72·102·125·151 0·A·B)는 효과를 실측하지 못했고, 151 배치 C·D·B2는 `remaining-tasks` P3-F로 보류돼 있다.
2026-11-24 이후 기능(197·200·203·208·212 등)은 평소 경로에 외부 HTTP를 거의 더하지 않았다. 따라서 이번 대상은 새 기능이 아니라 **구조적 대기 구간**이다.

| 상황 | 원인(코드 근거) |
|---|---|
| 첫 실행 | ① Render 이미지가 `.pyc` 없이 떠서(`Dockerfile:8,20`) 깨어날 때마다 import를 0.1 CPU로 다시 컴파일한다<br>② 콜드 `/dashboard`가 배당 외부 체인을 동기로 기다린다(`asset_aggregator.py:318`, B2)<br>③ 토큰이 만료된 콜드 부팅은 SDK 로드 → 갱신 → 첫 API가 직렬로 이어진다(`client.ts:23,73`)<br>④ `/assets/*` 정적 청크에 장기 캐시 헤더가 없다(`vercel.json`) |
| 복귀 | `client.ts:76`이 만료된 `cachedToken`을 그대로 보낸다 → focus refetch 여러 개가 401 → refresh → 재시도로 왕복이 3번 생긴다 |
| 탭 이동 | ① BottomNav에 청크·데이터 prefetch가 없다<br>② 자산 탭은 lazy가 2단이다(`AssetsPage.tsx:9-10`)<br>③ 투자현황은 overview 하나가 페이지 전체를 막는다(`PortfolioPage.tsx:250`)<br>④ 계획 탭은 dca-analysis 응답을 기다린 뒤에야 배너 쿼리 5개를 시작한다(`InvestPlanPage.tsx:240`)<br>⑤ 리밸런싱 포트폴리오 탭은 분석까지 4단 폭포다(`useAnalysisState.ts:205`)<br>⑥ `dailyChanges` 키가 overview 프리픽스 아래에 있어 Yahoo 조회 내내 로딩바가 뜨고, 동기화 무효화마다 다시 조회한다(`queryKeys.ts:9`) |

**목표**: 같은 데이터를 더 일찍, 덜 직렬로 받는다. 계산 결과는 바뀌지 않는다. 마이그레이션은 없다.

착수 시 `docs/plans/213-mobile-web-perf-2026-12-11.md`로 옮기고 `docs/plans/README.md` 표에 행을 추가한다. 브랜치는 `perf/213-mobile-web`이고, PR은 배치 단위 스택으로 올린다.

---

## 배치 0 — 계측 (먼저, 작게)

효과를 숫자로 비교할 수 있게 한다. 기존 `StepTimer`와 `scripts/summarize_timing_logs.py`를 재사용한다.

- **백엔드**
  - `main.py` lifespan: 기동 시각을 기록하고, 첫 요청 응답 때 `cold_start_first_request`(`since_boot_ms`, path)를 한 번 남긴다.
  - `asset_aggregator.get_home_dashboard`: 부가 필드(어제보다, lite overview, 예상월)에 `StepTimer`를 단다.
- **프론트**
  - `main.tsx`: `performance.now()` 기준 첫 `/dashboard` 응답 시각과 persist 복원 시각을 기록한다.
  - 기록은 `useUsageTracking` 전송에 얹지 않는다. 개발 모드 console과 Sentry breadcrumb만 쓴다.
- **기준선 기록**: 배치 A·B 전후로 주말 콜드 1회와 평일 웜 1회를 잰다. 대상은 Render 로그의 `/dashboard` `duration_ms`·`dividends_ms`, 그리고 모바일 Chrome 원격 디버깅 네트워크 타임라인이다.

## 배치 A — 첫 실행: 서버 콜드 스타트

1. **바이트코드 컴파일** (`backend/Dockerfile`)
   - builder: `UV_COMPILE_BYTECODE=1 uv sync ...`
   - runtime: `COPY . .` 뒤에 `RUN python -m compileall -q app`
   - `PYTHONDONTWRITEBYTECODE=1`은 유지한다. 쓰기는 막혀도 미리 만든 `.pyc`는 읽는다.
   - CI `docker-build` 잡으로 이미지 크기와 스모크를 확인한다.
2. **B2: `/dashboard`에서 배당 대기 분리** (151 보류분)
   - 홈 응답은 배당 단계를 캐시가 있을 때만 채운다. 미스면 `dividend_pending: true`와 함께 null로 내려 주고, 계산은 `asyncio.create_task`로 데운다. single-flight는 기존 `inproc_lock`을 쓴다.
   - 프론트 `HeroSummaryCard`와 배당 표시는 `dividend_pending`이면 그 칸만 스켈레톤으로 두고, 15초 뒤 `/dashboard`를 한 번 다시 받는다.
   - **공용 `get_dashboard_summary`(챌린지·인사이트·nestlio)는 바꾸지 않는다.** 홈 경로 `get_home_dashboard`에서만 분리한다(services/CLAUDE.md 규칙).
   - 응답 필드를 추가하므로 persist 호환을 위해 `PERSIST_CACHE_BUSTER`를 올린다.
3. **203 가져오기 무효화 축소**
   - `cache_invalidation.invalidate_transaction_caches`의 가져오기 경로에서 `invalidate_dividend_caches(positions_changed=False)`를 부른다. 이러면 실수령 집계만 지우고 `dividend:by-ticker` 24시간 외부 체인 결과는 남는다.
   - 위치는 `transaction_import_service` 호출부다.
4. **예열이 첫 요청과 겹치지 않게**
   - `startup_warmup`에서 Yahoo 일봉 계열(기술적 신호, 환율 1년, 틸트 입력)만 기동 후 20초 지연시킨다. 환율과 JWKS는 즉시 받는다.
   - `_yf_download_lock`은 건드리지 않는다(계획 79).

## 배치 B — 첫 실행·복귀: 프론트 인증·부팅

1. **만료 임박 토큰 선갱신** (`api/client.ts`, `lib/storedSession.ts`)
   - `cachedToken`과 함께 `expiresAt`을 캐시한다. `readValidStoredToken`이 만료 시각도 돌려주게 하고, `onAuthStateChange`에서도 갱신한다.
   - 요청 인터셉터에서 만료 60초 전이면 공유 promise 하나로 `refreshSession`을 하고, 그동안 다른 요청은 같은 promise를 기다린다. 기존 401 큐 로직은 폴백으로 둔다.
2. **SDK 로드 지연**
   - 저장 토큰이 유효하면 `initialTokenReady`(`client.ts:23`)와 `authStore.checkAuth`(`authStore.ts:205`)의 `getSupabase()`를 `requestIdleCallback`(폴백 `setTimeout` 1.5초)으로 미룬다.
   - 토큰이 없거나 만료면 지금처럼 즉시 로드한다.
   - `lib/sentry.ts`의 idle 패턴을 재사용한다.
3. **`index.html` preconnect**: `VITE_SUPABASE_URL` 도메인에 `<link rel="preconnect" crossorigin>`을 둔다. Vite `%VITE_SUPABASE_URL%` 치환을 쓴다. CSP `connect-src`에 이미 있는지 `vercel.json`에서 확인한다.
4. **정적 청크 장기 캐시** (`frontend/vercel.json` headers)
   - `/assets/(.*)`에 `Cache-Control: public, max-age=31536000, immutable`을 준다. 파일 이름이 해시라 안전하다.
   - `index.html`과 `sw.js`는 지금처럼 재검증한다.
5. **잔손질**
   - `prefetch.ts`에 `portfoliosQuery`를 추가한다.
   - `RecentTransactionsCard`는 `useInView` rootMargin을 0으로 하고, portfolios가 도착한 뒤에 마운트한다.
   - `marketSignal` 홈 조회는 ActionItemsCard가 보일 때 시작한다.
   - 환율 5분 폴링은 그대로 둔다(웹, 134 회귀 위험).

## 배치 C — 탭 이동: 폭포 제거·prefetch

1. **BottomNav 선행 로드** (`components/layout/BottomNav.tsx`, `constants/nav.ts`)
   - `onPointerDown`·`onFocus` 시점에 해당 라우트의 `import()`를 호출해 청크를 미리 받는다. App.tsx lazy와 같은 함수를 export해 공유한다.
   - 같은 시점에 탭별 핵심 쿼리를 `queryClient.prefetchQuery`로 받는다. 목록은 `api/prefetch.ts`에 `prefetchForTab(path)`로 둔다.
     - 자산: accounts, overview all
     - 계획: settings, dcaAnalysis
     - 리밸런싱: portfolios, accounts, marketSignal
   - 앱이 유휴 상태가 되면 나머지 탭 청크를 `requestIdleCallback`으로 받는다. 데이터는 받지 않는다.
2. **자산 탭 2단 lazy 해소** (`pages/AssetsPage.tsx`): AssetsPage 모듈 평가 시점에 현재 `?tab=` 하위 페이지 import를 시작한다. 1번 preload에도 포함한다.
3. **투자현황 부분 렌더** (`pages/PortfolioPage.tsx:250-270`)
   - 계좌 선택, 갱신 버튼, 하위 탭, 실패 배너는 `accounts`만 있으면 바로 그린다. overview 의존 영역만 `SkeletonCard`로 둔다.
   - `dividendPositions`는 모바일에서 배당 정보를 처음 펼칠 때 `enabled`가 켜지게 한다. 데스크톱 표는 지금처럼 즉시 받는다.
4. **`dailyChanges` 키 분리** (`constants/queryKeys.ts:9`)
   - 키를 `["daily-changes"]`로 옮긴다.
   - `usePortfolioTabFetching`의 상단 바 판정에서 빼고, `queryInvalidation.invalidateSyncData`에는 명시적으로 추가한다. 이러면 동기화 후 갱신은 유지되고 로딩바는 붙잡지 않는다.
   - 15분 서버 캐시와 같게 `staleTime: FIVE_MINUTES`를 확인한다.
5. **계획 탭 폭포 제거** (`pages/InvestPlanPage.tsx`, `hooks/useGoalSettings.ts`, `GoalTimelineCard`)
   - `AutoInvestStatusBanner`는 `dcaPending` 스켈레톤 밖으로 빼서 즉시 마운트한다.
   - `dcaAnalysis`는 적립 계획 탭에서만 `enabled`로 받는다. 다른 탭에서 쓰는 값이 있는지 착수 시 확인한다.
   - `goalRecommendationOverall`은 "더 빨리 달성하려면?"을 펼쳤을 때만 받는다. `acceleration_scenarios.length === 0` 조건은 빈 상태 문구로 대체한다.
6. **리밸런싱 포트폴리오 탭** (`useAnalysisState.ts:205-226`, `RebalancingPage.tsx:309`)
   - `PortfolioExecutionTab` 청크를 `RebalancingPage`가 마운트될 때 preload한다.
   - analyze가 `accountsReady`를 기다리는 이유를 착수 시 확인한다. 계좌 필터 기본값만 필요하다면 portfolios와 accounts를 병렬로 받고, 둘이 다 오면 즉시 시작하게 한다.
   - 모듈 캐시 구조는 유지한다(바꾸면 범위가 커진다).
7. **persist 직렬화 완화** (`main.tsx:59-66`): throttle을 2초에서 5초로 늘린다. 대상에서 `portfolio-overview/all`을 빼지는 않는다. 재방문 즉시 표시가 더 크다.

## 배치 D — 조건부 (배치 0 기준선이 서버 병목을 가리킬 때만)

151 배치 C 중 효과가 큰 것만 한다.
- overview single-flight: `portfolio_service.build_portfolio_overview`에 `inproc_lock`을 쓴다.
- `get_drift_summaries` 짧은 캐시
- action-items 결과 캐시

동등성 테스트를 먼저 작성한다. 이 배치에 들어가지 않으면 `remaining-tasks` P3-F에 그대로 남긴다.

---

## 재사용할 것

- `core/timing.StepTimer`, `scripts/summarize_timing_logs.py`, `utils/inproc_lock`, `core/database.release_read_connection`
- `api/prefetch.ts`(유일한 프리페치 목록), `api/queryOptions.ts` 공용 쿼리, `utils/queryInvalidation.invalidateKeys`
- `lib/sentry.ts` idle 지연 패턴, `hooks/useInView`, `common/SkeletonCard`

## 지키는 제약

- 홈 전용 필드는 `get_home_dashboard`에만 둔다. 공용 요약은 건드리지 않는다.
- `_yf_download_lock`은 유지한다. 151 A7·A12(환율 폴링, 환전 프리페치)는 계속 제외한다.
- 무효화는 `queryInvalidation.ts`를 통해서만 한다. queryKey는 `QUERY_KEYS`에서만 가져온다.
- persist 응답 형태가 바뀌면 `PERSIST_CACHE_BUSTER`를 올린다.
- 파일을 추가하면 해당 `CLAUDE.md` 목록을 갱신한다. hooks와 components 문서의 함정 항목도 갱신한다(dailyChanges 키 위치, BottomNav preload).

## 검증

- **자동**
  - `make lint`, `make typecheck`, `make test-backend-cov`(91%), `make test-frontend`. Windows에서는 대문자 경로 `D:\project\growlio\frontend`에서 실행한다.
  - 추가할 테스트:
    - `client.ts`: 만료 임박 시 선갱신하고, 동시 요청이 갱신을 1회만 하는지
    - `get_home_dashboard`: 배당 캐시 미스 시 `dividend_pending`이고 백그라운드 태스크가 1개인지
    - 가져오기 무효화: `dividend:by-ticker`가 보존되는지
    - `prefetchForTab` 키 목록
    - InvestPlan: 배너가 dca 대기 중에도 마운트되는지
    - dailyChanges 키 이동 후 sync 무효화에 포함되는지
- **이미지**: CI `docker-build` 통과를 확인하고, 이미지 안에서 `.pyc`가 있는지 확인한다(`find /venv -name '*.pyc' | head`).
- **실측** (사용자와 함께)
  - 배포 전후 주말 콜드 진입 시 Render 로그 `cold_start_first_request`와 `/dashboard duration_ms`를 비교한다.
  - 모바일 Chrome 원격 디버깅으로 비교할 항목:
    - 첫 실행: 첫 `/dashboard` 완료 시각
    - 복귀: 1시간 이상 둔 뒤 401 건수가 0인지
    - 탭 이동: 탭 탭 → 첫 데이터 표시
  - 결과는 계획서에 기록한다.
- `make dev`로 로컬 화면 확인: 홈 배당 칸 스켈레톤 → 채워짐, 투자현황 부분 렌더, 계획 탭 배너가 즉시 뜨는지.
