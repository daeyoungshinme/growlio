import type { BacktestResult } from "@/api/backtest";

interface Props {
  result: BacktestResult;
}

/** 백테스트 계산 품질 안내 — 중간 상장·가격 없음·근사 종목·제외 항목·환율 시작일. 없으면 아무것도 그리지 않는다. */
export default function BacktestDataNotes({ result }: Props) {
  const late = result.late_listed ?? [];
  const missing = result.missing_symbols ?? [];
  const approximated = result.approximated_symbols ?? [];
  const excluded = result.excluded_items ?? [];
  const fxStart = result.fx_start_date;
  if (
    late.length === 0 &&
    missing.length === 0 &&
    approximated.length === 0 &&
    excluded.length === 0 &&
    !fxStart
  )
    return null;

  return (
    <ul
      aria-label="계산 참고 사항"
      className="space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-900/20 dark:text-amber-300"
    >
      {fxStart && <li>환율 기록이 {fxStart}부터 있어 그날부터 원화로 계산했어요.</li>}
      {excluded.length > 0 && (
        <li>{excluded.join(", ")}은(는) 시세가 없어 빼고 나머지 비중으로 나눴어요.</li>
      )}
      {late.length > 0 && (
        <li>
          기간 중간에 상장된 종목: {late.map((l) => `${l.symbol}(${l.first_date})`).join(", ")} —
          상장 전에는 그 비중을 현금(수익 0)으로 계산했어요.
        </li>
      )}
      {missing.length > 0 && (
        <li>
          가격을 받지 못한 종목: {missing.join(", ")} — 계산에서 빼고 나머지 종목 비중으로 나눴어요.
        </li>
      )}
      {approximated.length > 0 && (
        <li>
          {approximated.join(", ")}은(는) 배당 재투자를 반영하지 못한 종가로 계산해 수익률이
          실제보다 낮게 보일 수 있어요.
        </li>
      )}
    </ul>
  );
}
