import { useState, lazy, Suspense } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  DIP_BUY_INDEXES,
  DIP_BUY_VS_TACTICAL_NOTE,
  type DipBuyIndex,
  type DipBuyRule,
  type DipBuyStatus,
} from "@/api/dipBuy";
import InfoTip from "@/components/common/InfoTip";
import { dipBuyQuery } from "@/api/queryOptions";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import DipBuyEmptyIndex from "@/components/invest/dipBuy/DipBuyEmptyIndex";
import DipBuyRuleView from "@/components/invest/dipBuy/DipBuyRuleView";
import ReserveBreakdown from "@/components/invest/dipBuy/ReserveBreakdown";
import { isStaleReserveAccount } from "@/components/invest/dipBuy/dipBuyFormat";
// 설정·규칙 모달(zod 스키마)은 열 때만 받는다 — 적립 계획 탭 첫 진입에 zod 청크를 끌어오지 않게(plans/184 C3)
const DipBuySettingsModal = lazy(() => import("@/components/invest/DipBuySettingsModal"));
const DipBuyRuleModal = lazy(() => import("@/components/invest/DipBuyRuleModal"));
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { assetManagementUrl } from "@/utils/tabUrl";
import { fmtKrw, parseYmd } from "@/utils/format";

const WEEKDAYS = "일월화수목금토";

function dateLabel(ymd: string): string {
  const { year, month, day } = parseYmd(ymd);
  const weekday = WEEKDAYS[new Date(year, month - 1, day).getDay()] ?? "";
  return `${month}월 ${day}일(${weekday})`;
}

function notifyLabel(data: DipBuyStatus): string {
  const s = data.settings;
  if (!s) return "";
  if (!s.is_active) return "알림 꺼짐";
  if (s.notify_mode === "ON_REACH") return "알림: 구간 도달 다음 날 아침";
  const next = data.next_notify_date ? ` · 다음 ${dateLabel(data.next_notify_date)}` : "";
  return `알림: 매달 ${s.notify_day}일${next}`;
}

/**
 * 계획 › 적립 계획 "낙폭 추매 안내"(plans/147·148) — 적립은 그대로, 사용자당 여윳돈 하나를 지수별 규칙 몫·낙폭
 * 구간으로 나눠 금액과 추천 후보 ETF별 수량을 안내. 포트폴리오와 무관, 주문 없음
 */
export default function DipBuyCard() {
  const { data, isLoading, isError, refetch } = useQuery(dipBuyQuery);
  const [editingSettings, setEditingSettings] = useState(false);
  // 기존 규칙 편집 또는 { index } = 그 지수 규칙 새로 추가
  const [editingRule, setEditingRule] = useState<DipBuyRule | { index: DipBuyIndex } | null>(null);

  if (isLoading) return <SkeletonCard rows={4} height="h-5" />;
  if (isError && !data) {
    return (
      <EmptyState
        title="추매 안내를 불러오지 못했습니다."
        action={{ label: "다시 시도", onClick: () => void refetch() }}
        compact
      />
    );
  }

  const settings = data?.settings ?? null;
  const rules = data?.rules ?? [];
  const resetPct = data?.reset_drawdown_pct ?? 3;
  const usedIndexes = new Set(rules.map((r) => r.index_ticker));
  const availableIndexes = DIP_BUY_INDEXES.filter((i) => !usedIndexes.has(i));
  // 서버가 배분을 소수 둘째 자리로 줄이므로 합이 99.99000000000001처럼 보이지 않게 반올림
  const allocationTotal =
    Math.round(rules.reduce((sum, r) => sum + r.allocation_pct, 0) * 100) / 100;
  const poolKrw = (settings?.reserve_krw ?? 0) + rules.reduce((sum, r) => sum + r.spent_krw, 0);
  const ruleByIndex = new Map(rules.map((r) => [r.index_ticker, r]));
  const editing = editingRule && "id" in editingRule ? editingRule : null;
  const fromAccounts = settings?.reserve_source === "ACCOUNTS";
  const reserveAccounts = fromAccounts ? (settings?.reserve_accounts ?? []) : [];
  const staleAccounts = reserveAccounts.filter(isStaleReserveAccount);
  const missingAccounts = fromAccounts ? (settings?.missing_account_count ?? 0) : 0;
  // 수기 계좌는 사용자가 잔액을 고쳐야 추매가 빠진다 — 반영 전 추매가 남아 있으면 그 방법을 알린다
  const manualPending =
    reserveAccounts.some((a) => a.is_manual) && (settings?.pending_spent_krw ?? 0) > 0;

  return (
    <div className="space-y-4">
      {/* 첫 문장만 — 쓰는 법·전술 웅덩이와의 구분은 탭해서 보기(plans/150 C2·C3) */}
      <p className="text-xs text-gray-500 dark:text-gray-400 break-keep">
        매달 적립은 그대로 두고, 모아 둔 여윳돈을 지수가 52주 고점 대비 내려간 구간마다 나눠 사도록
        알려드려요.
        <InfoTip
          label="낙폭 추매 안내 설명"
          className="ml-0.5 align-middle"
          content={
            <>
              적립금을 줄여 모은 돈이 아니라 원래 투자하지 않던 여윳돈일 때 쓰세요. 주문은 직접 넣고
              &lsquo;추매했어요&rsquo;로 기록하면 여윳돈에서 빠져요. {DIP_BUY_VS_TACTICAL_NOTE}
            </>
          }
        />
      </p>

      {settings ? (
        <section className="flex items-start justify-between gap-2 rounded-xl bg-gray-50 dark:bg-gray-900/40 p-3">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-gray-800 dark:text-gray-200">
              남은 여윳돈 {fmtKrw(settings.reserve_krw)}
              {fromAccounts && (
                <span className="ml-1 text-xs font-normal text-gray-500 dark:text-gray-400">
                  계좌 {reserveAccounts.length}개 기준
                  <InfoTip
                    label="계좌 여윳돈 구성"
                    className="ml-0.5 align-middle"
                    content={<ReserveBreakdown settings={settings} />}
                  />
                </span>
              )}
            </p>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              {data && notifyLabel(data)}
              {rules.length > 0 && ` · 배분 ${allocationTotal}%`}
            </p>
            {fromAccounts && manualPending && (
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 break-keep">
                추매한 금액을{" "}
                <Link to={assetManagementUrl()} className="underline">
                  계좌관리
                </Link>
                에서 수기 계좌 잔액에 반영하면 여윳돈이 맞춰져요.
              </p>
            )}
            {fromAccounts && (staleAccounts.length > 0 || missingAccounts > 0) && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-300 break-keep">
                {missingAccounts > 0
                  ? `고른 계좌 중 ${missingAccounts}개가 없어졌어요. 설정에서 계좌를 다시 골라주세요. `
                  : ""}
                {staleAccounts.length > 0 && (
                  <>
                    {staleAccounts.map((a) => a.name).join(", ")} 잔액이 오래됐어요 —{" "}
                    <Link to={assetManagementUrl()} className="underline">
                      계좌관리에서 동기화
                    </Link>
                  </>
                )}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => setEditingSettings(true)}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} shrink-0 text-xs text-blue-500 dark:text-blue-400 hover:underline`}
          >
            설정
          </button>
        </section>
      ) : (
        <EmptyState
          title="아직 추매 여윳돈을 정하지 않았어요"
          description="여윳돈과 알림 시점을 정한 뒤 나스닥100·S&P500 규칙을 추가하면 추매 금액과 살 ETF를 알려드려요."
          action={{ label: "여윳돈 정하기", onClick: () => setEditingSettings(true) }}
          compact
        />
      )}

      {data && data.dca_held_portfolios.length > 0 && data.due_amount_krw > 0 && (
        <p className="rounded-lg bg-gray-50 dark:bg-gray-900/40 px-3 py-2 text-xs text-gray-600 dark:text-gray-300 break-keep">
          {data.dca_held_portfolios.join(", ")} 적립 자동매수는 전술 방어 국면이라 보류 중이에요.
          추매는 적립과 별개인 여윳돈 안내예요.{" "}
          <Link to={rebalancingUrl({ tab: "목표 조정", mode: "전술" })} className="underline">
            전술 국면 보기
          </Link>
        </p>
      )}

      {/* 지수마다 항상 한 칸 — 규칙이 없는 지수도 낙폭과 추가 버튼을 보여준다 */}
      {DIP_BUY_INDEXES.map((index) => {
        const rule = ruleByIndex.get(index);
        return rule ? (
          <DipBuyRuleView
            key={index}
            rule={rule}
            resetPct={rule.reset_drawdown_pct ?? resetPct}
            hasCandidates={data?.has_candidates ?? false}
            reserveAccounts={reserveAccounts}
            fromAccounts={fromAccounts}
            onEdit={() => setEditingRule(rule)}
          />
        ) : (
          <DipBuyEmptyIndex
            key={index}
            index={index}
            drawdownPct={data?.index_drawdowns?.[index] ?? null}
            canAdd={settings != null}
            onAdd={() => setEditingRule({ index })}
          />
        );
      })}

      <Suspense fallback={null}>
        {editingSettings && (
          <DipBuySettingsModal settings={settings} onClose={() => setEditingSettings(false)} />
        )}
        {editingRule && (
          <DipBuyRuleModal
            rule={editing}
            initialIndex={"index" in editingRule ? editingRule.index : undefined}
            availableIndexes={availableIndexes}
            otherRules={rules.filter((r) => r.id !== editing?.id)}
            poolKrw={poolKrw}
            onClose={() => setEditingRule(null)}
          />
        )}
      </Suspense>
    </div>
  );
}
