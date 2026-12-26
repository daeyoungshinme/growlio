import { useEffect, useId, useState } from "react";
import { ArrowLeft, Bell, ChevronRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { fetchAlertHistory, markAlertsSeen, type AlertHistoryItem } from "@/api/alerts";
import { alertHistoryLink } from "@/utils/alertHistoryLink";
import EmptyState from "@/components/common/EmptyState";
import { SectionCard } from "@/components/settings/shared";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { LABEL_SM, SELECT_SM } from "@/constants/inputStyles";
import { invalidateAlertInboxData } from "@/utils/queryInvalidation";
import { notificationSettingsUrl } from "@/utils/tabUrl";

const ALERT_TYPE_LABELS: Record<string, string> = {
  EXCHANGE_RATE: "환율 알림",
  REBALANCING: "리밸런싱 알림",
  STOCK_PRICE: "주가 알림",
  MARKET_SIGNAL: "시장 신호 알림",
  MARKET_SIGNAL_DIGEST: "시장신호 평일 요약",
  GOAL_ASSET: "자산 목표 달성 알림",
  GOAL_DEPOSIT: "입금 목표 달성 알림",
  GOAL_DIVIDEND: "배당 목표 달성 알림",
  MONTHLY_REPORT: "월간 리포트",
  RECOMMENDATION_DRIFT: "추천 비중 변화 알림",
  CHALLENGE_REMINDER: "적립 챌린지 독려 알림",
  CHALLENGE_WRAPUP: "적립 챌린지 월간 결산",
  DCA_CASH_SHORTFALL: "적립매수 예수금 부족",
  DCA_DIP_BUY: "낙폭 추매 안내",
  DCA_MISSED: "정기 적립 자동매수 빠짐",
  YEAR_END_TAX_REMINDER: "연말 절세 리마인더",
  TACTICAL_REGIME: "전술 배분 국면 전환",
  TACTICAL_DIP: "전술 배분 웅덩이 매수",
};

const ALERT_HISTORY_PAGE_SIZE = 50;

/** 이력 한 행 — 열 화면이 있으면 링크로 */
function AlertHistoryRow({
  item,
  children,
}: {
  item: AlertHistoryItem;
  children: React.ReactNode;
}) {
  const link = alertHistoryLink(item);
  const className = `flex items-start gap-2.5 p-2.5 rounded-lg ${
    item.unread ? "bg-blue-50/60 dark:bg-blue-950/30" : "bg-gray-50 dark:bg-gray-800/50"
  }`;
  if (!link) return <div className={className}>{children}</div>;
  return (
    <Link
      to={link}
      className={`${className} hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors`}
    >
      {children}
      <ChevronRight size={14} className="mt-0.5 shrink-0 text-gray-300 dark:text-gray-600" />
    </Link>
  );
}

function AlertHistorySection() {
  const typeSelectId = useId();
  const qc = useQueryClient();
  // 수신함을 열었다 — 지금까지 온 알림을 확인한 것으로(내비 점·설정 행이 꺼진다). 보던 목록의 "새" 점은 그대로 둔다
  useEffect(() => {
    markAlertsSeen()
      .then(() => invalidateAlertInboxData(qc))
      .catch(() => {});
  }, [qc]);
  const [alertType, setAlertType] = useState<string | null>(null);
  // skip으로 다음 페이지를 이어 붙인다 — limit을 키우면 백엔드 상한(200)을 넘는 순간 422로 섹션 전체가 오류가 됐다(plans/90 B1)
  const { data, isLoading, isFetchingNextPage, isError, refetch, hasNextPage, fetchNextPage } =
    useInfiniteQuery({
      queryKey: QUERY_KEYS.alertHistoryPagesFor(alertType),
      queryFn: ({ pageParam }) =>
        fetchAlertHistory({
          skip: pageParam,
          limit: ALERT_HISTORY_PAGE_SIZE,
          ...(alertType ? { alert_type: alertType } : {}),
        }),
      initialPageParam: 0,
      getNextPageParam: (lastPage, pages) =>
        lastPage.length < ALERT_HISTORY_PAGE_SIZE
          ? undefined
          : pages.length * ALERT_HISTORY_PAGE_SIZE,
      staleTime: STALE_TIME.SHORT,
    });
  const history = data?.pages.flat();

  return (
    <SectionCard
      title="알림 수신함"
      badge={
        <Link
          to={notificationSettingsUrl()}
          className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline"
        >
          알림 설정 →
        </Link>
      }
    >
      <div className="mb-3 flex items-center gap-2">
        <label htmlFor={typeSelectId} className={`${LABEL_SM} shrink-0`}>
          유형
        </label>
        <select
          id={typeSelectId}
          value={alertType ?? ""}
          onChange={(e) => setAlertType(e.target.value || null)}
          className={SELECT_SM}
        >
          <option value="">전체</option>
          {Object.entries(ALERT_TYPE_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {isLoading ? (
        <div className="h-20 bg-gray-50 dark:bg-gray-800 rounded-sm animate-pulse" />
      ) : isError ? (
        <EmptyState
          title="알림 이력을 불러오지 못했습니다."
          action={{ label: "다시 시도", onClick: () => void refetch() }}
          compact
        />
      ) : !history || history.length === 0 ? (
        <p className="text-xs text-gray-400 dark:text-gray-500 py-2">
          {alertType ? "이 유형으로 발송된 알림이 없습니다." : "발송된 알림 이력이 없습니다."}
        </p>
      ) : (
        <>
          {/* 페이지 스크롤 안의 중첩 스크롤(max-h-64) 제거 — 개수는 아래 "더 보기"가 제한 (docs/plans/67 P1-17) */}
          <div className="space-y-2">
            {history.map((item: AlertHistoryItem) => (
              <AlertHistoryRow key={item.id} item={item}>
                <Bell size={13} className="text-blue-400 mt-0.5 shrink-0" />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-medium text-blue-600 dark:text-blue-400">
                      {ALERT_TYPE_LABELS[item.alert_type] ?? item.alert_type}
                    </span>
                    {item.unread && (
                      <span className="rounded-full bg-red-50 px-1.5 text-xs font-medium text-red-600 dark:bg-red-950/40 dark:text-red-400">
                        새 알림
                      </span>
                    )}
                    <span className="text-xs text-gray-400 dark:text-gray-500">
                      {new Date(item.created_at).toLocaleString("ko-KR", {
                        month: "numeric",
                        day: "numeric",
                        hour: "numeric",
                        minute: "2-digit",
                      })}
                    </span>
                  </div>
                  <p className="text-xs text-gray-600 dark:text-gray-300 mt-0.5 leading-relaxed">
                    {item.message}
                  </p>
                </div>
              </AlertHistoryRow>
            ))}
          </div>
          {hasNextPage && (
            <button
              onClick={() => void fetchNextPage()}
              disabled={isFetchingNextPage}
              className={`w-full mt-2 ${TOUCH_HEIGHT_MIN} text-sm font-medium text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/30 rounded-lg transition-colors disabled:opacity-50`}
            >
              {isFetchingNextPage ? "불러오는 중..." : "더 보기"}
            </button>
          )}
        </>
      )}
    </SectionCard>
  );
}

/** 알림 수신함(plans/268 A) — 예전엔 알림 설정 화면의 "발송 이력" 탭이었다. 옛 링크는 `NotificationSettingsPage`가 여기로 보낸다 */
export default function AlertInboxPage() {
  return (
    <div className="space-y-6 max-w-xl">
      <h1 className="sr-only">알림 수신함</h1>
      <Link
        to="/settings"
        className={`gap-2 -ml-1 px-1 text-sm text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-300 ${TOUCH_TARGET_ROW} w-auto inline-flex`}
      >
        <ArrowLeft size={18} />
        설정
      </Link>
      <AlertHistorySection />
    </div>
  );
}
