import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  fetchExchangeRateAlerts,
  createExchangeRateAlert,
  reactivateExchangeRateAlert,
  deleteExchangeRateAlert,
  isFxPlanAlert,
  type ExchangeRateAlert,
} from "@/api/alerts";
import { fmtFxRate, fmtUsd } from "@/utils/format";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { useAlertCrud } from "@/hooks/useAlertCrud";
import {
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
  TOUCH_TARGET_MIN,
  TOUCH_TARGET_MIN_MOBILE_ONLY,
} from "@/constants/uiSizes";
import ConfirmModal from "@/components/common/ConfirmModal";
import EmptyState from "@/components/common/EmptyState";
import { invalidateAlertData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { SectionCard, DeleteIcon } from "./shared";
import { FORM_INPUT_SM, LABEL_MD } from "@/constants/inputStyles";

export function ExchangeRateAlertSection() {
  const queryClient = useQueryClient();
  const usdKrw = useExchangeRate();

  const [alertForm, setAlertForm] = useState({
    target_rate: "",
    direction: "BELOW" as "BELOW" | "ABOVE",
    max_trigger_count: "1",
  });

  const targetRate = Number(alertForm.target_rate);

  const [pendingDelete, setPendingDelete] = useState<ExchangeRateAlert | null>(null);
  const {
    items: alerts,
    isError: alertsLoadFailed,
    refetch: refetchAlerts,
    reactivateMutation: reactivateAlertMutation,
    deleteMutation: deleteAlertMutation,
  } = useAlertCrud<ExchangeRateAlert>({
    queryKey: QUERY_KEYS.exchangeRateAlerts,
    queryFn: fetchExchangeRateAlerts,
    reactivateFn: reactivateExchangeRateAlert,
    deleteFn: deleteExchangeRateAlert,
    invalidateFn: invalidateAlertData,
  });

  const createAlertMutation = useMutation({
    mutationFn: () =>
      createExchangeRateAlert(
        Number(alertForm.target_rate),
        alertForm.direction,
        Math.max(1, Number(alertForm.max_trigger_count) || 1),
      ),
    onSuccess: () => {
      void invalidateAlertData(queryClient);
      setAlertForm({ target_rate: "", direction: "BELOW", max_trigger_count: "1" });
      toast("알림이 등록되었습니다", "success");
    },
    onError: (e) => toast(extractErrorMessage(e, "알림 등록에 실패했습니다"), "error"),
  });

  return (
    <SectionCard title="목표환율 알림 (USD/KRW)">
      {usdKrw !== null && (
        <p className="text-sm text-gray-500 dark:text-gray-400">
          현재 환율:{" "}
          <span className="font-semibold text-gray-800 dark:text-gray-100">
            {fmtFxRate(usdKrw)}
          </span>
        </p>
      )}
      <p className="text-xs text-gray-400 dark:text-gray-500">
        목표환율 도달 시 이메일로 알림을 보내드립니다. 다회 발동 알림은 발동 간 최소 1시간 간격이
        적용됩니다.
      </p>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
        <div className="col-span-2 sm:col-span-1">
          <label htmlFor="fx-alert-target" className={LABEL_MD}>
            목표환율 (원)
          </label>
          <input
            id="fx-alert-target"
            type="number"
            inputMode="decimal"
            className={FORM_INPUT_SM}
            value={alertForm.target_rate}
            onChange={(e) => setAlertForm((f) => ({ ...f, target_rate: e.target.value }))}
            placeholder="예: 1300"
            min="0"
          />
          {targetRate > 0 && (
            <p className="mt-1 text-xs font-medium text-blue-600 dark:text-blue-400">
              {fmtFxRate(targetRate)}
              {usdKrw != null &&
                usdKrw > 0 &&
                targetRate !== usdKrw &&
                ` · 현재보다 ${fmtFxRate(Math.abs(targetRate - usdKrw))} ${targetRate < usdKrw ? "낮음" : "높음"}`}
            </p>
          )}
        </div>
        <div>
          <label htmlFor="fx-alert-direction" className={LABEL_MD}>
            조건
          </label>
          <select
            id="fx-alert-direction"
            className={FORM_INPUT_SM}
            value={alertForm.direction}
            onChange={(e) =>
              setAlertForm((f) => ({ ...f, direction: e.target.value as "BELOW" | "ABOVE" }))
            }
          >
            <option value="BELOW">이하 (↓)</option>
            <option value="ABOVE">이상 (↑)</option>
          </select>
        </div>
        <div>
          <label htmlFor="fx-alert-count" className={LABEL_MD}>
            알림 횟수
          </label>
          <input
            id="fx-alert-count"
            type="number"
            inputMode="numeric"
            className={FORM_INPUT_SM}
            value={alertForm.max_trigger_count}
            onChange={(e) => setAlertForm((f) => ({ ...f, max_trigger_count: e.target.value }))}
            min="1"
            placeholder="1"
          />
        </div>
      </div>
      <div className="flex items-center gap-3">
        <button
          onClick={() => createAlertMutation.mutate()}
          // 0·음수·NaN은 백엔드가 거부한다 — 누르기 전에 막는다(plans/156 B7)
          disabled={!(targetRate > 0) || createAlertMutation.isPending}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} bg-blue-600 text-white px-5 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
        >
          {createAlertMutation.isPending ? "등록 중..." : "알림 추가"}
        </button>
      </div>
      {alertsLoadFailed && alerts.length === 0 && (
        <EmptyState
          title="등록한 환율 알림을 불러오지 못했습니다."
          action={{ label: "다시 시도", onClick: () => void refetchAlerts() }}
          compact
        />
      )}
      {alerts.length > 0 && (
        <div className="mt-2 space-y-2">
          {alerts.map((alert) => (
            <div
              key={alert.id}
              className="flex items-center justify-between px-3 py-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800"
            >
              <div className="flex flex-wrap items-baseline gap-x-2 text-sm min-w-0">
                <span className="font-medium text-gray-800 dark:text-gray-100">
                  {fmtFxRate(Number(alert.target_rate))}{" "}
                  {alert.direction === "BELOW" ? "이하" : "이상"}
                </span>
                <span className="text-xs text-gray-400 dark:text-gray-500">
                  {alert.trigger_count}/{alert.max_trigger_count}회
                </span>
                {isFxPlanAlert(alert) && (
                  <span className="text-xs text-blue-600 dark:text-blue-400">
                    {alert.fx_need_id ? `추가 환전 · ${alert.fx_need_name ?? "항목"}` : "환전 계획"}
                    {alert.planned_usd != null && ` · ${fmtUsd(Number(alert.planned_usd), 0)}`}
                  </span>
                )}
                {alert.is_active ? (
                  <span className="text-xs text-green-600 dark:text-green-400">활성</span>
                ) : (
                  <span className="text-xs text-gray-400">
                    비활성{" "}
                    {alert.triggered_at
                      ? `(${new Date(alert.triggered_at).toLocaleDateString("ko-KR")})`
                      : ""}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1 ml-2 shrink-0">
                {!alert.is_active && (
                  <button
                    onClick={() => reactivateAlertMutation.mutate(alert.id)}
                    disabled={reactivateAlertMutation.isPending}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-2 text-xs text-blue-600 dark:text-blue-400 border border-blue-300 dark:border-blue-600 rounded-md hover:bg-blue-50 dark:hover:bg-blue-950 disabled:opacity-50 transition-colors`}
                  >
                    재활성화
                  </button>
                )}
                <button
                  onClick={() => setPendingDelete(alert)}
                  disabled={deleteAlertMutation.isPending}
                  className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950 rounded-lg transition-colors`}
                  aria-label="환율 알림 삭제"
                >
                  <DeleteIcon />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
      {pendingDelete && (
        <ConfirmModal
          message={`환율 ${fmtFxRate(Number(pendingDelete.target_rate))} ${pendingDelete.direction === "BELOW" ? "이하" : "이상"} 알림을 삭제할까요?`}
          confirmLabel="삭제"
          onConfirm={() => {
            deleteAlertMutation.mutate(pendingDelete.id);
            setPendingDelete(null);
          }}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </SectionCard>
  );
}
