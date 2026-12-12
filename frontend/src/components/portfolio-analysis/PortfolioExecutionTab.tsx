import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AnalysisPanel } from "./AnalysisPanel";
import ErrorBoundary from "@/components/ErrorBoundary";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import { mergeAlertsByPortfolio } from "@/utils/portfolio";
import { accountsQuery, portfoliosQuery, rebalancingAlertsQuery } from "@/api/queryOptions";

interface Props {
  /** 분석 대상 — 페이지가 URL 선택값 또는 기본 포트폴리오(useSelectedPortfolio)로 정해 넘긴다 */
  portfolioId: string;
  /** false면 분석 결과로 자동 스크롤하지 않는다 — 기본 선택(URL 미지정)으로 열린 경우 */
  scrollToResult?: boolean;
}

export default function PortfolioExecutionTab({ portfolioId, scrollToResult }: Props) {
  // 푸시 알림 딥링크(openExecution=1) — 요청한 포트폴리오의 실행 모달을 한 번만 자동으로 연다. 참/거짓만 들고 있으면
  // 이 탭을 보는 중에 온 푸시를 놓치고, 나중에 다른 포트폴리오를 골라도 주문 창이 저절로 다시 떴다(plans/223).
  const [searchParams, setSearchParams] = useSearchParams();
  const executionRequested = searchParams.get("openExecution") === "1";
  const requestedId = executionRequested ? (searchParams.get("portfolioId") ?? portfolioId) : null;
  const [autoOpenFor, setAutoOpenFor] = useState<string | null>(requestedId);
  const [prevRequested, setPrevRequested] = useState(executionRequested);
  if (executionRequested !== prevRequested) {
    setPrevRequested(executionRequested);
    if (requestedId) setAutoOpenFor(requestedId);
  }

  useEffect(() => {
    if (searchParams.get("openExecution") !== "1") return;
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete("openExecution");
        return next;
      },
      { replace: true },
    );
  }, [searchParams, setSearchParams]);

  const {
    data: portfoliosRaw,
    isLoading: portfoliosLoading,
    isError: portfoliosError,
    refetch: refetchPortfolios,
  } = useQuery(portfoliosQuery);
  const portfolios = useMemo(
    () => (Array.isArray(portfoliosRaw) ? portfoliosRaw : []),
    [portfoliosRaw],
  );

  const { data: accountsRaw, isLoading: accountsLoading } = useQuery(accountsQuery);
  const accounts = Array.isArray(accountsRaw) ? accountsRaw : [];
  const activeAccounts = accounts.filter((a) => a.is_active);

  const { data: rebalancingAlertsRaw } = useQuery(rebalancingAlertsQuery);
  const alertByPortfolioId = useMemo(() => {
    const alerts = Array.isArray(rebalancingAlertsRaw) ? rebalancingAlertsRaw : [];
    return mergeAlertsByPortfolio(alerts);
  }, [rebalancingAlertsRaw]);

  // 모달은 PortfolioManageTab이 단일 호스트로 띄운다 — 여기선 URL 파라미터로 요청만 보낸다(U8).
  const openAlertModal = (id: string) =>
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("portfolioId", id);
        next.set("openAlert", "1");
        return next;
      },
      { replace: true },
    );

  if (portfoliosLoading) {
    return <SkeletonCard rows={3} />;
  }

  if (portfoliosError) {
    return (
      <EmptyState
        title="포트폴리오를 불러오지 못했습니다."
        action={{ label: "다시 시도", onClick: () => void refetchPortfolios() }}
      />
    );
  }

  // 방금 삭제된 포트폴리오 등 — 목록에 없으면 그리지 않는다(빈 상태는 위 목록이 담당)
  if (!portfolios.some((p) => p.id === portfolioId)) return null;

  return (
    <div className="space-y-4">
      <ErrorBoundary variant="section">
        <AnalysisPanel
          portfolioId={portfolioId}
          portfolios={portfolios}
          activeAccounts={activeAccounts}
          onOpenAlertModal={openAlertModal}
          alertByPortfolioId={alertByPortfolioId}
          autoOpenExecution={autoOpenFor === portfolioId}
          onAutoOpened={() => setAutoOpenFor(null)}
          accountsReady={!accountsLoading}
          scrollToResult={scrollToResult}
        />
      </ErrorBoundary>
    </div>
  );
}
