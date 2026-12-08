/**
 * 자동 가져오기를 켠 계좌에 연동 시작일 이후 날짜로 직접 입력할 때 안내(plans/203).
 * 막지는 않는다 — 먼저 넣은 기록은 가져올 때 같은 거래로 연결되지만, 나중에 넣으면 두 번 잡힌다.
 */
export default function TxImportDuplicateNotice({
  since,
  date,
}: {
  since: string | null | undefined;
  date: string;
}) {
  if (!since || !date || date < since) return null;
  return (
    <p className="text-xs text-amber-600 dark:text-amber-400" role="note">
      이 계좌는 증권사 입출금·배당을 자동으로 가져옵니다({since}부터). 같은 기록이 이미
      &quot;자동&quot;으로 들어와 있으면 중복이 되니 확인해 주세요.
    </p>
  );
}
