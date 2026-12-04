import { ChartLine, Loader2 } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Button from "@/components/common/Button";
import ConfirmModal from "@/components/common/ConfirmModal";
import {
  cancelBuyPlanByToken,
  decideSellPlanByToken,
  fetchPlanPreview,
  type RebalancingPlanItemOut,
} from "@/api/rebalancingPlan";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { PLAN_LEG_STATUS_LABEL } from "@/constants/rebalancingConfig";
import { fmtDateTime, fmtKrwPrice } from "@/utils/format";
import { invalidateRebalancingPlanData } from "@/utils/queryInvalidation";
import { extractErrorMessage, getHttpStatus } from "@/utils/error";
import { STALE_TIME } from "@/constants/queryConfig";

import AuthLayout from "@/components/layout/AuthLayout";
import EmptyState from "@/components/common/EmptyState";
const REASON_LABEL: Record<string, string> = {
  NOT_FOUND: "존재하지 않는 링크입니다.",
  ALREADY_DECIDED: "이미 처리된 계획입니다.",
  EXPIRED: "만료된 계획입니다.",
  IN_PROGRESS: "이미 실행 중입니다. 결과는 알림으로 알려드립니다.",
  APPROVED: "승인했어요. 키움 주문은 로컬 PC 서버가 장중에 실행해요. 결과는 알림으로 알려드립니다.",
};

function ItemsTable({ items }: { items: RebalancingPlanItemOut[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-700">
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-gray-50 dark:bg-gray-800 text-gray-500 dark:text-gray-400">
            <th className="px-3 py-2 text-left font-medium">종목</th>
            <th className="px-3 py-2 text-right font-medium">수량</th>
            <th className="hidden sm:table-cell px-3 py-2 text-center font-medium">주문유형</th>
            <th className="px-3 py-2 text-right font-medium">참고가</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, idx) => (
            <tr
              key={`${item.ticker}-${idx}`}
              className="border-t border-gray-100 dark:border-gray-800"
            >
              <td className="px-3 py-2">
                <div className="font-medium text-gray-800 dark:text-gray-200">
                  {item.name ?? item.ticker}
                </div>
                <div className="text-xs text-gray-400">{item.ticker}</div>
              </td>
              <td className="px-3 py-2 text-right">{item.quantity.toLocaleString("ko-KR")}주</td>
              <td className="hidden sm:table-cell px-3 py-2 text-center text-xs text-gray-500">
                {item.order_type === "LIMIT" ? "지정가" : "시장가"}
              </td>
              <td className="px-3 py-2 text-right">
                {(item.limit_price ?? item.reference_price)
                  ? fmtKrwPrice(item.limit_price ?? item.reference_price ?? 0)
                  : "—"}
                {/* 좁은 화면에선 주문유형 열 대신 가격 아래 보조줄 */}
                <div className="sm:hidden text-xs text-gray-500 dark:text-gray-400">
                  {item.order_type === "LIMIT" ? "지정가" : "시장가"}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function RebalancingPlanConfirmPage() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") ?? "";
  const [resultMessage, setResultMessage] = useState<string | null>(null);
  // 매도 승인은 즉시 실주문 — 한 번 탭으로 체결되지 않게 확인 단계를 둔다
  const [confirmingApprove, setConfirmingApprove] = useState(false);
  // 실패를 결과 문구로 쓰면 그 자리에 있던 승인·취소 버튼이 사라져 기한 안에 다시 시도할 수 없다
  const [actionError, setActionError] = useState<string | null>(null);
  const qc = useQueryClient();

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: QUERY_KEYS.rebalancingPlanPreview(token),
    queryFn: () => fetchPlanPreview(token),
    enabled: !!token,
    staleTime: STALE_TIME.NONE,
    retry: false,
  });

  const cancelMut = useMutation({
    mutationFn: () => cancelBuyPlanByToken(token),
    onSuccess: (res) => {
      setResultMessage(res.message);
      void refetch();
      // 같은 앱 세션에서 열린 경우 대기 플랜 목록/실행 이력도 갱신
      void invalidateRebalancingPlanData(qc);
    },
    onError: (e) => {
      setActionError(extractErrorMessage(e, "처리 중 오류가 발생했습니다"));
      void refetch();
    },
  });

  const decideMut = useMutation({
    mutationFn: (decision: "APPROVE" | "REJECT") => decideSellPlanByToken(token, decision),
    onSuccess: (res) => {
      setResultMessage(res.message);
      void refetch();
      void invalidateRebalancingPlanData(qc, { executed: res.status === "EXECUTED" });
    },
    onError: (e) => {
      setActionError(extractErrorMessage(e, "처리 중 오류가 발생했습니다"));
      void refetch();
    },
  });

  const leg = data?.leg;
  const isPending = cancelMut.isPending || decideMut.isPending;

  return (
    <AuthLayout className="py-6 sm:py-8">
      <div className="w-full max-w-lg bg-white dark:bg-gray-900 rounded-2xl shadow-xs border border-gray-200 dark:border-gray-700 p-5 sm:p-8">
        <div className="flex items-center gap-2 mb-6 justify-center">
          <ChartLine className="text-blue-600 dark:text-blue-400" size={28} />
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-50">Growlio</h1>
        </div>

        {!token ? (
          <p className="text-sm text-center text-gray-500">유효하지 않은 링크입니다.</p>
        ) : isLoading ? (
          <div className="flex justify-center py-8">
            <Loader2 size={24} className="animate-spin text-gray-400" />
          </div>
        ) : isError && getHttpStatus(error) !== 404 ? (
          <EmptyState
            title="계획을 불러오지 못했습니다."
            description="네트워크 상태를 확인한 뒤 다시 시도해주세요. 링크가 잘못된 것은 아닙니다."
            action={{ label: "다시 시도", onClick: () => void refetch() }}
            compact
          />
        ) : !data?.valid || !leg ? (
          <p className="text-sm text-center text-gray-500">
            {REASON_LABEL[data?.reason ?? "NOT_FOUND"]}
          </p>
        ) : (
          <div className="space-y-4">
            <h2 className="text-base font-semibold text-gray-800 dark:text-gray-100">
              {leg.side === "BUY" ? "매수 계획" : "매도 계획 승인"}
              {leg.portfolio_name && ` — ${leg.portfolio_name}`}
            </h2>
            {leg.account_name && (
              <p className="text-xs text-gray-500 dark:text-gray-400">
                실행 계좌: {leg.account_name}
              </p>
            )}

            <ItemsTable items={leg.items} />

            {actionError && !resultMessage && (
              <p role="alert" className="text-sm text-center text-red-600 dark:text-red-400">
                {actionError}
              </p>
            )}

            {resultMessage ? (
              <div className="p-4 rounded-lg bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-700">
                <p className="text-sm text-blue-700 dark:text-blue-300 text-center">
                  {resultMessage}
                </p>
              </div>
            ) : data.reason === "WAITING_FX" ? (
              // 환전 대기 매수는 끝난 계획이 아니다 — 이번 회차를 건너뛰려면 여기서 취소할 수 있다(plans/126 A5)
              <div className="space-y-2">
                <p className="text-sm font-medium text-amber-700 dark:text-amber-400">
                  달러가 부족해 환전을 기다리고 있어요.
                </p>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {leg.fx_retry_until
                    ? `${fmtDateTime(leg.fx_retry_until)}까지 달러가 채워지면 자동으로 매수합니다. `
                    : ""}
                  이번 매수를 건너뛰려면 취소하세요.
                </p>
                <Button
                  variant="outline"
                  className="w-full justify-center"
                  loading={isPending}
                  onClick={() => cancelMut.mutate()}
                >
                  매수 취소하기
                </Button>
              </div>
            ) : leg.actionable ? (
              leg.side === "BUY" ? (
                <div className="space-y-2">
                  <p className="text-sm font-medium text-amber-700 dark:text-amber-400">
                    {fmtDateTime(leg.deadline_at)}에 자동 실행됩니다.
                  </p>
                  {/* 앱 이력 탭은 같은 매수 계획을 바로 실행할 수 있지만 이 페이지는 취소만 된다 — 차이를
                      알려 "기다리는 수밖에 없다"고 오해하지 않게 한다(plans/63 P4-5) */}
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    기다리지 않고 바로 실행하려면 앱의 리밸런싱 › 이력 탭에서 승인하세요.
                  </p>
                  <Button
                    variant="outline"
                    className="w-full justify-center"
                    loading={isPending}
                    onClick={() => cancelMut.mutate()}
                  >
                    매수 취소하기
                  </Button>
                </div>
              ) : (
                <div className="space-y-2">
                  <p className="text-sm font-medium text-amber-700 dark:text-amber-400">
                    {fmtDateTime(leg.deadline_at)}까지 응답이 없으면 자동 취소됩니다.
                  </p>
                  <div className="flex gap-2">
                    <Button
                      variant="danger"
                      className="flex-1 justify-center"
                      loading={isPending}
                      onClick={() => setConfirmingApprove(true)}
                    >
                      승인 (매도 실행)
                    </Button>
                    <Button
                      variant="secondary"
                      className="flex-1 justify-center"
                      loading={isPending}
                      onClick={() => decideMut.mutate("REJECT")}
                    >
                      거부
                    </Button>
                  </div>
                </div>
              )
            ) : (
              <p className="text-sm text-center text-gray-500">
                {REASON_LABEL[data.reason ?? ""] ??
                  `현재 상태: ${PLAN_LEG_STATUS_LABEL[leg.status] ?? leg.status}`}
              </p>
            )}
          </div>
        )}
      </div>
      {confirmingApprove && leg && (
        <ConfirmModal
          message={`${leg.items.length}개 종목 매도 주문을 지금 실행할까요? 승인하면 바로 주문이 나가고 되돌릴 수 없어요.`}
          confirmLabel="매도 실행"
          onConfirm={() => {
            setConfirmingApprove(false);
            decideMut.mutate("APPROVE");
          }}
          onCancel={() => setConfirmingApprove(false)}
        />
      )}
    </AuthLayout>
  );
}
