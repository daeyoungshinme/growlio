import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { arrayMove } from "@dnd-kit/sortable";
import { DragEndEvent } from "@dnd-kit/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Portfolio,
  PortfolioItem,
  createPortfolio,
  deletePortfolio,
  reorderPortfolios,
  updatePortfolio,
} from "@/api/portfolios";
import { PortfolioDriftSummary } from "@/api/rebalancing";
import { batchSetTargetPortfolio, type AccountTaxType, type InvestmentHorizon } from "@/api/assets";
// 편집기·자동화 설정 모달은 열 때만 받는다 — 목록만 보는 방문에서 탭 청크를 줄인다(plans/125 E5)
const UnifiedPortfolioEditor = lazy(() => import("./UnifiedPortfolioEditor"));
import PortfolioListSection from "./PortfolioListSection";
import ErrorBoundary from "@/components/ErrorBoundary";
import ConfirmModal from "@/components/common/ConfirmModal";
const RebalancingAlertModalRouter = lazy(
  () => import("@/components/rebalancing/RebalancingAlertModalRouter"),
);
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import { invalidatePortfolioData, invalidateAccountData } from "@/utils/queryInvalidation";
import { activeAlertsOnly, mergeAlertsByPortfolio } from "@/utils/portfolio";
import { isStockAccount } from "@/utils/accounts";
import { useRegisterRefresh } from "@/hooks/useRegisterRefresh";
import {
  accountsQuery,
  driftSummaryQuery,
  portfoliosQuery,
  rebalancingAlertsQuery,
} from "@/api/queryOptions";

interface Props {
  selectedPortfolioId?: string;
  onAnalyze: (portfolioId: string) => void;
  /** 추천 비중 카드 등에서 "이 비중으로 새 포트폴리오 만들기"를 눌렀을 때 채울 초기 종목/이름/분석 대상 계좌. */
  prefillItems?: PortfolioItem[] | null;
  prefillName?: string;
  prefillAccountIds?: string[] | null;
  /** prefillItems를 소비(편집 모달 오픈)한 뒤 부모 state를 비우도록 알린다 — 재오픈 방지. */
  onPrefillConsumed?: () => void;
}

export default function PortfolioManageTab({
  selectedPortfolioId,
  onAnalyze,
  prefillItems,
  prefillName,
  prefillAccountIds,
  onPrefillConsumed,
}: Props) {
  const qc = useQueryClient();

  const {
    data: portfoliosRaw,
    isLoading,
    isError: portfoliosError,
    refetch: refetchPortfolios,
  } = useQuery(portfoliosQuery);

  const handleRefresh = useCallback(async () => {
    await refetchPortfolios();
  }, [refetchPortfolios]);
  useRegisterRefresh(handleRefresh);
  const portfolios = useMemo(
    () => (Array.isArray(portfoliosRaw) ? portfoliosRaw : []),
    [portfoliosRaw],
  );

  const [localOrder, setLocalOrder] = useState<string[]>([]);
  const sortedPortfolios = useMemo(() => {
    if (!localOrder.length || localOrder.length !== portfolios.length) return portfolios;
    const orderMap = new Map(localOrder.map((id, i) => [id, i]));
    return [...portfolios].sort(
      (a, b) => (orderMap.get(a.id) ?? Infinity) - (orderMap.get(b.id) ?? Infinity),
    );
  }, [portfolios, localOrder]);

  const { data: accountsRaw } = useQuery(accountsQuery);
  const accounts = Array.isArray(accountsRaw) ? accountsRaw : [];
  const activeAccounts = accounts.filter((a) => a.is_active);
  const stockAccounts = activeAccounts.filter((a) => isStockAccount(a.asset_type));

  const { data: rebalancingAlertsRaw } = useQuery(rebalancingAlertsQuery);
  const rebalancingAlerts = useMemo(
    () => (Array.isArray(rebalancingAlertsRaw) ? rebalancingAlertsRaw : []),
    [rebalancingAlertsRaw],
  );
  const alertByPortfolioId = useMemo(
    () => mergeAlertsByPortfolio(rebalancingAlerts),
    [rebalancingAlerts],
  );
  // 배너의 "자동 실행 N·알림 M" 집계는 켜진 알림만 — 꺼진 알림은 카드에 "꺼짐"으로 따로 보인다
  const activeAlertByPortfolioId = useMemo(
    () => activeAlertsOnly(alertByPortfolioId),
    [alertByPortfolioId],
  );
  const alertPortfolioIds = useMemo(
    () => new Set(Object.keys(activeAlertByPortfolioId)),
    [activeAlertByPortfolioId],
  );
  const autoAlertCount = useMemo(
    () => Object.values(activeAlertByPortfolioId).filter((a) => a.mode === "AUTO").length,
    [activeAlertByPortfolioId],
  );

  // 서버가 포트폴리오 목록을 스스로 읽어 없으면 []를 준다 — 목록 응답을 기다리지 않고 함께 보낸다(plans/151 A9,
  // RebalancingStatusCard와 같음)
  const { data: driftSummaryRaw } = useQuery(driftSummaryQuery);
  const driftByPortfolioId = useMemo<Record<string, PortfolioDriftSummary>>(() => {
    const list = Array.isArray(driftSummaryRaw) ? driftSummaryRaw : [];
    return Object.fromEntries(list.map((s) => [s.portfolio_id, s]));
  }, [driftSummaryRaw]);

  const [editorOpen, setEditorOpen] = useState(false);
  const [editingPortfolio, setEditingPortfolio] = useState<Portfolio | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  // prefillItems가 있으면(추천 비중 카드에서 "새 포트폴리오 만들기" 클릭) 항상 신규 생성 모드로
  // 편집 모달을 연다 — editingPortfolio를 별도로 초기화할 필요 없이 렌더 시점에 파생시킨다.
  const isEditorOpen = editorOpen || !!prefillItems;
  const editingTarget = prefillItems ? null : editingPortfolio;

  function closeEditor() {
    setEditorOpen(false);
    setEditingPortfolio(null);
    onPrefillConsumed?.();
  }

  // 자동화 설정 모달의 유일한 호스트(U8) — 진단 탭 CTA·계획탭 배너 딥링크(마운트 시)와 아래 분석/실행
  // 패널(PortfolioExecutionTab, 마운트 이후)이 모두 `openAlert=1` URL 파라미터로 이 모달을 연다.
  // `openAlert=dca`는 같은 모달을 정기 적립식 자동매수 프리셋이 적용된 상태로 연다(계획탭 "자동매수 설정", M6).
  const [searchParams, setSearchParams] = useSearchParams();
  const openAlertParam = searchParams.get("openAlert");
  const openAlertRequested = openAlertParam === "1" || openAlertParam === "dca";
  // URL 값을 먼저 쓴다 — 새로 연 앱(푸시·새로고침)은 목록이 오기 전이라 selectedPortfolioId가 아직 비어 있다
  const [alertModalPortfolioId, setAlertModalPortfolioId] = useState<string | null>(() =>
    openAlertRequested ? (searchParams.get("portfolioId") ?? selectedPortfolioId ?? null) : null,
  );
  const [alertInitialPreset, setAlertInitialPreset] = useState<"dca" | undefined>(() =>
    openAlertParam === "dca" ? "dca" : undefined,
  );
  // 마운트 이후 들어온 요청은 openAlert 파라미터의 false→true 전환으로 감지(렌더 중 파생 상태 갱신 —
  // effect 내 setState 회피). 아래 effect가 파라미터를 지우면 true→false로 돌아가 같은 포트폴리오도 재요청 가능.
  const [prevOpenAlertRequested, setPrevOpenAlertRequested] = useState(openAlertRequested);
  if (openAlertRequested !== prevOpenAlertRequested) {
    setPrevOpenAlertRequested(openAlertRequested);
    const target = searchParams.get("portfolioId");
    if (openAlertRequested && target) {
      setAlertModalPortfolioId(target);
      setAlertInitialPreset(openAlertParam === "dca" ? "dca" : undefined);
    }
  }

  useEffect(() => {
    if (!searchParams.has("openAlert")) return;
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete("openAlert");
        return next;
      },
      { replace: true },
    );
  }, [searchParams, setSearchParams]);

  const selectedIds = useMemo(
    () => (selectedPortfolioId ? new Set([selectedPortfolioId]) : new Set<string>()),
    [selectedPortfolioId],
  );

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const currentIds = sortedPortfolios.map((p) => p.id);
    const oldIndex = currentIds.indexOf(active.id as string);
    const newIndex = currentIds.indexOf(over.id as string);
    const newOrder = arrayMove(currentIds, oldIndex, newIndex);
    setLocalOrder(newOrder);
    void reorderPortfolios(newOrder.map((id, i) => ({ id, sort_order: i }))).catch(() => {
      setLocalOrder(currentIds);
      toast("순서 변경에 실패했습니다");
    });
  }

  const createMut = useMutation({
    mutationFn: (args: {
      name: string;
      items: PortfolioItem[];
      base_type: string;
      account_ids: string[] | null;
      investment_horizon: InvestmentHorizon | null;
      tax_type: AccountTaxType | null;
      target_source: "MANUAL" | "RECOMMENDATION";
    }) => createPortfolio(args),
    onSuccess: (created) => {
      void invalidatePortfolioData(qc);
      closeEditor();
      // 만든 포트폴리오를 바로 선택·분석 — 추천에서 "새 포트폴리오 만들기"로 온 경우 목록에서 다시 찾아
      // 눌러야 하던 단계를 없앤다(기존 포트폴리오에 추천 적용 시와 같은 동작, plans/63 P3-2)
      if (created?.id) onAnalyze(created.id);
    },
    onError: (e) => toast(extractErrorMessage(e, "포트폴리오 저장에 실패했습니다"), "error"),
  });

  const updateMut = useMutation({
    mutationFn: (args: {
      id: string;
      name: string;
      items: PortfolioItem[];
      base_type: string;
      account_ids: string[] | null;
      investment_horizon: InvestmentHorizon | null;
      tax_type: AccountTaxType | null;
    }) =>
      updatePortfolio(args.id, {
        name: args.name,
        items: args.items,
        base_type: args.base_type,
        account_ids: args.account_ids,
        investment_horizon: args.investment_horizon,
        tax_type: args.tax_type,
      }),
    onSuccess: () => {
      void invalidatePortfolioData(qc);
      closeEditor();
    },
    onError: (e) => toast(extractErrorMessage(e, "포트폴리오 수정에 실패했습니다"), "error"),
  });

  const deleteMut = useMutation({
    mutationFn: deletePortfolio,
    onSuccess: () => {
      void invalidatePortfolioData(qc, { deleted: true });
    },
    onError: (e) => toast(extractErrorMessage(e, "포트폴리오 삭제에 실패했습니다"), "error"),
  });

  const batchTargetMut = useMutation({
    mutationFn: ({
      portfolioId,
      accountIds,
    }: {
      portfolioId: string | null;
      accountIds: string[];
    }) => batchSetTargetPortfolio(portfolioId, accountIds),
    onSuccess: (_, { portfolioId: pid, accountIds }) => {
      void invalidateAccountData(qc);
      if (pid === null) {
        toast("기준 포트폴리오 지정이 해제되었습니다", "success");
      } else {
        const pName = sortedPortfolios.find((p) => p.id === pid)?.name ?? "";
        toast(`${pName}가 ${accountIds.length}개 계좌의 기준으로 지정되었습니다`, "success");
      }
    },
    onError: (e) => toast(extractErrorMessage(e, "기준 포트폴리오 설정에 실패했습니다"), "error"),
  });

  function handleSave(
    name: string,
    items: PortfolioItem[],
    baseType: string,
    accountIds: string[] | null,
    investmentHorizon: InvestmentHorizon | null,
    taxType: AccountTaxType | null,
  ) {
    if (editingTarget) {
      updateMut.mutate({
        id: editingTarget.id,
        name,
        items,
        base_type: baseType,
        account_ids: accountIds,
        investment_horizon: investmentHorizon,
        tax_type: taxType,
      });
    } else {
      createMut.mutate({
        name,
        items,
        base_type: baseType,
        account_ids: accountIds,
        investment_horizon: investmentHorizon,
        tax_type: taxType,
        // 추천 카드의 "이 비중으로 새 포트폴리오 만들기"로 열렸으면(빈 prefill은 그냥 새로 만들기) 추천 출처
        target_source: prefillItems?.length ? "RECOMMENDATION" : "MANUAL",
      });
    }
  }

  return (
    <ErrorBoundary variant="section">
      <PortfolioListSection
        portfolios={sortedPortfolios}
        isLoading={isLoading}
        isError={portfoliosError}
        onRetry={() => void refetchPortfolios()}
        selectedIds={selectedIds}
        stockAccounts={stockAccounts}
        alertPortfolioIds={alertPortfolioIds}
        autoAlertCount={autoAlertCount}
        alertByPortfolioId={alertByPortfolioId}
        driftByPortfolioId={driftByPortfolioId}
        isTargetPending={batchTargetMut.isPending}
        onDragEnd={handleDragEnd}
        onToggleSelect={(id) => onAnalyze(id)}
        onOpenEditor={(p) => {
          setEditingPortfolio(p);
          setEditorOpen(true);
        }}
        onOpenAlertModal={setAlertModalPortfolioId}
        onConfirmDelete={setConfirmDeleteId}
        onBatchSetTarget={(pid, accountIds) =>
          batchTargetMut.mutate({ portfolioId: pid, accountIds })
        }
      />

      {isEditorOpen && (
        <Suspense fallback={null}>
          <UnifiedPortfolioEditor
            initial={editingTarget}
            initialItems={prefillItems ?? undefined}
            initialName={prefillName}
            initialAccountIds={prefillAccountIds ?? undefined}
            accounts={stockAccounts}
            onSave={handleSave}
            onClose={closeEditor}
            saving={createMut.isPending || updateMut.isPending}
          />
        </Suspense>
      )}
      {confirmDeleteId && (
        <ConfirmModal
          message="포트폴리오를 삭제하시겠습니까?"
          confirmLabel="삭제"
          onConfirm={() => {
            deleteMut.mutate(confirmDeleteId);
            setConfirmDeleteId(null);
          }}
          onCancel={() => setConfirmDeleteId(null)}
        />
      )}
      {alertModalPortfolioId &&
        (() => {
          const alertPortfolio = sortedPortfolios.find((p) => p.id === alertModalPortfolioId);
          // 목록이 와야 계좌별 설정 여부를 안다 — 모르는 채 열면 전체 알림 화면이 잘못 뜬다
          if (!alertPortfolio) return null;
          return (
            <Suspense fallback={null}>
              <RebalancingAlertModalRouter
                key={alertModalPortfolioId}
                portfolioId={alertModalPortfolioId}
                portfolioName={alertPortfolio.name}
                alertScope={alertPortfolio.alert_scope}
                accountIds={alertPortfolio.account_ids ?? null}
                accounts={accounts}
                initialPreset={alertInitialPreset}
                onClose={() => {
                  setAlertModalPortfolioId(null);
                  setAlertInitialPreset(undefined);
                }}
              />
            </Suspense>
          );
        })()}
    </ErrorBoundary>
  );
}
