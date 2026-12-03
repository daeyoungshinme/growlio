# Frontend CLAUDE.md

> 파일 목록은 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다. 설계 경위·변경 이력은 `docs/plans/`와 git log에 있다 — 여기에 다시 쓰지 말 것.

## Commands

```bash
cd frontend && npm ci                 # package-lock 기준(= make install-frontend, CI와 동일). 의존성 추가 때만 npm install
cd frontend && npm run dev            # localhost:5173, /api/* → localhost:8000 프록시
cd frontend && npm run build          # tsc -b && vite build
cd frontend && npm run typecheck      # tsc --noEmit(앱) + -p tsconfig.test.json(테스트 포함, 같은 엄격도·noUncheckedIndexedAccess on) — build의 tsc -b는 앱만 본다
cd frontend && npm run lint           # eslint src
cd frontend && npm run format         # prettier --write src  (검사만: format:check — CI·make lint와 동일)
cd frontend && npm run test           # vitest run
cd frontend && npm run test -- src/utils/__tests__/format.test.ts
cd frontend && npm run test:watch
cd frontend && npm run generate:icons # public/favicon*.svg → 웹 아이콘·Android 런처/스플래시 PNG 재생성 (sharp)

# Android (Capacitor)
cd frontend && npm run cap:sync       # 웹 빌드 → Android 동기화
cd frontend && npm run cap:android    # Android Studio 열기
make build-android-debug / build-android-release
```

### Environment (`frontend/.env`, `.env.example` 참고)

키 목록은 `.env.example`. 함정만:

- `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` — 없으면 Supabase 클라이언트 초기화 실패
- `VITE_API_DOMAIN` — 네이티브 앱의 절대 API URL 도메인 (웹은 상대 `/api`, Vite 프록시는 `VITE_DEV_BACKEND_PORT`)
- 소스맵 업로드 토큰(`SENTRY_AUTH_TOKEN` 등)은 CI/배포 전용 — `.env`에 넣지 않는다

---

## Architecture (`frontend/src/`)

- **Import**: 새 코드는 `@/` alias (`@/* → src/*`).
- **상태 관리**: 서버 데이터 → React Query, 순수 클라이언트 전역 상태 → Zustand(`stores/`: `authStore`, `themeStore`, `syncStore`, `pushNotificationStore`).

### 라우트 (`src/App.tsx`, 인증 필요 라우트는 `PrivateRoute` 하위)

- 인증: `/login`, `/register`, `/forgot-password`, `/reset-password`, `/auth/callback`(이메일 인증 랜딩, 인증 불필요)
- `/rebalancing/plan-confirm?token=` — 이메일 링크 전용 매수 취소/매도 승인(인증 불필요)
- `/dashboard` — 홈
- `/assets` — 단일 라우트, `?tab=` 투자현황/계좌관리 (`ASSETS_TOP_TABS`). 계좌관리 `?atab=` 기본은 증권계좌(`ASSET_MANAGEMENT_TABS[0]`)
- `/invest-plan` — `?tab=` 적립 계획/환전/배당 계획/절세/챌린지
- `/settings`, `/settings/notifications` — 각 기능의 편집 UI는 해당 페이지에 있고 설정 탭엔 요약 + 딥링크만. 알림 설정 `?atab=`은 URL 동기화, 단 `atab=시장 신호 알림`(`MARKET_ALERT_SECTION`)은 탭이 아니라 시장 모니터링 카드를 펼치는 값(발송된 링크 호환)
- **탭 계층**: 페이지 1단 = pill, 2단 = underline, 3단 = segmented. 4단 이상 금지 — 더 필요하면 select나 접기로
- `/rebalancing` — `?rtab=` 진단/포트폴리오/목표 조정/이력, 목표 조정 안 `?gmode=` 추천/전술. **`목표 조정` 탭은 화면에 "비중 조정"으로 보인다**(`REBALANCING_TAB_LABELS` — URL 값은 백엔드 링크·구버전 앱 호환으로 유지, 문구에는 "비중 조정"). **링크는 반드시 `utils/rebalancingUrl.ts`의 `rebalancingUrl()`로**, 페이지 내부 URL 상태는 `hooks/useRebalancingUrlState.ts`
- `*` → `/dashboard`. `/market`·`/portfolio`·`/asset-management`·`/trend`는 없음. `BottomNav`(`constants/nav.ts`)는 5탭
- 새 페이지는 `App.tsx`에 `<Route>` 등록 필수

### 데이터 흐름

```
api/client.ts (axios + Supabase access token 첨부 + 401 시 refreshSession 후 재시도)
  └── api/{도메인}.ts → React Query useQuery/useMutation → Page
```

- `api/retryPolicy.ts` — 전역 쿼리 재시도(`main.tsx`). 네트워크·타임아웃·5xx·429만 1회, 4xx는 즉시 실패.
- `api/fetchAllPages.ts` — skip/limit 목록을 끝까지 받는다. **목록 전체를 걸러 쓰거나 합계를 내는 화면은 이걸로** — 기본 limit(100)만 받으면 합계가 조용히 줄어든다.

- **인증**: 로그인·가입·갱신은 전부 Supabase Auth. 백엔드는 JWKS 검증만 — 별도 "백엔드 JWT" 없음.
- `lib/supabase.ts` — `await getSupabase()`로 지연 로드(supabase-js ~200KB). **동기 `supabase` export 없음.** 토큰 첨부·갱신은 `api/client.ts` 소관. 세션은 localStorage 평문 — 쿠키 전환 보류 결정은 `docs/plans/28-localstorage-token-decision.md`.
- `lib/storedSession.ts` — 저장된 `sb-*-auth-token`을 SDK 없이 동기로 읽어 부팅 시 토큰 시드.
- `lib/sentry.ts` — 지연 초기화. **앱 코드는 `@sentry/react`를 직접 import 금지**(엔트리 청크로 다시 끌려옴). 메일 링크 승인 토큰(`plan-confirm?token=`·`/plan-actions/`)은 `lib/sentryScrub.ts`가 이벤트·트랜잭션·breadcrumb에서 가린다(백엔드 `redact_url_path`와 같은 규칙). Referer로는 애초에 안 나가게 `Referrer-Policy: strict-origin` — `vercel.json` 헤더와 `index.html` meta(SW precache 응답엔 헤더가 없다) **둘 다** 같은 값으로
- `lib/serviceWorker.ts` — 웹에서만 SW 등록, Capacitor에선 해제.
- `context/ExchangeRateContext.tsx` — 환율을 컨텍스트로 공유. 컴포넌트는 컨텍스트 훅을 직접 쓰지 말고 `useExchangeRate()`로 읽는다. 환율을 함께 받는 다른 응답(환전 계획 등)은 `utils/sharedUsdRate.syncSharedUsdRate`로 전역 환율을 맞춘다(실환율·더 새로운 값만).
- `asset_type_allocation`은 백엔드가 전 유형을 주고 PortfolioPage가 STOCK만 필터 — 의도된 동작.
- 홈은 `/dashboard` 하나로 주식 평가손익(`stock_pnl`)·목표 달성 예상월(`goal_expected_month`)까지 받는다 — lite overview·적립 분석을 홈에서 다시 조회하지 말 것.

### 컴포넌트

디렉토리: assets, backtest, common, dashboard, invest, layout, portfolio, portfolio-analysis, rebalancing, settings, tax. 최상위 `ErrorBoundary.tsx`, `Toaster.tsx`(`growlio:toast` 이벤트 구독).

**`common/`** (추가/삭제 시 갱신): `AccountActionsMenu`(⋯ 메뉴), `AmountUnitButtons`, `BiometricGuard`, `Button`, `CollapsibleCard`(카드 전체, controlled), `CollapsibleSection`(카드 내부 경량), `ConfirmModal`, `EditableNameField`, `EmptyState`, `FormInput`, `Modal`(+`ModalBody`·`ModalFooter`), `OfflineBanner`, `PageLoadError`, `PageLoader`, `PriceCell`, `SkeletonCard`, `SkeletonStatBox`, `SuggestionDropdown`, `MiniDonut`(홈이 recharts 청크 없이 그림), `Tabs`, `ToggleRow`(설정 목록은 이것), `SegmentedControl`(2~4개 택일 — 칩 버튼 직접 만들지 말 것), `InfoTip`(hover 전용 툴팁 금지), `TopLoadingBar`, `TreemapCell`

- `Modal`은 스크롤을 두지 않는다 — **긴 본문은 `ModalBody`로 감싸고**(여백은 `className` 대신 `padding`), **입력 폼의 저장 버튼은 `ModalFooter`에**(본문 끝이면 모바일 키보드에 가려짐, `<form id>` + 버튼 `form=`).

**`layout/`**: `RefreshContext`, `AppLayout`(로그인 후 셸 — 모달 열림 판정은 `hasOpenModal()`(`useModalBehavior`), body overflow로 추정 금지), `AuthLayout`(AppLayout 밖 전체 화면 — 인증·딥링크 확인 페이지는 이걸로 감싸야 safe-area·dvh가 잡힘), `Sidebar`, `BottomNav`

- `BiometricGuard` — Android 생체 인증 게이트. **UI 게이트일 뿐 보안 경계 아님**(캐시된 JWT로 API 호출은 막히지 않음).
- `OfflineBanner` — 오프라인 안내. SW는 앱 셸(html·js·css)만 precache하고 API 응답은 캐시하지 않는다(오프라인 데이터는 쿼리 persist 캐시). `globPatterns`에서 js·css를 빼면 배포 후 옛 html이 사라진 청크를 가리켜 부팅이 멈춘다.

**주요 화면 컴포넌트 — 진입 지점과 함정만**

- `dashboard/ActionItemsCard` — 홈 "지금 할 일"(`GET /dashboard/action-items`). **홈에서 리밸런싱을 다루는 유일한 카드**(REBALANCE 행 + 시장 신호 배지). 배지 상수 `utils/marketSignalBadge.ts`, 우선순위·마감 라벨 `utils/actionPriority.ts`(둘 다 공용).
- `tax/{IsaMaturityCard,PensionContributionCard,HealthInsuranceRiskCard}` — 계획탭 › 절세의 `TaxLimitsSection`이 렌더(건보 카드는 항상). ISA 카드 앵커 `#isa-status`는 백엔드 절세 CTA 링크와 같아야 함.
- `tax/TaxTabContainer` — 계획탭 "절세"(절세 화면 컴포넌트는 전부 `tax/`)(`?taxTab=`, `?taxAccount=`). 옛 `/assets?portfolioTab=세금` 링크는 `utils/legacyTabRedirect.ts`가 옮김.
- `dashboard/AllocationHistoryCard` — 홈 "자산 추이" + 자산탭 투자현황(계좌를 고른 경우만, `accountId`·별도 storageKey·기본 접힘). 접힌 동안 차트 청크·이력을 받지 않는다
- `portfolio/AllocationCard` — 자산탭 비중 분석(국내/해외·지수). 하위 뷰 `portfolio/allocation/`. 종목별 비중은 아래 보유 종목 목록(비중 열·비중순)이 담당 — "종목" 보기를 다시 만들지 말 것.
- `assets/AccountHistoryTab` — 계좌관리 "내역"(`?history=` 현금 흐름/매수 내역).
- `rebalancing/GoalAdjustTab` — 목표 조정(추천·전술 서브탭). 상단 포트폴리오 선택기는 **전술 모드만**, 추천은 `RecommendationCard` 적용 영역 select에서 고름 — 선택은 둘 다 URL `portfolioId` 공유. 콘텐츠 ErrorBoundary/Suspense는 **`key={mode}`로 모드마다 새 경계** — React Router v7이 URL 변경을 `startTransition`으로 감싸 공유 경계면 이전 모드 화면이 남는다.
- `rebalancing/TacticalAllocationTab` — 전술 배분. 적용은 `POST /tactical/{id}/apply`(**주문 없음**) 후 포트폴리오 탭 실행 흐름으로. 차트 지표는 이 탭이 아니라 진단 탭. **설정 upsert는 항상 현재 `tilt_shift_pct`·`dip_shift_pct`·`use_macro`를 함께 보낸다**(생략 시 서버 기본값으로 덮임).
- `rebalancing/RecommendationCard` — 목표 역산 추천. 콜드 계산이 수십 초라 **카드 전체를 막지 않고 결과 영역만 로딩**. `RebalancingPage`가 같은 queryKey로 미리 발화.
- **자동화 설정 모달(`RebalancingAlertModalRouter`)의 호스트는 `PortfolioManageTab` 하나뿐** — 다른 진입점은 `portfolioId=<id>&openAlert=1`(`openAlert=dca`는 적립식 자동매수 프리셋) URL 파라미터로 요청. 모달을 직접 마운트하지 말 것.
- `invest/ChallengeSection` — 챌린지 탭. 홈 요약 `dashboard/ChallengeProgressCard`, 네비 빨간 점 `useChallengeNudge`(챌린지 목록으로 판정 — 기준일 20일은 백엔드 `_NUDGE_DAY_OF_MONTH`와 같게).
- `invest/GoalSettingWizard` — 목표 최초 설정 6단계 마법사(`InvestPlanPage`의 재설정 모달과 별개).
- `invest/FxPlanCard` — 계획 › 환전 탭(`GET /invest/fx-plan`). 구간 알림은 `syncFxPlanAlerts`로 한 번에 맞춘다(서버 규칙은 백엔드 `fx_plan_service`). 알림 등록 상태 `utils/fxPlanAlerts.planAlertState`는 **범위(`portfolioId`/`fxNeedId`)를 넣어 비교** — 항목 알림은 `portfolio_id`가 null이라 범위 없이 비교하면 적립 계획 알림으로 센다. `InvestPlanPage`가 `FX_PLAN_DEFAULT_MONTHS`로 프리페치하므로 카드 기본 기간과 맞출 것. 하단 `FxExtraNeedsSection`(추가 환전)은 상태 분기 밖 — 해외 포트폴리오가 없어도 보인다. 보관 계좌가 적립 계획 보유 달러를 줄이므로 `invalidateFxExtraNeedData`가 `fxPlanBase`도 지운다.
- `invest/DipBuyCard` — 적립 계획 탭 "낙폭 추매 안내"(주문 없음). ETF 목록은 **대안**(하나만 산다), 후보가 추천 등록 후보라 `invalidateGoalRecommendationData`도 이 카드를 지운다. 앵커 `#dip-buy`(`DIP_BUY_ANCHOR`)는 백엔드 링크·푸시와 같아야 함. `DEFAULT_DIP_BUY_TIERS`·`utils/dipBuyAllocation.shrinkAllocations`는 백엔드(`DEFAULT_TIERS`·`shrink_allocations`)와 **같은 규칙**

**Android 홈 위젯**: `useWidget.ts` ↔ `plugins/WidgetPlugin.ts` ↔ 네이티브 `android/app/src/main/java/com/growlio/app/{GrowlioWidget,WidgetPlugin}.java` — 위젯 UI 변경 시 Java도 함께.

### hooks/ (추가/삭제 시 해당 그룹 갱신)

_공통/입력_

- `useExchangeRate` · `useForm` · `useStockSearch` · `useCurrencyInput` · `useCapsLockWarning` · `useTransactionFormState` · `useUsdAmountInput`(달러 입력, 저장은 항상 원화) · `useTradeDateUsdRate`(수기 해외 매매 환산 — 거래일 종가, 실패 시 현재 환율로 대신하고 안내)
- `useCollapsible` — `[isOpen, toggle, setIsOpen]`(setter 참조 고정)
- `useLatestRef` — 한 번 등록하는 네이티브 리스너에서 최신 값 읽기. `useNavigate()`는 경로마다 새 함수라 effect deps에 넣으면 이동마다 재등록됨
- `useTimeout` — 언마운트 시 해제되는 setTimeout. 상태를 바꾸는 지연 콜백은 맨 `setTimeout` 대신 이것
- `useTapToConfirm` — "한 번 더 누르면 실행" 2단계 확인(3초). 되돌릴 수 없는 금융 동작은 이것 대신 `ConfirmModal`
- `useModalBehavior` — 스크롤 잠금·포커스 트랩·Escape. Escape·트랩은 **맨 위 모달만**(Android 뒤로가기가 Escape를 보내므로)
- `useEditableSettingsForm` — 설정 편집 모달 상태 머신. `numberFieldPayload()`로 부분 갱신 payload를 만든다(빈 칸 → 키 생략, 지움 → null) — `PUT /settings/goal`이 보낸 키만 바꾸기 때문
- `useMediaQuery`(`useIsSmUp`) — 모바일 카드/데스크톱 표 중 보이는 쪽만 렌더
- `useInView` — 화면 근처에 처음 들어왔는지(콜백 ref). 아래쪽 무거운 차트를 스크롤해 닿을 때만 마운트

_자산관리/대시보드_

- `useAssetManagementData` · `useAssetModals` · `useDashboardData` · `useAccountMutations` · `useAccountPositions` · `useStockAccountStats` · `usePositionsEditor` · `usePortfolioItemsEditor`
- `useAccountSortMode` — 계좌관리 목록 정렬(기본/금액순/이름순, localStorage). 정렬·은행 잔액은 `utils/accountSort.ts`(`bankBalanceKrw` — 은행 카드·합계·정렬이 같은 함수, 환율 없으면 달러 빼고 `usdPending`)
- `createCredentialVerify` — 자격증명 확인 상태 머신 팩토리. `useKisCredentialVerify`/`useKiwoomCredentialVerify`/`useTossCredentialVerify`/`useMeritzCredentialVerify`는 얇은 래퍼, `useBrokerCredentialVerify`가 브로커별로 묶음(필드 정의 `constants/brokerCredentials.ts`)

_세금·배당_

- `useTaxSimulation` · `useDividendData` · `useDividendPlanSettings`

_리밸런싱/추천_

- `useSelectedPortfolio` — "지금 보는 포트폴리오"(URL → 기준 → 첫 번째). `{ preferTactical: true }`면 전술 켠 포트폴리오 우선. 기본값은 URL에 쓰지 않고 파생만
- `useRebalancingUrlState` — rtab·gmode·portfolioId. 탭은 state로 복사하지 않고 URL에서 파생
- `useRebalancingExecution` — **공개 진입점(barrel)**. 구현은 `rebalancingExecution/` 패키지지만 직접 import 금지
- `useAnalysisState` — 분석(기본은 동기화 기준 예수금, 결과 5분 재사용). 실시간 예수금은 "실시간 잔고로 다시 분석"(`live: true`)에서만
- `useRebalancingBalances` · `useRebalancingPrices` · `useAllocationHistory` · `useOptimizationSuggestions` · `useBacktestDateRange` · `useGoalSettings`
- `useAlertCrud` · `useRebalancingAlertForm`(`useRebalancingAlertQueries`·`useRebalancingAlertFormState`)
- `useSyncAccounts` — 여러 계좌 동기화(동시 3개) + 무효화(`run`이 전부 성공 여부, `runWithResult`가 실패 수 반환)
- `useDcaTacticalLink` — 적립식 자동매수의 전술 연동 여부 `{dcaAuto, linked}`. 계좌별 알림이 여럿일 수 있어 `mergeAlertsByPortfolio` 대신 행 단위 판정. `linked`는 적립식 알림이 **모두** TACTICAL일 때만 참 — 안내 문구용이지 캐시 무효화 판정에 쓰면 안 됨
- `useAutoExecutionNotice` — 켜진 AUTO가 있으면 "다음 자동 실행부터 새 목표로 주문" 문구
- `useAddSuggestedCandidates` · `useCandidateOverlap`(디바운스 포함)
- `useTacticalAllocation` — `useTacticalStatus`/`useTacticalBacktest`/`useTacticalMutations`(적용은 `invalidateTacticalData(qc, { portfolioChanged: true })`)
- `useChallenges` · `useChallengeMutations` · `useChallengeNudge`
- `useNavBadges` — 하단 내비·사이드바 공용 빨간 점(리밸런싱·챌린지). drift-summary를 직접 부르지 않고 받아 둔 캐시로만 판정
- `usePortfolioTabFetching`(`useMainPageFetching`) — 새로고침 인디케이터용

_알림 토글_ (`["settings"]` boolean 필드 조회/PUT)

- `useSettingsToggle` — 제네릭 팩토리(`{ field, defaultValue, mutationFn, invalidate? }`). 아래 토글 대부분이 이것 위에 얹힘
- `useCompositeSignalToggle`(전용 상태 엔드포인트라 팩토리 미사용) · `useMarketSignalDigestToggle` · `useYearEndTaxReminderToggle`(기본 off) · `useGoalAchievementAlertsToggle`(on) · `useMonthlyReportAlertsToggle`(on) · `useRecommendationDriftAlertToggle`(off) · `useChallengeRemindersToggle`(off)
- `useAutoRebalancingDailyCap` — 금액 입력이지만 같은 패턴(null=무제한)

_모바일/네이티브_

- `useBiometric` · `useHaptic` · `usePullToRefresh` · `useSwipeNavigation` · `useRevealFocusedInput`(키보드에 가린 입력 올림 — AppLayout에서 1회만) · `usePushNotifications` · `useRegisterRefresh` · `useWidget`
- `useSyncAllWatcher` — "전체 갱신" 폴링. `App.tsx` `AppRoutes()`에서 **한 번만** 마운트(상태는 `stores/syncStore.ts`)

_기타_

- `useInsights` · `useLogout` · `useOnlineStatus`
- `useUsageTracking` — 화면 전환 사용 횟수(plans/158 C, `AppLayout`에서 1회 마운트). 보조 도구는 **펼치거나 실행할 때** `trackUsage("tool:…")` — 열림 상태가 저장되므로 "열려 있음"을 세면 방문마다 잡힌다. 키 접두사(`USAGE_KEY_PREFIXES`)는 백엔드 `SCREEN_KEY_PATTERN`과 같게(밖의 키 하나면 묶음 전체 422). 옛 링크·모르는 탭 값은 세지 않는다(페이지가 URL을 고친 뒤 한 번). 전송 실패는 삼킨다

### constants/

- `queryKeys.ts` — **모든 queryKey는 `QUERY_KEYS`에서 import**
- `queryConfig.ts` — `STALE_TIME`/`REFETCH_INTERVAL` + persist(24h localStorage) 설정. **persist 대상 응답 형태를 호환되지 않게 바꾸면 `PERSIST_CACHE_BUSTER`를 날짜로 올린다**
- `tabs.ts` — URL에 실리는 탭 이름 단일 정의(`ASSETS_TOP_TABS`·`ASSET_MANAGEMENT_TABS`·`ACCOUNT_HISTORY_SEGMENTS`·`PORTFOLIO_TABS`·`INVEST_PLAN_TABS`·`TAX_TABS`·`ALERT_TABS`). **백엔드 링크 문자열(`action_items_service`·`tax_action_service`·이메일)과 같아야 함**
- `serverSchedule.ts` — 운영 서버 휴식 시간·리포트 알림 최소 시각·자동 실행 시각 경고(백엔드 `scheduler_health_service`와 함께 변경)
- `rebalancingConfig.ts` — 알림 폼 옵션 상수 + `PLAN_LEG_STATUS_LABEL` + 진단 탭 앵커 `DIAGNOSIS_ANCHORS`. 상대 이탈 선택지는 `relativeThresholdOptions(value)`로 — 목록 밖 저장값(API로 10~100)을 "끔"으로 보이지 않게 보탠다
- `uiSizes.ts` — 터치 타겟 상수 (아래 모바일 규칙)
- `markets.ts` · `inputStyles.ts` — 아래 Absolute Rules
- `transaction.ts`(`TX_TYPES`/`TX_LABELS`/`TX_COLORS`) · `validation.ts`(`PORTFOLIO_WEIGHT_TOLERANCE`) · `timers.ts` · `assets.ts` · `defaults.ts` · `goalRiskTolerance.ts` · `savingsPresets.ts` · `nav.ts` · `index.ts`(re-export)
- `brokerCredentials.ts` — 자격증명 폼 테이블. **새 브로커는 여기 추가**
- `storageKeys.ts` — 사용자별 localStorage 키(`pushOptOutKey`·`goalWizardShownKey`). **기기 공유 시 계정 간에 번지면 안 되는 플래그는 user id를 붙여 여기 추가**하고 `userScopedStorageKeys`에도 넣는다(탈퇴 시 삭제)

**타입**: 도메인 API 타입은 `src/api/*`, 공용 일부만 `src/types/`. **Zod(`src/schemas/`)**: `challenge`, `dipBuy`, `fxExtraNeed`, `trade`, `transaction` — 실제 폼이 쓰는 스키마만, 새 폼 추가 시 여기에.

### 테스트 (Vitest)

- `src/utils/__tests__/*.test.ts` — 순수 유틸 (새 유틸도 여기)
- `src/__tests__/{components,pages,hooks,api}.*.test.ts(x)` — 새 컴포넌트·훅·페이지·API는 여기에 대응 파일
- 도메인별 개별 위치도 있음 (예: `components/rebalancing/__tests__/`)
- 커버리지 임계값은 `vite.config.ts`

---

## Absolute Rules

**수익/손실 색상 (한국 관례 — green/red와 반대)**: 수익 → `text-red-500`, 손실 → `text-blue-500`. 직접 쓰지 말고 `utils/colors.ts`의 `pnlColor(value)`(또는 `PROFIT_COLOR`/`LOSS_COLOR`).

**React Query queryKey**

- 키 정의는 `constants/queryKeys.ts` 하나 — 문자열 하드코딩 금지, 전부 `QUERY_KEYS`에서 import.
- 계좌·연도별로 분기되는 키는 무효화 전용 `xxxBase` 프리픽스 키(`portfolioOverviewBase`, `transactionsBase`, `taxSummaryBase` 등)가 따로 있다 — **무효화는 항상 Base 키로**(특정 accountId 키만 지우면 다른 조합이 stale).
- 여러 화면이 같은 키로 조회하는 쿼리는 `src/api/queryOptions.ts` 공용 정의 사용 — 쓰기 전에 거기 이미 있는지 확인. `useQuery(portfoliosQuery)`, 조건부는 `{ ...portfoliosQuery, enabled }`. 화면마다 queryFn·staleTime을 다시 적지 말 것(덮어쓰기는 이유가 있을 때만). 새 공용 쿼리도 여기에. 부팅·로그인 프리페치 목록은 `src/api/prefetch.ts` 하나(부팅은 `isHomeEntryPath`일 때만 — 딥링크 진입 화면과 경쟁하지 않게).

**캐시 무효화 (`src/utils/queryInvalidation.ts`)** — 컴포넌트·훅에서 `queryClient.invalidateQueries()` 직접 호출 금지. 새 함수는 `invalidate<Domain>Data(queryClient)` 형태로 여기에 추가. 각 함수의 정확한 대상은 소스 확인.

| 상황 | 함수 |
| --- | --- |
| 계좌 sync | `invalidateSyncData` |
| 계좌 CUD | `invalidateAccountData` (동기화할 계좌 생성 직후엔 `invalidateAccountListData`, 전체는 첫 sync 뒤 1회. **삭제는 `invalidateBrokerCredentialData`** — 서버가 자동 실행 알림을 끄고 대기 매수를 취소) |
| 브로커 연동 해제 | `invalidateBrokerCredentialData` |
| 거래내역 CUD | `invalidateTransactionData` |
| 수기 매매 기록 CUD | `invalidateTradeData` (해외 SELL이 양도세 실현손익이 되므로 세금·지금 할 일 포함) |
| 포트폴리오/리밸런싱 CUD | `invalidatePortfolioData` (삭제는 `{ deleted: true }` — 환율 알림·대기 플랜 포함) |
| 전술 설정 / 제안 비중 적용 / 전술 끄기(서버가 TACTICAL 알림 해제) | `invalidateTacticalData` / `{ portfolioChanged: true }` / `{ alertsReset: true }`(끌 때 항상) |
| DCA·배당 목표 변경 | `invalidateDcaData` (목표 금액·연도 변경은 `{ goalRecommendation: true }`, 배당 목표는 + `invalidateGoalRecommendationData`) |
| 소득 구간 변경 | `invalidateIncomeBracketData` |
| 챌린지 CUD | `invalidateChallengeData` |
| 환율 / 주가 / 리밸런싱 알림 CUD | `invalidateAlertData` / `invalidateStockPriceAlertData` / `invalidateRebalancingAlertData(qc, portfolioId)` |
| 추가 환전 항목 CUD·항목 알림 맞추기 | `invalidateFxExtraNeedData` (항목 삭제는 서버가 그 알림도 지움) |
| 낙폭 추매 설정·완료 기록 | `invalidateDipBuyData` |
| 주문 실행 / 미체결 취소 | `invalidateRebalancingHistoryData` |
| 대기 플랜 취소/승인 | `invalidateRebalancingPlanData(qc, { executed })` — 응답 `EXECUTED`면 `executed: true` |
| 복합신호 설정 / 추천 후보 변경 | `invalidateCompositeSignalData` / `invalidateGoalRecommendationData` |
| 다른 화면 영향 없는 설정 | `invalidateSettingsData` (옵트인 토글 기본값) |

- 당겨서 새로고침은 `refetchActiveData`(화면에 붙은 쿼리만) — sync 무효화를 쓰면 화면 밖 무거운 쿼리까지 stale이 된다. 자기 쿼리 하나만 다시 받을 땐 그 `useQuery`의 `refetch`.
- 헬퍼의 무효화는 같은 틱 안에서 모아 키마다 1회(상위 프리픽스에 덮이는 키 생략)로 보낸다 — 헬퍼를 연달아 불러도 중복 요청이 나가지 않는다. 새 헬퍼도 `invalidateKeys`를 거칠 것.
- 목표 비중 저장 후 열린 분석 화면은 `portfolioItemsSignature` 변경으로 자동 재분석된다 — **`Portfolio.updated_at`은 비중만 바뀐 저장에선 갱신되지 않으니 신선도 판단에 쓰지 말 것.**

**쿼리 설정 상수 (`constants/queryConfig.ts`)** — staleTime/refetchInterval 매직 넘버 금지.

- `STALE_TIME`: `NONE`(0) · `VERY_SHORT`(15s) · `SHORT`(30s, 기본) · `MEDIUM`(60s) · `FIVE_MINUTES`/`EXCHANGE_RATE`(5m) · `LONG`(1h) · `DAY`(24h, 무거운 계산의 `gcTime`)
- `REFETCH_INTERVAL.DASHBOARD` / `.PORTFOLIO` / `.EXCHANGE_RATE` (5분)

**포맷 (`utils/format.ts`)** — 로컬 재정의 금지.

- `fmtKrw`(억/만/원) · `fmtKrwPreview`(입력 중 "5,000,000원 (500만원)") · `fmtKrwShort`(차트 레이블) · `fmtKrwPrice` · `fmtUsd`/`fmtUsdPrice`/`fmtUsdWhole`(정수 달러) · `fmtFxRate`(USD/KRW 환율, 소수 1자리 — 화면마다 자릿수가 달라 같은 환율이 달라 보였다) · `fmtNativePrice`(주문가 — 국내 원·해외 $, 주가에 `fmtKrw` 쓰면 만원 축약됨) · `fmtMonth` · `fmtPct`(null → "—") · `fmtDateTime` · `relativeTime` · `fmtDurationMinutes`(분 → "3시간 10분") · `fmtSigned(n, format)`(금액에 부호, 퍼센트는 `fmtPct`) · `convertUsdToKrw`/`formatUsdAsKrw`
- `pctOf(part, total)` — 인라인 `total > 0 ? v / total * 100 : 0` 대신. `clampPct(pct)` — 진행률 바 width에 그대로 넣지 말 것
- **날짜**: `localToday()`/`localMonth()` 사용 — `new Date().toISOString().slice(...)`는 UTC라 KST 09시 전엔 전날/전월. 모듈 최상위 상수로 고정하지 말고 폼을 열 때 호출. `parseYmd`/`daysUntilYmd`
- 차트 X축은 `"YY.M"` — 직접 문자열 파싱(타임존 이슈 방지)

**에러·토스트·스토리지**

- `utils/chartSummary.ts` — 차트 대체 텍스트 문장. recharts 차트는 `role="img"` 래퍼의 `aria-label`로 쓴다
- `utils/error.ts` `extractErrorMessage(e, fallback?)` — API 에러 수동 파싱 금지
- `utils/toast.ts` `toast(message, type?)` — 훅 아님, 어디서든 호출
- `utils/safeStorage.ts` — **`localStorage`/`sessionStorage` 직접 접근 금지**(차단 환경에선 접근만으로 throw해 부팅 실패)
- `utils/cacheOwner.ts` — 사용자 전환 시 persist 캐시 폐기(쿼리키에 user id가 없음)

**도메인 유틸 (`utils/`)** — 인라인 재구현 금지, 백엔드 공식 포팅본은 **양쪽을 함께 수정**

*백엔드와 같은 규칙이라 함께 고칠 것*

| 프론트 | 백엔드 |
| --- | --- |
| `portfolio.isDriftingItem`/`driftProgress`/`getItemsDriftStatus` — 인라인 `Math.abs(diff) > threshold` 금지 | `drift_rule` |
| `recommendationDrift`(3%p·`foldIntoPortfolioGroups`) | `recommendation_drift` |
| `dcaScenarioProjection` | `dca_service._build_projection_curve` |
| `dcaAutoBuy` 정액 분할 미리보기(GAP_FIRST는 서버만) | `dca_allocation` TARGET |
| `fxPlanAlerts` 범위 규칙 | `fx_plan_service._in_scope` |
| `rebalancingTiming.TIMING_LABEL` | `action_items_service.TIMING_LABEL` |
| `rebalancingUrl` `REBALANCING_TABS`·`GOAL_MODES` | `email_service`·`insight_service`·`action_items_service` 탭 문자열 |
| `portfolioGroups` 레버리지 멤버 제외 | 포트폴리오 검증 |
| `accounts.isOrderExecutableAccount`(수동 주문)·`isAutoExecutableAccount`(자동 실행) | `ORDER_EXECUTABLE_ASSET_TYPES`·`AUTO_EXECUTABLE_ASSET_TYPES` |

*함정*

- `accounts.ts` — `isStockAccount` 등은 **`account.asset_type` 문자열을 전달**(인라인 비교 금지). 기간별 합산은 `invested_krw + unrealized_pnl` — `amount_krw`는 예수금 포함
- `depositDelta.ts` — 거래 수정 후 예수금 제안은 **차액만**(전액이면 이중 반영)
- `components/rebalancing/rebalancingTradeMath.ts` — **그룹 행은 `shares_to_trade`가 null** — 주문·거래 요약은 `flattenTradeItems()`로 펼친 목록
- `tabUrl.ts` — 자산·계획·알림 설정 딥링크 빌더. **`to="/invest-plan?tab=..."` 직접 조립 금지**, 값은 인코딩하지 않는다(백엔드 링크와 같은 모양)
- `legacyTabRedirect.ts` — 발송된 메일·푸시의 옛 딥링크 호환 — **지우지 말 것**
- `portfolioTargetSource.ts` — 추천을 적용·생성하는 경로는 `target_source: "RECOMMENDATION"`을 보내야 홈 "추천이 바뀜"이 뜬다
- `syncFailures.ts` — 투자현황 실패 배너 = 서버 `last_sync_error` + "전체 갱신" 결과(syncStore). **syncStore만 보면 정기 잡·개별 동기화 실패가 빠진다**. `sync_paused`(운영의 키움) 계좌는 실패가 아니라 별도 안내로 보인다
- `accountReturn.ts` — 배당은 평가액에 이미 있어 더하지 않고, 순입금 0 이하면 null
- `marketOutlook.ts` — **표시 전용**(판정은 서버). `dividendUtils.weightBarColor` — 비중 막대 색 인라인 금지
- `usageTracking.ts` — 사용 횟수 집계·전송(`trackUsage`, 화면 키 `USAGE_KEY_PREFIXES`). 훅은 `useUsageTracking`
- 그 외: `portfolio`, `marketSignalRows`, `dividendGoalTimeline`, `riskLevel`, `diagnosisSummary`, `rebalancingAlertDescription`, `rebalancingThresholdRecommendation`, `etfOverlap`, `diagnosisInsights`, `savingsProjection`, `goalFeasibility`, `actionPriority`, `marketSignalBadge`, `notificationAlertGroups`

**마켓 (`constants/markets.ts`)** — 인라인 문자열 비교 금지.

- `isOverseasMarket(market)`, `isUsMarket`/`isDomesticMarket`, `marketLabel(market)`(화면엔 원시 코드 대신), `POSITION_MARKETS`
- 종목 검색 결과엔 SCHD.MX(`MEX`)·`TOKYO`처럼 해외 집합에 없는 시장이 섞여 원화로 판정된다 — 원/달러 입력을 가르는 화면은 국내·미국만 남긴다(주가 알림)
- **토스 해외 포지션 market은 `"US"`라 `isOverseasMarket`이 못 잡는다** — 국내/해외 이분은 `DOMESTIC_MARKETS.includes(m.toUpperCase())`

**플랫폼 (`utils/platform.ts`)**: `isNativePlatform()`, `getApiBaseUrl()`(네이티브는 `VITE_API_DOMAIN` 절대 URL, 웹은 `""`) — 인라인 `window.Capacitor` 접근 금지. `randomId()` — `crypto.randomUUID` 직접 호출 금지(minSdk 24 구형 WebView엔 없음).

**차트 (`utils/chart.ts`)**: `chartTooltipStyle(isDark)`, `chartTickStyle(isDark)`/`CHART_TICK_FONT_SIZE`(12) — 인라인 스타일·`fontSize: 11` 금지. Recharts는 `dark:` 미지원이라 `isDark`로. **recharts 3 기본값 함정**: 차트 루트에 `accessibilityLayer={false}`(기본 켜짐 — `role="img"` 래퍼 안에 포커스 가능한 svg가 중첩), 여러 시리즈 `Legend`엔 `itemSorter={legendOrder(keys)}`(기본은 이름순), 클릭 핸들러의 `activeTooltipIndex`는 막대 밖이면 null(`Number(null)`=0).

**입력 스타일 (`constants/inputStyles.ts`)**: `INPUT_SM`/`INPUT_MD`, `LABEL_SM`/`LABEL_MD`, `FORM_LABEL`/`FORM_LABEL_XS`(폼 라벨), `FORM_INPUT_SM`, `SELECT_SM`, `TEXTAREA_SM` — 인라인 Tailwind 입력 스타일 금지. **`<label>`은 `htmlFor`(`useId()`)로 컨트롤과 연결하거나 컨트롤을 감싼다** — 여러 입력을 묶는 제목은 `<p id>` + `role="group" aria-labelledby`(`a11y.labels.test.ts`가 검사 — `htmlFor`가 같은 파일의 `id`를 가리키는지까지. 조건부로만 렌더되는 컨트롤은 그 조건에서만 label을 둘 것).

**모바일 UI**

- `text-xs`(12px) 미만 임의값(`text-[10px]` 등) 금지. 차트 축·범례도 12px 이상.
- 터치 타겟은 `constants/uiSizes.ts` 상수 — 인라인 `min-h-[44px]` 금지. `TOUCH_TARGET_MIN`(44px) 기본, `TOUCH_TARGET_MIN_MOBILE_ONLY`(sm 이상 축소), `TOUCH_TARGET_ROW`(좌측 정렬 행), `TOUCH_TARGET_COMPACT_MOBILE_ONLY`(36px — 배지·탭·칩처럼 조밀한 보조 요소).
- `TOUCH_TARGET_*`는 `min-w`·flex 정렬까지 붙인다 → 전폭 버튼·텍스트 링크·입력처럼 높이만 필요하면 `TOUCH_HEIGHT_MIN`/`TOUCH_HEIGHT_MIN_MOBILE_ONLY`.
- 이미 44px로 정착된 삭제 아이콘 버튼(`StockAccountCard`·`BankAccountCard`·`PortfolioItemRow`)은 개별 화면에서 축소 금지.
- 금융 기록 삭제·실주문/실계획 생성 등 되돌릴 수 없는 동작은 `ConfirmModal`(무엇이 일어나는지 문구 포함)을 거친다.
- 하단 고정 요소는 `index.css`의 `--bottom-nav-h` 변수 사용(`bottom-[calc(var(--bottom-nav-h)+env(safe-area-inset-bottom))]`) — rem 하드코딩 금지.
- `title` 속성은 터치에서 안 보인다 — 사용자가 알아야 할 정보는 화면 표시, 용어 설명은 `InfoTip`, 비활성 사유는 탭→토스트.
- 페이지 스크롤 안 `max-h-* overflow-y-auto` 중첩 스크롤 금지 → "N개 더 보기".
- 음수 가능한 숫자 입력은 모바일 키패드에 마이너스가 없으므로 이익/손실 `SegmentedControl` + 절댓값 입력(`TaxPlannerSection` 참고).

**지연 로딩**: 페이지 내부의 무거운 탭·서브패널도 `React.lazy()`로 분리(최상위 라우트만이 아님). 로딩 표시는 `SkeletonCard`/`SkeletonStatBox` — 인라인 플레이스홀더 새로 작성 금지.

**헤딩 (접근성)**

- 각 페이지 최상위에 `<h1 className="sr-only">{페이지명}</h1>`.
- 카드/섹션 제목은 `<h2>`/`<h3>`(공용 `CollapsibleCard`·`SectionCard`·`Modal`은 이미 h2). 단 반복 리스트 행(`RebalancingMobileCard` 등)은 헤딩으로 올리지 않는다.

**콜랩스 기본값**

- 헤드라인 카드(`HeroSummaryCard`, `InvestmentGoalCard`)는 접기 불가. 단 `HeroSummaryCard`의 총액·범례·주식 평가손익 금액은 **기본 숨김**(탭하면 표시, 저장 안 함).
- 보조/상세 최상위 카드는 `useCollapsible`로 접기 가능, 첫 방문은 **열림**, 접은 상태는 localStorage 유지. 이미 펼친 카드 안의 2차 토글은 대상 아님.
- **기본 접힘 예외**(보조 도구·상세): 진단 `RiskMetricsCard`, `MarketSignalBanner` 상세("자세히"), 전술 백테스트·판정 근거·비중표 편집, 절약 복리 시뮬레이터, `RebalancingDiagnosisCard`, 분석 "상세 정보", "더 빨리 달성하려면?", 절세 플래너, `AllocationCard`(모바일만). localStorage 키는 `growlio:<영역>:<이름>` 형식.
- 홈에는 `RebalancingStatusCard`가 없다(`rebalancing/`, 진단탭 전용, 접기 상태는 저장 안 함) — 홈 리밸런싱은 `ActionItemsCard`만.

---

## Tailwind UI 패턴

```
카드       bg-white rounded-2xl border border-gray-200 p-5 dark:bg-gray-800 dark:border-gray-700
아이콘버튼 p-1.5 text-gray-400 hover:text-{color}-600 hover:bg-{color}-50 rounded-lg transition-colors
기본 액션  bg-blue-600 text-white px-5 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors
위험(삭제) px-5 py-2 text-sm border border-red-300 text-red-600 rounded-lg hover:bg-red-50 transition-colors
```

- **Tailwind v4**: `tailwind.config.*` 없음 — 테마 색·`dark` variant·`card` 유틸은 `src/index.css`의 `@theme`/`@custom-variant`/`@utility`. v3 이름 금지(`shadow-sm`→`shadow-xs`, `rounded`→`rounded-sm`, `outline-none`→`outline-hidden`, `flex-shrink-0`→`shrink-0`) — 같은 이름이 v4에선 한 단계 큰 값.
- 다크모드: `const { isDark } = useThemeStore()`. Tailwind `dark:`(HTML `class="dark"` 토글)를 `isDark`보다 우선.
