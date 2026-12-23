# 화면 컴포넌트

> 공통 규칙은 `frontend/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

**주요 화면 컴포넌트 — 진입 지점과 함정만**

- `dashboard/ActionItemsCard` — 홈 "지금 할 일"(`GET /dashboard/action-items`). **홈에서 리밸런싱을 다루는 유일한 카드**(REBALANCE 행 + 시장 신호 배지). 배지 상수 `utils/marketSignalBadge.ts`, 우선순위·마감 라벨 `utils/actionPriority.ts`(둘 다 공용).
- `tax/{IsaMaturityCard,PensionContributionCard,HealthInsuranceRiskCard}` — 계획탭 › 절세의 `TaxLimitsSection`이 렌더(건보 카드는 항상). ISA 카드 앵커 `#isa-status`는 백엔드 절세 CTA 링크와 같아야 함.
- `tax/TaxTabContainer` — 계획탭 "절세"(절세 화면 컴포넌트는 전부 `tax/`)(`?taxTab=`, `?taxAccount=`). 옛 `/assets?portfolioTab=세금` 링크는 `utils/legacyTabRedirect.ts`가 옮김.
- `dashboard/AllocationHistoryCard` — 홈 "자산 추이" + 자산탭 투자현황(계좌를 고른 경우만, `accountId`·별도 storageKey·기본 접힘). 접힌 동안 차트 청크·이력을 받지 않는다
- `portfolio/AllocationCard` — 자산탭 비중 분석(국내/해외·지수). 하위 뷰 `portfolio/allocation/`. 종목별 비중은 아래 보유 종목 목록(비중 열·비중순)이 담당 — "종목" 보기를 다시 만들지 말 것.
- `assets/order/DirectOrderModal` — 계좌별 직접 매수·매도(실주문). 투자현황에서 **주문 가능한 계좌 하나를 골랐을 때만** 보유 행 버튼(`stockHoldings/HoldingOrderButtons`)과 "종목 매수"로 연다. 모의 배지는 `usesMockTrading`(`is_mock_mode`만 보면 안 됨), 해외는 지정가 기본, 장 밖은 경고만(`GET /orders/market-status`). **시장은 국내·NYSE·NASDAQ·AMEX만**(`isOrderableMarket` — 실행기가 그 밖 해외·`_US` 변형을 KRX 주문으로 보낸다, 서버 `constants.ORDER_ROUTABLE_MARKETS`와 같게 — 리밸런싱·AUTO도 실행기가 SKIPPED). 결과는 `OrderResultList` 재사용. 접수된 매도 수량은 동기화 전까지 보유에서 빼서 보여 준다(결과 화면 "지금 계좌 갱신"이 지운다). 매도일 때는 평단가를 보인다(해외는 달러, 달러 값이 없으면 원화). 매수일 때만 증권사 실시간 잔고로 주문가능 금액·"최대"(`directOrder.maxBuyQty`)를 보인다 — `sync_paused` 계좌는 부르지 않는다. 국내 지정가는 현재가의 1.3/0.7배를 넘거나 0.7/1.3배 미만이면 막는다(어떤 전일 종가로도 가격제한폭 밖), 현재가와 10% 넘게 다르면 국내·해외 모두 경고만(`limitPriceWarning`)
- `assets/AccountHistoryTab` — 계좌관리 "내역"(`?history=` 현금 흐름/매수 내역/매도 내역). 매수·매도는 `PeriodPurchasesTab` 하나를 `side`로 나눠 쓰고(응답도 하나) 행은 `assets/tradeHistory/`. 매매 기록 창(`TradeFormModal`)의 종목 칸은 `TradeStockField` — 매도는 고른 계좌의 보유 종목에서만, 전부 판 종목은 "전부 판 종목 찾기"(전체 검색)로. 보유분 시장은 검색과 달라(코스닥 "KOSPI", 토스·메리츠 해외 "US") 같은 종목 판정은 국내/해외만 맞춘다. 수수료(`TradeFeeField`)는 계좌에 저장된 국내/해외 요율 + 국내 주식 매도의 거래세(`useSellTaxRate`, 세율표·ETF 판별은 서버)로 자동 계산해 `fee` 한 칸에 합쳐 저장. 거래세율을 못 받으면 수수료만 채우지 않는다 — 기존 기록 수정과 추정 매수(역산 단가에 수수료가 들었을 수 있음)는 저절로 채우지 않는다.
- `rebalancing/GoalAdjustTab` — 목표 조정(추천·전술 서브탭). 상단 포트폴리오 선택기는 **전술 모드만**, 추천은 `RecommendationCard` 적용 영역 select에서 고름 — 선택은 둘 다 URL `portfolioId` 공유. 콘텐츠 ErrorBoundary/Suspense는 **`key={mode}`로 모드마다 새 경계** — React Router v7이 URL 변경을 `startTransition`으로 감싸 공유 경계면 이전 모드 화면이 남는다.
- `rebalancing/TacticalAllocationTab` — 전술 배분. 적용은 `POST /tactical/{id}/apply`(**주문 없음**) 후 포트폴리오 탭 실행 흐름으로. 차트 지표는 이 탭이 아니라 진단 탭. **설정 upsert는 항상 현재 `tilt_shift_pct`·`dip_shift_pct`·`use_macro`를 함께 보낸다**(생략 시 서버 기본값으로 덮임).
- `rebalancing/RecommendationCard` — 목표 역산 추천. 콜드 계산이 수십 초라 **카드 전체를 막지 않고 결과 영역만 로딩**. `RebalancingPage`가 같은 queryKey로 미리 발화.
- **자동화 설정 모달(`RebalancingAlertModalRouter`)의 호스트는 `PortfolioManageTab` 하나뿐** — 다른 진입점은 `portfolioId=<id>&openAlert=1`(`openAlert=dca`는 적립식 자동매수 프리셋) URL 파라미터로 요청. 모달을 직접 마운트하지 말 것.
- `invest/ChallengeSection` — 챌린지 탭. 홈 요약 `dashboard/ChallengeProgressCard`, 네비 빨간 점 `useChallengeNudge`(챌린지 목록으로 판정 — 기준일 20일은 백엔드 `_NUDGE_DAY_OF_MONTH`와 같게).
- `invest/GoalSettingWizard` — 목표 최초 설정 6단계 마법사(`InvestPlanPage`의 재설정 모달과 별개).
- `invest/RetirementPlanCard` — 적립 계획 탭 "은퇴 생활비 계획". 계산은 프론트 `utils/retirementPlan`만(서버는 저장만), 가정 기본값은 `constants/retirementPlan.ts`(DB NULL = 기본값, 범위는 서버 `GoalUpdate`와 같게). 비교는 **미래 금액끼리**. 은퇴 연도·출생연도는 적립 계획·추천과 같은 값.
- `invest/FxPlanCard` — 계획 › 환전 탭(`GET /invest/fx-plan`). 구간 알림은 `syncFxPlanAlerts`로 한 번에 맞춘다(서버 규칙은 백엔드 `fx_plan_service`). 알림 등록 상태 `utils/fxPlanAlerts.planAlertState`는 **범위(`portfolioId`/`fxNeedId`)를 넣어 비교** — 항목 알림은 `portfolio_id`가 null이라 범위 없이 비교하면 적립 계획 알림으로 센다. `InvestPlanPage`가 `FX_PLAN_DEFAULT_MONTHS`로 프리페치하므로 카드 기본 기간과 맞출 것. 하단 `FxExtraNeedsSection`(추가 환전)은 상태 분기 밖 — 해외 포트폴리오가 없어도 보인다. 보관 계좌가 적립 계획 보유 달러를 줄이므로 `invalidateFxExtraNeedData`가 `fxPlanBase`도 지운다. 판정은 `invest/FxVerdictBlock`(단계는 서버) — 환율 옆 배지가 1년 zone 배지를 대신하고, 위치는 한 줄 요약, 급등락·참고만 요약 줄 끝 "근거" 버튼(POSITION 근거는 화면에 안 씀). 급한 금액 배너가 환전 대기 안내를 대신하고, `verdict` 없는 옛 캐시만 zone 배지·기존 대기 배너.
- `invest/FxGainCard` — 환전 탭 환차손익(`GET /invest/fx-gain`). `FxPlanCard`의 상태 분기 밖이라 해외 포트폴리오가 없어도 보인다. 투자현황 한 줄도 같은 쿼리(고른 계좌), **홈에는 표시하지 않는다**(사용자 결정). 평균 환율 입력은 `assets/FxAvgRateSection`(계좌 수정 화면, 즉시 저장)
- `invest/DipBuyCard` — 적립 계획 탭 "낙폭 추매 안내"(주문 없음). ETF 목록은 **대안**(하나만 산다), 후보가 추천 등록 후보라 `invalidateGoalRecommendationData`도 이 카드를 지운다. 앵커 `#dip-buy`(`DIP_BUY_ANCHOR`)는 백엔드 링크·푸시와 같아야 함. `DEFAULT_DIP_BUY_TIERS`·`utils/dipBuyAllocation.shrinkAllocations`는 백엔드(`DEFAULT_TIERS`·`shrink_allocations`)와 **같은 규칙**. 계좌 여윳돈 모드의 `reserve_krw`는 서버 계산값 — 직접 입력 칸은 `manual_reserve_krw`로 채운다. 설정 모달의 계좌별 금액은 계좌 목록으로 낸 **미리보기**(서버는 은행을 최신 스냅샷, 여행 달러 제외). "잔액이 오래됐어요"는 연동 계좌만(`is_manual` 제외 — 수기는 고쳐야 반영돼 잔액 반영 안내로)

**Android 홈 위젯**: `useWidget.ts` ↔ `plugins/WidgetPlugin.ts` ↔ 네이티브 `android/app/src/main/java/com/growlio/app/{GrowlioWidget,WidgetPlugin}.java` — 위젯 UI 변경 시 Java도 함께.
