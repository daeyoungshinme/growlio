import { useCallback, useEffect, useRef } from "react";
import { ArrowLeft, Mail, Activity } from "lucide-react";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSwipeTabs } from "@/hooks/useSwipeNavigation";
import { useCollapsible } from "@/hooks/useCollapsible";
import { useGoalAchievementAlertsToggle } from "@/hooks/useGoalAchievementAlertsToggle";
import { useMonthlyReportAlertsToggle } from "@/hooks/useMonthlyReportAlertsToggle";
import { useYearEndTaxReminderToggle } from "@/hooks/useYearEndTaxReminderToggle";
import { useRecommendationDriftAlertToggle } from "@/hooks/useRecommendationDriftAlertToggle";
import { useChallengeRemindersToggle } from "@/hooks/useChallengeRemindersToggle";
import { ToggleRow } from "@/components/common/ToggleRow";
import CollapsibleCard from "@/components/common/CollapsibleCard";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import Tabs from "@/components/common/Tabs";
import RebalancingAlertSummaryCard from "@/components/settings/RebalancingAlertSummaryCard";
import AutomationHealthNote from "@/components/settings/AutomationHealthNote";
import { ExchangeRateAlertSection } from "@/components/settings/ExchangeRateAlertSection";
import { StockPriceAlertSection } from "@/components/settings/StockPriceAlertSection";
import { MarketSignalAlertSection } from "@/components/settings/MarketSignalAlertSection";
import { NotificationEmailSection } from "@/components/settings/NotificationEmailSection";
import { SectionCard } from "@/components/settings/shared";
import { REPORT_ALERT_FIELDS, countEnabled } from "@/utils/notificationAlertGroups";
import { TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { invalidateSettingsData } from "@/utils/queryInvalidation";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { alertInboxUrl, investPlanUrl } from "@/utils/tabUrl";
import { isLegacyAlertHistoryTab } from "@/utils/legacyTabRedirect";
import { settingsQuery } from "@/api/queryOptions";
import { ALERT_TABS, MARKET_ALERT_SECTION, type AlertTab } from "@/constants/tabs";

/** 설정탭 "알림 설정" 딥링크 진입점 — 카테고리별 그룹(정기 리포트·요약/즉시 알림/시장 모니터링) +
 * 환율/주가 탭을 별도 라우트로 분리해 `SettingsPage.tsx`의 3중 중첩(SectionCard›
 * CollapsibleCard×3›내부 pill탭)을 완화한다(2026-07-26). */
export default function NotificationSettingsPage() {
  // 하위 탭은 URL(`?atab=`)과 동기화 — 새로고침·뒤로가기에도 보던 탭이 유지된다(AssetsPage 패턴과 동일).
  // `atab=시장 신호 알림`은 탭이 아니라 "시장 모니터링" 카드를 펼치는 특수값(이미 발송된 링크 호환으로 유지).
  const [searchParams, setSearchParams] = useSearchParams();
  const rawAlertTab = searchParams.get("atab");
  const alertTab: AlertTab = (ALERT_TABS as readonly string[]).includes(rawAlertTab ?? "")
    ? (rawAlertTab as AlertTab)
    : ALERT_TABS[0];
  const setAlertTab = useCallback(
    (next: AlertTab) => {
      setSearchParams(
        (prev) => {
          prev.set("atab", next);
          return prev;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const alertTabContentRef = useRef<HTMLDivElement>(null);
  useSwipeTabs(alertTabContentRef, ALERT_TABS, alertTab, setAlertTab);

  const qc = useQueryClient();
  const {
    enabled: goalAlertsEnabled,
    toggle: toggleGoalAlerts,
    isPending: goalAlertsPending,
  } = useGoalAchievementAlertsToggle();
  const {
    enabled: monthlyReportEnabled,
    toggle: toggleMonthlyReport,
    isPending: monthlyReportPending,
  } = useMonthlyReportAlertsToggle();
  const {
    enabled: yearEndTaxReminderEnabled,
    toggle: toggleYearEndTaxReminder,
    isPending: yearEndTaxReminderPending,
  } = useYearEndTaxReminderToggle();
  const {
    enabled: recommendationDriftAlertEnabled,
    toggle: toggleRecommendationDriftAlert,
    isPending: recommendationDriftAlertPending,
  } = useRecommendationDriftAlertToggle();
  const {
    enabled: challengeRemindersEnabled,
    toggle: toggleChallengeReminders,
    isPending: challengeRemindersPending,
  } = useChallengeRemindersToggle();

  const [isReportAlertsOpen, toggleReportAlertsOpen] = useCollapsible(
    false,
    "growlio:settings:report-alerts-open",
  );
  const [isMarketAlertsOpen, toggleMarketAlertsOpen, setMarketAlertsOpen] = useCollapsible(
    false,
    "growlio:settings:market-alerts-open",
  );
  useEffect(() => {
    // 딥링크 값이 바뀔 때만 펼친다(setMarketAlertsOpen은 참조 고정)
    if (rawAlertTab === MARKET_ALERT_SECTION) setMarketAlertsOpen(true);
  }, [rawAlertTab, setMarketAlertsOpen]);

  const reportAlertsEnabledCount = countEnabled([
    monthlyReportEnabled,
    yearEndTaxReminderEnabled,
    recommendationDriftAlertEnabled,
    challengeRemindersEnabled,
  ]);

  const {
    data: current,
    isLoading: settingsLoading,
    refetch: refetchSettings,
  } = useQuery(settingsQuery);

  const invalidateSettings = () => invalidateSettingsData(qc);

  // 옛 "발송 이력" 탭 링크는 수신함 화면으로(plans/268 A) — 훅을 모두 부른 뒤에 보낸다
  if (isLegacyAlertHistoryTab(rawAlertTab)) return <Navigate to={alertInboxUrl()} replace />;

  return (
    <div className="space-y-6 max-w-xl">
      <h1 className="sr-only">알림 설정</h1>
      <Link
        to="/settings"
        className={`gap-2 -ml-1 px-1 text-sm text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-300 ${TOUCH_TARGET_ROW} w-auto inline-flex`}
      >
        <ArrowLeft size={18} />
        설정
      </Link>

      {/* 카드 중첩(외곽 SectionCard 안에 SectionCard 3개)을 평탄화 — 각 섹션이 최상위 카드(U14) */}
      <SectionCard title="리밸런싱 자동화">
        <RebalancingAlertSummaryCard />
        <AutomationHealthNote />
      </SectionCard>

      {/* 설정을 못 받았으면 폼·스위치를 그리지 않는다 — 빈 이메일 칸을 저장하면 저장해 둔 주소가 지워지고,
          기본값 스위치가 실제 상태처럼 보인다(plans/223) */}
      {current ? (
        <>
          {/* 공통 알림 수신 이메일 — 전체 알림 유형에 적용 */}
          <NotificationEmailSection
            key={current.notification_email ?? ""}
            userEmail={current.user_email}
            savedEmail={current.notification_email}
            onSettingsChange={invalidateSettings}
          />

          <CollapsibleCard
            icon={Mail}
            title="정기 리포트·요약"
            isOpen={isReportAlertsOpen}
            onToggle={toggleReportAlertsOpen}
            collapsedHint={`${REPORT_ALERT_FIELDS.length}개 중 ${reportAlertsEnabledCount}개 켜짐`}
          >
            <ToggleRow
              title="월간 리포트"
              description="매월 1일 전월 포트폴리오 요약을 이메일로 보내드립니다."
              checked={monthlyReportEnabled}
              disabled={monthlyReportPending}
              onChange={toggleMonthlyReport}
            />

            <div className="border-t border-gray-100 dark:border-gray-800 pt-2 mt-2">
              <ToggleRow
                title="연말 절세 리마인더"
                description="11~12월 매주 월요일, 활용 가능한 절세 방법(손실수확·공제한도)을 요약해 보내드립니다."
                checked={yearEndTaxReminderEnabled}
                disabled={yearEndTaxReminderPending}
                onChange={toggleYearEndTaxReminder}
              />
            </div>

            <div className="border-t border-gray-100 dark:border-gray-800 pt-2 mt-2">
              <ToggleRow
                title="추천 비중 변화 알림"
                description="매주 월요일, 목표 역산 추천 비중이 기준 포트폴리오의 현재 목표 비중과 유의미하게 달라지면 이메일/푸시로 알려드립니다."
                checked={recommendationDriftAlertEnabled}
                disabled={recommendationDriftAlertPending}
                onChange={toggleRecommendationDriftAlert}
              />
            </div>

            <div className="border-t border-gray-100 dark:border-gray-800 pt-2 mt-2">
              <ToggleRow
                title="적립 챌린지 알림"
                description="매월 25일 이번 달 적립 독려, 매월 1일 지난달 결산·연속 적립 현황을 이메일/푸시로 알려드립니다."
                checked={challengeRemindersEnabled}
                disabled={challengeRemindersPending}
                onChange={toggleChallengeReminders}
              />
            </div>
          </CollapsibleCard>

          {/* 토글 1개짜리 접힘 카드는 여는 수고만 늘려 바로 보이게 (docs/plans/67 P1-17) */}
          <div className="card">
            <ToggleRow
              title="목표 달성 알림"
              description="투자·입금·배당 목표를 달성하면 이메일·푸시로 알려드립니다."
              checked={goalAlertsEnabled}
              disabled={goalAlertsPending}
              onChange={toggleGoalAlerts}
            />
          </div>
        </>
      ) : settingsLoading ? (
        <SkeletonCard rows={4} />
      ) : (
        <div className="card">
          <EmptyState
            compact
            title="알림 설정을 불러오지 못했습니다."
            action={{ label: "다시 시도", onClick: () => void refetchSettings() }}
          />
        </div>
      )}

      {/* 적립 화면에서 켜고 끄는 알림 — 설정에 없어 "어디서 끄나"를 찾을 수 없던 것을 위치만 안내(plans/150 A3) */}
      <SectionCard title="적립 관련 알림">
        <div>
          <p className="text-sm text-gray-700 dark:text-gray-300 mb-1">낙폭 추매 안내</p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            나스닥·S&P500이 고점 대비 정한 구간까지 내려오면 여윳돈 추매 금액을 알려드려요.
          </p>
          <Link
            to={`${investPlanUrl("적립 계획")}#dip-buy`}
            className={`${TOUCH_TARGET_ROW} text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline`}
          >
            계획 › 적립 계획 › 낙폭 추매에서 설정 →
          </Link>
        </div>
        <div className="mt-3 border-t border-gray-100 dark:border-gray-700 pt-3">
          <p className="text-sm text-gray-700 dark:text-gray-300 mb-1">적립 예수금 부족 알림</p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            정기 적립식 자동매수를 켠 포트폴리오는 실행 1~3일 전 예수금이 월 적립액보다 적으면
            자동으로 알려드려요.
          </p>
          <Link
            to={rebalancingUrl({ tab: "포트폴리오" })}
            className={`${TOUCH_TARGET_ROW} text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline`}
          >
            리밸런싱 › 포트폴리오에서 자동화 보기 →
          </Link>
        </div>
      </SectionCard>

      <CollapsibleCard
        icon={Activity}
        title="시장 모니터링"
        isOpen={isMarketAlertsOpen}
        onToggle={toggleMarketAlertsOpen}
        collapsedHint="시장 위험 신호 등급 전환 알림 + 평일 아침 요약 · 전술 국면 알림"
      >
        <MarketSignalAlertSection embedded />
        {/* 전술 국면 알림은 포트폴리오별 설정이라 여기선 위치만 알린다 — 시장 관련 알림을 한 목록에서 찾게(plans/64 S4) */}
        <div className="mt-4 border-t border-gray-100 dark:border-gray-700 pt-3">
          <p className="text-sm text-gray-700 dark:text-gray-300 mb-1">전술 배분 국면 전환 알림</p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            나스닥·S&P500 전술 배분을 켠 포트폴리오의 국면이 바뀌면 알려드려요. 포트폴리오마다 켜고
            끌 수 있어요.
          </p>
          <Link
            to={rebalancingUrl({ tab: "목표 조정", mode: "전술" })}
            className={`${TOUCH_TARGET_ROW} text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline`}
          >
            리밸런싱 › 비중 조정 › 전술에서 설정 →
          </Link>
        </div>
      </CollapsibleCard>

      {/* 알림 탭 */}
      <Tabs
        tabs={ALERT_TABS}
        activeTab={alertTab}
        onChange={setAlertTab}
        variant="pill"
        fullWidth
      />

      <div ref={alertTabContentRef}>
        {alertTab === "환율 알림" && <ExchangeRateAlertSection />}
        {alertTab === "주가 알림" && <StockPriceAlertSection />}
      </div>
    </div>
  );
}
