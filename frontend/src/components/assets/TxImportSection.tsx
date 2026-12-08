import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { updateTxImport, type AssetAccount } from "@/api/assets";
import { INPUT_SM } from "@/constants/inputStyles";
import { extractErrorMessage } from "@/utils/error";
import { fmtDateTime, localToday } from "@/utils/format";
import { invalidateAccountListData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";

/** 연동 시작일은 1년 전까지(서버 MAX_BACKFILL_DAYS와 같은 값) */
function oneYearAgo(): string {
  const d = new Date();
  d.setDate(d.getDate() - 366);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

/**
 * 증권사 입출금·배당 자동 가져오기 설정(plans/203). 계좌 수정 저장과 따로 바로 반영한다 —
 * 가져오기 자체는 다음 동기화부터 한다. 시작일 전 기록은 직접 입력한 값을 그대로 둔다.
 */
export default function TxImportSection({ account }: { account: AssetAccount }) {
  const queryClient = useQueryClient();
  const [enabled, setEnabled] = useState(account.tx_import_enabled ?? false);
  const [since, setSince] = useState(account.tx_import_since ?? localToday());

  const mutation = useMutation({
    mutationFn: (next: { enabled: boolean; since: string }) =>
      updateTxImport(account.id, next.enabled, next.since),
    onSuccess: (data) => {
      setEnabled(data.tx_import_enabled ?? false);
      void invalidateAccountListData(queryClient);
      toast(
        data.tx_import_enabled
          ? "다음 동기화부터 입출금·배당을 가져옵니다"
          : "자동 가져오기를 껐습니다",
        "success",
      );
    },
    onError: (e) => {
      setEnabled(account.tx_import_enabled ?? false);
      toast(extractErrorMessage(e, "설정을 저장하지 못했습니다"));
    },
  });

  const isKiwoom = account.data_source === "KIWOOM_API";
  const isKis = account.data_source === "KIS_API";

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-3">
      <div className="flex items-center gap-2">
        <input
          type="checkbox"
          id="stock-tx-import"
          checked={enabled}
          disabled={mutation.isPending}
          onChange={(e) => {
            setEnabled(e.target.checked);
            mutation.mutate({ enabled: e.target.checked, since });
          }}
          className="w-4 h-4 text-blue-600"
        />
        <label htmlFor="stock-tx-import" className="text-sm text-gray-700 dark:text-gray-300">
          입출금·배당 자동 가져오기
        </label>
      </div>
      <p className="mt-1 ml-6 text-xs text-gray-500 dark:text-gray-400">
        시작일 이후 증권사 거래내역의 입금·출금·배당·이자를 &quot;자동&quot; 기록으로 남깁니다. 이미
        직접 입력한 같은 기록(금액이 같고 날짜가 3일 안)은 새로 만들지 않아요. 이자는 달마다 한
        건으로 합쳐요. 시작일이 오래전이면 동기화할 때마다 두 달씩 채워 갑니다.
        {isKiwoom && " 키움은 PC 서버가 켜져 있을 때 동기화하면서 가져옵니다."}
        {isKis &&
          " 한국투자는 국내 배당·분배금만 가져와요. 입출금과 해외 배당은 직접 입력해 주세요."}
      </p>
      <div className="mt-2 ml-6 flex flex-wrap items-center gap-2">
        <label htmlFor="stock-tx-import-since" className="text-xs text-gray-600 dark:text-gray-400">
          연동 시작일
        </label>
        <input
          type="date"
          id="stock-tx-import-since"
          value={since}
          min={oneYearAgo()}
          max={localToday()}
          disabled={mutation.isPending}
          onChange={(e) => setSince(e.target.value)}
          onBlur={() => {
            if (enabled && since && since !== account.tx_import_since) {
              mutation.mutate({ enabled: true, since });
            }
          }}
          className={`${INPUT_SM} w-auto`}
        />
      </div>
      {account.tx_imported_at && (
        <p className="mt-1 ml-6 text-xs text-gray-400 dark:text-gray-500">
          마지막으로 가져온 시각 {fmtDateTime(account.tx_imported_at)}
        </p>
      )}
    </div>
  );
}
