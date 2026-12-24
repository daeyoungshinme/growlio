import type { DipBuySettings } from "@/api/dipBuy";
import { fmtKrw, fmtUsd, relativeTime } from "@/utils/format";

/** 계좌 여윳돈 구성 — 계좌별 현금·기준 시각, 남겨둘 금액, 잔액 반영 전 추매 */
export default function ReserveBreakdown({ settings }: { settings: DipBuySettings }) {
  const accounts = settings.reserve_accounts ?? [];
  return (
    <span className="block space-y-0.5">
      {accounts.map((a) => (
        <span key={a.account_id} className="block">
          {a.name} {fmtKrw(a.cash_krw)}
          {a.deposit_usd > 0 && ` (달러 ${fmtUsd(a.deposit_usd)} 포함)`} ·{" "}
          {a.as_of ? `${relativeTime(a.as_of)} 기준` : "잔액 확인 전"}
        </span>
      ))}
      {(settings.reserve_keep_krw ?? 0) > 0 && (
        <span className="block">남겨둘 금액 −{fmtKrw(settings.reserve_keep_krw ?? 0)}</span>
      )}
      {(settings.pending_spent_krw ?? 0) > 0 && (
        <span className="block">
          잔액에 아직 반영 안 된 추매 −{fmtKrw(settings.pending_spent_krw ?? 0)}
        </span>
      )}
      {settings.usd_rate_is_live === false && (
        <span className="block">환율을 받지 못해 기본 환율로 환산했어요.</span>
      )}
    </span>
  );
}
