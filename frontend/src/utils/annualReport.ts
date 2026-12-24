import { fmtKrw } from "@/utils/format";

/** 연간 결산(plans/261 E) 연도 목록 — 올해부터 과거 5년 */
export function annualReportYears(today: Date, count = 5): number[] {
  const y = today.getFullYear();
  return Array.from({ length: count }, (_, i) => y - i);
}

/** 결산 시즌(1~2월)엔 지난해, 그 외엔 올해 */
export function defaultAnnualReportYear(today: Date): number {
  return today.getMonth() < 2 ? today.getFullYear() - 1 : today.getFullYear();
}

/** "2026-03" → "2026년 3월" */
export function monthLabel(key: string): string {
  return `${key.slice(0, 4)}년 ${Number(key.slice(5, 7))}월`;
}

/** 부호를 붙인 금액 — 0은 부호 없이 */
export function signedKrw(n: number): string {
  if (n > 0) return `+${fmtKrw(n)}`;
  return fmtKrw(n);
}
