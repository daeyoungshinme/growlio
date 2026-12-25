import type { Transaction } from "@/api/transactions";
import { fmtTxAmount } from "@/constants/transaction";
import { fmtKrw } from "@/utils/format";

/**
 * 내역 목록의 금액 — 달러로 들어온 거래는 달러로, 아래에 저장된 원화 환산을 작게 붙인다(plans/265).
 * 합계·수익률은 원화라 목록에서도 원화 값을 볼 수 있어야 한다.
 */
export default function TxAmountText({ tx }: { tx: Pick<Transaction, "amount" | "amount_usd"> }) {
  if (tx.amount_usd == null) return <>{fmtTxAmount(tx)}</>;
  return (
    <span className="inline-flex flex-col items-end">
      <span>{fmtTxAmount(tx)}</span>
      <span className="text-xs font-normal text-gray-400 dark:text-gray-500">
        {fmtKrw(tx.amount)}
      </span>
    </span>
  );
}
