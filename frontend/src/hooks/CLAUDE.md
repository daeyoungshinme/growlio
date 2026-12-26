# 훅

> 공통 규칙은 `frontend/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

## hooks/ (추가/삭제 시 해당 그룹 갱신)

_공통/입력_

- `useExchangeRate` · `useForm` · `useStockSearch` · `useCurrencyInput`(수정 모달은 `krwChanged`·`usdChanged`일 때만 예수금 전송 — 연 시점 값을 다시 보내면 동기화 값을 되돌린다) · `useCapsLockWarning` · `useTransactionFormState` · `useUsdAmountInput`(달러 입력, 저장은 항상 원화) · `useTradeDateUsdRate`(수기 해외 매매 환산 — 거래일 종가, 실패 시 현재 환율로 대신하고 안내) · `useSellTaxRate`(국내 매도 증권거래세율 — `status`가 `ready`·`off`일 때만 금액 계산)
- `useCollapsible` — `[isOpen, toggle, setIsOpen]`(setter 참조 고정)
- `useLatestRef` — 한 번 등록하는 네이티브 리스너에서 최신 값 읽기. `useNavigate()`는 경로마다 새 함수라 effect deps에 넣으면 이동마다 재등록됨
- `useTimeout` — 언마운트 시 해제되는 setTimeout. 상태를 바꾸는 지연 콜백은 맨 `setTimeout` 대신 이것
- `useTapToConfirm` — "한 번 더 누르면 실행" 2단계 확인(3초). 되돌릴 수 없는 금융 동작은 이것 대신 `ConfirmModal`
- `useModalBehavior` — 스크롤 잠금·포커스 트랩·Escape. Escape·트랩은 **맨 위 모달만**(Android 뒤로가기가 Escape를 보내므로)
- `useEditableSettingsForm` — 설정 편집 모달 상태 머신. `numberFieldPayload()`로 부분 갱신 payload를 만든다(빈 칸 → 키 생략, 지움 → null) — `PUT /settings/goal`이 보낸 키만 바꾸기 때문
- `useMediaQuery`(`useIsSmUp`) — 모바일 카드/데스크톱 표 중 보이는 쪽만 렌더
- `useInView` — 화면 근처에 처음 들어왔는지(콜백 ref). 아래쪽 무거운 차트를 스크롤해 닿을 때만 마운트

_자산관리/대시보드_

- `useAssetManagementData` · `useAssetModals` · `useDashboardData` · `useAccountMutations` · `useAccountPositions`(로딩·실패를 "보유 없음"과 구분하려면 `useAccountPositionsQuery`) · `useStockAccountStats` · `usePositionsEditor` · `usePortfolioItemsEditor`
- `useAccountSortMode` — 계좌관리 목록 정렬(기본/금액순/이름순, localStorage). 정렬·은행 잔액은 `utils/accountSort.ts`(`bankBalanceKrw` — 은행 카드·합계·정렬이 같은 함수, 환율 없으면 달러 빼고 `usdPending`)
- `createCredentialVerify` — 자격증명 확인 상태 머신 팩토리. `useKisCredentialVerify`/`useKiwoomCredentialVerify`/`useTossCredentialVerify`/`useMeritzCredentialVerify`는 얇은 래퍼, `useBrokerCredentialVerify`가 브로커별로 묶음(필드 정의 `constants/brokerCredentials.ts`)

_세금·배당_

- `useTaxSimulation` · `useDividendData` · `useDividendPlanSettings`

_리밸런싱/추천_

- `useSelectedPortfolio` — "지금 보는 포트폴리오"(URL → 기준 → 첫 번째). `{ preferTactical: true }`면 전술 켠 포트폴리오 우선. 기본값은 URL에 쓰지 않고 파생만
- `useRebalancingUrlState` — rtab·gmode·portfolioId. 탭은 state로 복사하지 않고 URL에서 파생
- `useRebalancingExecution` — **공개 진입점(barrel)**. 구현은 `rebalancingExecution/` 패키지지만 직접 import 금지(주문 조립·현금 계산 순수 함수는 그 안 `cash.ts`, 행·가격은 `rows.ts`)
- `useAnalysisState` — 분석(기본은 동기화 기준 예수금, 결과 5분 재사용). 실시간 예수금은 "실시간 잔고로 다시 분석"(`live: true`)에서만 — 합계가 아니라 **원화 예수금 변화분**(`deposit_krw_delta`)만 보낸다(합계로 바꾸면 달러·수기 계좌 예수금이 빠진다)
- `useDirectOrder` — 계좌별 직접 주문(`POST /orders/direct`) 상태. 멱등 키 규칙은 리밸런싱 실행과 같다(409 중 응답 `code=ORDER_ALREADY_ACCEPTED`만 접수 불명으로 키 유지 — 운영 서버 키움 차단 409는 주문이 안 나간 거라 새 키). 키·접수 불명은 **계좌별 모듈 상태**라 모달을 닫았다 열어도 유지되고 `acknowledgeUncertain`으로만 풀린다
- `useRebalancingBalances` · `useRebalancingPrices` · `useAllocationHistory` · `useOptimizationSuggestions` · `useBacktestDateRange` · `useGoalSettings`
- `useRetirementPlanSettings` — 은퇴 생활비 편집. **바뀐 칸만 보낸다**(은퇴 연도·출생연도가 섞이면 서버가 추천 캐시를 지운다). 지난 은퇴 연도는 서버가 422 — `useGoalSettings`도 안 고친 연도는 보내지 않는다. 금액 칸은 저장값이 아니라 **입력일 뒤 물가를 반영한 값**(`toTodayPrice`)이고, 서버는 금액을 받을 때마다 입력일을 오늘로 바꾼다 — 안 고친 금액을 보내면 안 된다(물가상승률을 바꿀 때만 예외)
- `useAlertCrud` · `useRebalancingAlertForm`(`useRebalancingAlertQueries`·`useRebalancingAlertFormState`)
- `useSyncAccounts` — 여러 계좌 동기화(동시 3개) + 무효화(`run`이 전부 성공 여부, `runWithResult`가 실패 수 반환). `sync_paused` 계좌는 빼고(계좌 목록은 없으면 받아 옴), **전부 빠지면 동기화 없이 성공**으로 본다 — 재분석이 막히지 않게
- `useDcaTacticalLink` — 적립식 자동매수의 전술 연동 여부 `{dcaAuto, linked}`. 계좌별 알림이 여럿일 수 있어 `mergeAlertsByPortfolio` 대신 행 단위 판정. `linked`는 적립식 알림이 **모두** TACTICAL일 때만 참 — 안내 문구용이지 캐시 무효화 판정에 쓰면 안 됨
- `useAutoExecutionNotice` — 켜진 AUTO가 있으면 "다음 자동 실행부터 새 목표로 주문" 문구
- `useAddSuggestedCandidates` · `useCandidateOverlap`(디바운스 포함)
- `useTacticalAllocation` — `useTacticalStatus`/`useTacticalBacktest`/`useTacticalMutations`(적용은 `invalidateTacticalData(qc, { portfolioChanged: true })`)
- `useChallenges` · `useChallengeMutations` · `useChallengeNudge`
- `useNavBadges` — 하단 내비·사이드바 공용 빨간 점(리밸런싱·챌린지·새 알림 → "설정" 탭(설정 첫 행이 수신함), `alertUnreadCountQuery`). drift-summary를 직접 부르지 않고 받아 둔 캐시로만 판정
- `usePortfolioTabFetching`(`useMainPageFetching`) — 새로고침 인디케이터용

_알림 토글_ (`["settings"]` boolean 필드 조회/PUT)

- `useSettingsToggle` — 제네릭 팩토리(`{ field, defaultValue, mutationFn, invalidate? }`). 아래 토글 대부분이 이것 위에 얹힘. **설정을 못 받으면 `isPending`이 참**(기본값은 실제 상태가 아니다) — `settingsQuery`로 폼을 채우는 새 화면도 값을 받기 전엔 그리지 않는다(빈 폼 저장이 기존 값을 지운다)
- `useCompositeSignalToggle`(전용 상태 엔드포인트라 팩토리 미사용) · `useMarketSignalDigestToggle` · `useYearEndTaxReminderToggle`(기본 off) · `useGoalAchievementAlertsToggle`(on) · `useMonthlyReportAlertsToggle`(on) · `useRecommendationDriftAlertToggle`(off) · `useChallengeRemindersToggle`(off)
- `useAutoRebalancingDailyCap` — 금액 입력이지만 같은 패턴(null=무제한)

_모바일/네이티브_

- `useBiometric` · `useHaptic` · `usePullToRefresh` · `useSwipeNavigation` · `useRevealFocusedInput`(키보드에 가린 입력 올림 — AppLayout에서 1회만) · `usePushNotifications` · `useRegisterRefresh` · `useWidget`
- `useSyncAllWatcher` — "전체 갱신" 폴링. `App.tsx` `AppRoutes()`에서 **한 번만** 마운트(상태는 `stores/syncStore.ts`)

_기타_

- `useInsights` · `useLogout` · `useOnlineStatus`
- `useUsageTracking` — 화면 전환 사용 횟수(`AppLayout`에서 1회 마운트). 보조 도구는 **펼치거나 실행할 때** `trackUsage("tool:…")` — 열림 상태가 저장되므로 "열려 있음"을 세면 방문마다 잡힌다. 키 접두사(`USAGE_KEY_PREFIXES`)는 백엔드 `SCREEN_KEY_PATTERN`과 같게(밖의 키 하나면 묶음 전체 422). 옛 링크·모르는 탭 값은 세지 않는다(페이지가 URL을 고친 뒤 한 번). 전송 실패는 삼킨다
