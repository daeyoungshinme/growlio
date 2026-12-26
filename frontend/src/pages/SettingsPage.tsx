import { useState } from "react";
import {
  Sun,
  Moon,
  LogOut,
  Bell,
  Fingerprint,
  LayoutGrid,
  UserX,
  Landmark,
  Target,
  Sparkles,
  ChevronRight,
  KeyRound,
  Coins,
  Inbox,
} from "lucide-react";
import { Link } from "react-router-dom";
import { isNativePlatform } from "@/utils/platform";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { deleteDartApiKey, saveDartApiKey } from "@/api/settings";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import {
  REPORT_ALERT_FIELDS,
  INSTANT_ALERT_FIELDS,
  MARKET_ALERT_COUNT,
  countEnabled,
} from "@/utils/notificationAlertGroups";
import { useThemeStore } from "@/stores/themeStore";
import { useAuthStore } from "@/stores/authStore";
import { useLogout } from "@/hooks/useLogout";
import { useBiometric } from "@/hooks/useBiometric";
import { retryPushRegistration, disablePushNotifications } from "@/hooks/usePushNotifications";
import { usePushNotificationStore } from "@/stores/pushNotificationStore";
import DeleteAccountModal from "@/components/settings/DeleteAccountModal";
import ConfirmModal from "@/components/common/ConfirmModal";
import ChangePasswordModal from "@/components/settings/ChangePasswordModal";
import { SectionCard, ConnectedBadge } from "@/components/settings/shared";
import { INPUT_MD, LABEL_MD } from "@/constants/inputStyles";
import { TOUCH_HEIGHT_MIN, TOUCH_TARGET_ROW } from "@/constants/uiSizes";
import { invalidateDartKeyData } from "@/utils/queryInvalidation";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { fmtKrwShort } from "@/utils/format";
import {
  accountsQuery,
  alertUnreadCountQuery,
  compositeSignalStatusQuery,
  settingsQuery,
} from "@/api/queryOptions";
import { alertUnreadLabel } from "@/hooks/useNavBadges";
import {
  alertInboxUrl,
  assetManagementUrl,
  investPlanUrl,
  notificationSettingsUrl,
} from "@/utils/tabUrl";

const RISK_TOLERANCE_LABELS: Record<string, string> = {
  CONSERVATIVE: "보수적",
  BALANCED: "중립",
  AGGRESSIVE: "공격적",
};

function SettingsLinkRow({
  to,
  icon,
  label,
  status,
  statusClassName,
}: {
  to: string;
  icon: React.ReactNode;
  label: string;
  status: string;
  statusClassName?: string;
}) {
  return (
    <Link
      to={to}
      className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors ${TOUCH_TARGET_ROW}`}
    >
      {icon}
      <span className="flex-1 min-w-0 leading-snug break-keep">{label}</span>
      <span
        className={`text-xs shrink-0 text-right ${statusClassName ?? "text-gray-500 dark:text-gray-400"}`}
      >
        {status}
      </span>
      <ChevronRight size={16} className="text-gray-300 dark:text-gray-600 shrink-0" />
    </Link>
  );
}

const inputClass = `mt-1 w-full ${INPUT_MD}`;
const labelClass = LABEL_MD;

export default function SettingsPage() {
  const isDark = useThemeStore((s) => s.isDark);
  const toggle = useThemeStore((s) => s.toggle);
  const logout = useLogout();
  const { isAvailable, isEnabled, setEnabled } = useBiometric();
  const pushStatus = usePushNotificationStore((s) => s.status);
  const qc = useQueryClient();
  const [dart, setDart] = useState({ api_key: "" });
  const [saving, setSaving] = useState<string | null>(null);
  const [showDeleteAccount, setShowDeleteAccount] = useState(false);
  const [showChangePassword, setShowChangePassword] = useState(false);
  const [confirmingDartDelete, setConfirmingDartDelete] = useState(false);
  const authEmail = useAuthStore((s) => s.email);

  const { data: current, isError: settingsFailed } = useQuery(settingsQuery);
  const pendingLabel = settingsFailed ? "불러오지 못함" : "불러오는 중...";

  const saveDart = async () => {
    setSaving("dart");
    try {
      // 붙여넣은 키의 앞뒤 공백·개행이 DART 호출을 실패시키지 않게(plans/118 C2 — 백엔드도 strip)
      await saveDartApiKey(dart.api_key.trim());
      // 저장한 키를 입력칸(DOM)에 남겨두지 않는다 — 저장 여부는 placeholder(••••)로 보인다
      setDart({ api_key: "" });
      toast("DART API 키가 저장되었습니다", "success");
      void invalidateDartKeyData(qc);
    } catch (e) {
      toast(extractErrorMessage(e, "저장에 실패했습니다"), "error");
    } finally {
      setSaving(null);
    }
  };

  const deleteDart = async () => {
    setSaving("dart-delete");
    try {
      await deleteDartApiKey();
      toast("DART API 키가 삭제되었습니다", "success");
      void invalidateDartKeyData(qc);
    } catch (e) {
      toast(extractErrorMessage(e, "삭제에 실패했습니다"), "error");
    } finally {
      setSaving(null);
    }
  };

  // 투자·입금 목표는 적립 계획, 배당 목표는 배당 계획에서 편집하므로 행을 나눈다
  const goalFieldsSetCount = current
    ? [
        current.goal_amount,
        current.annual_deposit_goal,
        current.monthly_deposit_amount,
        current.retirement_target_year,
      ].filter((v) => v !== null && v !== undefined).length
    : 0;
  const goalSummary = !current
    ? pendingLabel
    : goalFieldsSetCount > 0
      ? `목표 ${goalFieldsSetCount}개 설정됨`
      : "설정된 목표 없음";
  const dividendGoal = current?.annual_dividend_goal;
  const dividendGoalSummary = !current
    ? pendingLabel
    : dividendGoal != null && dividendGoal > 0
      ? `연 ${fmtKrwShort(dividendGoal)}원`
      : "설정된 목표 없음";

  // 키움·토스 API 키는 계좌 단위로 저장돼 has_kis(전역 KIS 키)만 보면 연결된 사용자도 "미연결"로 보였음
  const { data: accountsRaw } = useQuery(accountsQuery);
  const apiLinkedCount = Array.isArray(accountsRaw)
    ? accountsRaw.filter((a) => a.data_source !== "MANUAL").length
    : 0;
  const accountLinked = apiLinkedCount > 0 || Boolean(current?.has_kis);
  const accountLinkSummary = !current
    ? pendingLabel
    : apiLinkedCount > 0
      ? `${apiLinkedCount}개 계좌 연결됨`
      : current.has_kis
        ? "연결됨"
        : "미연결";

  const recommendationSummary = current
    ? `${RISK_TOLERANCE_LABELS[current.goal_risk_tolerance] ?? current.goal_risk_tolerance} · 후보 ${current.goal_candidate_tickers.length}개`
    : pendingLabel;

  const reportAlertsEnabledCount = current
    ? countEnabled(REPORT_ALERT_FIELDS.map((field) => Boolean(current[field])))
    : 0;
  const instantAlertsEnabledCount = current
    ? countEnabled(INSTANT_ALERT_FIELDS.map((field) => Boolean(current[field])))
    : 0;
  // 시장 모니터링 알림 2종도 요약에 포함 — 누락 시 켜둔 사용자에게도 "꺼짐"처럼 보였음
  const { data: compositeSignalStatus } = useQuery(compositeSignalStatusQuery);
  const marketAlertsEnabledCount = current
    ? countEnabled([
        Boolean(compositeSignalStatus?.enabled),
        Boolean(current.market_signal_daily_digest_enabled),
      ])
    : 0;
  const { data: unreadAlerts } = useQuery(alertUnreadCountQuery);
  const inboxSummary =
    unreadAlerts == null
      ? ""
      : unreadAlerts > 0
        ? `새 알림 ${alertUnreadLabel(unreadAlerts)}`
        : "새 알림 없음";
  const notificationSummary = !current
    ? pendingLabel
    : // 그룹별 3분할 요약은 390px에서 말줄임으로 잘렸다 — 합계 한 줄로 (docs/plans/67)
      `${reportAlertsEnabledCount + instantAlertsEnabledCount + marketAlertsEnabledCount}/${
        REPORT_ALERT_FIELDS.length + INSTANT_ALERT_FIELDS.length + MARKET_ALERT_COUNT
      }개 켜짐`;

  return (
    <div className="space-y-6 max-w-xl">
      <h1 className="sr-only">설정</h1>
      {/* 계정 정보 */}
      <SectionCard title="계정 정보">
        <div>
          <p className={labelClass}>로그인 이메일</p>
          <p className="mt-1 text-sm text-gray-700 dark:text-gray-300">{authEmail ?? "—"}</p>
        </div>
        <button
          onClick={() => setShowChangePassword(true)}
          className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors ${TOUCH_TARGET_ROW}`}
        >
          <KeyRound size={18} />
          비밀번호 변경
        </button>
      </SectionCard>

      {/* 다른 설정 — 계좌 연동/목표/추천 옵션은 각 기능 페이지에서 편집, 여기서는 상태 요약 + 딥링크만 제공 */}
      <SectionCard title="다른 설정">
        <SettingsLinkRow
          to={assetManagementUrl()}
          icon={<Landmark size={18} className="text-gray-400 dark:text-gray-500" />}
          label="계좌 연동 (KIS·키움·메리츠 / 토스 조회 전용)"
          status={accountLinkSummary}
          statusClassName={
            accountLinked
              ? "text-green-600 dark:text-green-400"
              : "text-gray-400 dark:text-gray-500"
          }
        />
        <SettingsLinkRow
          to={investPlanUrl("적립 계획")}
          icon={<Target size={18} className="text-gray-400 dark:text-gray-500" />}
          label="투자·입금 목표"
          status={goalSummary}
        />
        <SettingsLinkRow
          to={investPlanUrl("배당 계획")}
          icon={<Coins size={18} className="text-gray-400 dark:text-gray-500" />}
          label="배당 목표"
          status={dividendGoalSummary}
        />
        <SettingsLinkRow
          to={rebalancingUrl({ tab: "목표 조정", mode: "추천", openRecOptions: true })}
          icon={<Sparkles size={18} className="text-gray-400 dark:text-gray-500" />}
          label="목표 역산 추천 옵션"
          status={recommendationSummary}
        />
      </SectionCard>

      {/* 알림 설정 — 실제 토글/이력은 별도 라우트(밀도가 높아 분리) */}
      <SectionCard title="알림">
        {/* 수신함이 첫 행 — 내비 "설정"의 빨간 점에서 한 번에 닿게(plans/268 A) */}
        <SettingsLinkRow
          to={alertInboxUrl()}
          icon={<Inbox size={18} className="text-gray-400 dark:text-gray-500" />}
          label="알림 수신함"
          status={inboxSummary}
          statusClassName={unreadAlerts ? "text-red-600 dark:text-red-400 font-medium" : undefined}
        />
        <SettingsLinkRow
          to={notificationSettingsUrl()}
          icon={<Bell size={18} className="text-gray-400 dark:text-gray-500" />}
          label="알림 설정"
          status={notificationSummary}
        />
      </SectionCard>

      {/* DART OpenAPI — 공시 조회용 개발자성 설정이라 최상단에서 하단(앱 설정 위)으로 이동(U15) */}
      <SectionCard
        title="DART OpenAPI (금융감독원)"
        badge={current?.has_dart ? <ConnectedBadge /> : undefined}
      >
        <p className="text-xs text-gray-500 dark:text-gray-400">
          <a
            href="https://opendart.fss.or.kr"
            target="_blank"
            rel="noopener noreferrer"
            className="text-blue-600 dark:text-blue-400 underline"
          >
            opendart.fss.or.kr
          </a>
          에서 발급받은 API 키를 입력하세요. 국내 주식 배당 데이터 조회에 사용됩니다.
        </p>
        <div>
          <label htmlFor="dart-api-key" className={labelClass}>
            API Key
          </label>
          <input
            id="dart-api-key"
            type="password"
            className={inputClass}
            value={dart.api_key}
            onChange={(e) => setDart({ api_key: e.target.value })}
            placeholder={current?.has_dart ? "••••••••" : "DART OpenAPI 인증키"}
          />
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={saveDart}
            disabled={saving === "dart" || !dart.api_key.trim()}
            className={`${TOUCH_HEIGHT_MIN} bg-blue-600 text-white px-5 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
          >
            {saving === "dart" ? "저장 중..." : "저장"}
          </button>
          {current?.has_dart && (
            <button
              onClick={() => setConfirmingDartDelete(true)}
              disabled={saving === "dart-delete"}
              className={`${TOUCH_HEIGHT_MIN} px-5 py-2 text-sm border border-red-300 dark:border-red-700 text-red-600 dark:text-red-400 rounded-lg hover:bg-red-50 dark:hover:bg-red-950 disabled:opacity-50 transition-colors`}
            >
              {saving === "dart-delete" ? "삭제 중..." : "삭제"}
            </button>
          )}
        </div>
      </SectionCard>
      {confirmingDartDelete && (
        <ConfirmModal
          message="저장된 DART API 키를 삭제할까요? 삭제하면 공시 조회가 멈추고, 다시 쓰려면 키를 새로 입력해야 해요."
          confirmLabel="삭제"
          onConfirm={() => {
            setConfirmingDartDelete(false);
            void deleteDart();
          }}
          onCancel={() => setConfirmingDartDelete(false)}
        />
      )}

      {/* 앱 설정 */}
      <div>
        <SectionCard title="앱 설정">
          {isNativePlatform() && (
            <div className="flex items-start gap-3 p-3 rounded-lg bg-blue-50 dark:bg-blue-950/30 text-blue-700 dark:text-blue-400 mb-1">
              <LayoutGrid size={18} className="shrink-0 mt-0.5" />
              <p className="text-xs leading-relaxed">
                홈 화면을 길게 눌러 "위젯 추가"에서 Growlio를 선택하면 자산 현황을 홈 화면에서 바로
                확인할 수 있어요.
              </p>
            </div>
          )}
          <button
            onClick={toggle}
            className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors ${TOUCH_TARGET_ROW}`}
          >
            {isDark ? <Sun size={18} /> : <Moon size={18} />}
            {isDark ? "라이트 모드로 전환" : "다크 모드로 전환"}
          </button>
          {isNativePlatform() && isAvailable && (
            <button
              onClick={() => setEnabled(!isEnabled)}
              className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors ${TOUCH_TARGET_ROW}`}
              aria-pressed={isEnabled}
            >
              <Fingerprint size={18} className={isEnabled ? "text-blue-500" : undefined} />
              생체 인증
              <span
                className={`ml-auto text-xs font-medium ${isEnabled ? "text-blue-500" : "text-gray-400"}`}
              >
                {isEnabled ? "켜짐" : "꺼짐"}
              </span>
            </button>
          )}
          {isNativePlatform() && (
            <>
              <button
                onClick={() => {
                  if (pushStatus === "registered") {
                    void disablePushNotifications();
                  } else {
                    void retryPushRegistration();
                  }
                }}
                disabled={pushStatus === "requesting"}
                className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors disabled:opacity-50 ${TOUCH_TARGET_ROW}`}
                aria-pressed={pushStatus === "registered"}
              >
                <Bell
                  size={18}
                  className={pushStatus === "registered" ? "text-blue-500" : undefined}
                />
                푸시 알림
                <span
                  className={`ml-auto text-xs font-medium ${pushStatus === "registered" ? "text-blue-500" : "text-gray-400"}`}
                >
                  {pushStatus === "registered"
                    ? "켜짐"
                    : pushStatus === "requesting"
                      ? "확인 중..."
                      : "꺼짐"}
                </span>
              </button>
              {pushStatus === "denied" && (
                <p className="px-3 -mt-1 mb-1 text-xs text-amber-600 dark:text-amber-400">
                  알림 권한이 거부되어 있어요. 기기 설정 &gt; 앱 &gt; Growlio에서 알림을
                  허용해주세요.
                </p>
              )}
            </>
          )}
          <button
            onClick={logout}
            className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950 transition-colors ${TOUCH_TARGET_ROW}`}
          >
            <LogOut size={18} />
            로그아웃
          </button>
          <div className="border-t border-gray-100 dark:border-gray-800 pt-3">
            <button
              onClick={() => setShowDeleteAccount(true)}
              className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-500 dark:text-gray-400 hover:text-red-600 dark:hover:text-red-400 hover:bg-red-50 dark:hover:bg-red-950 transition-colors ${TOUCH_TARGET_ROW}`}
            >
              <UserX size={18} />
              회원 탈퇴
            </button>
          </div>
        </SectionCard>
      </div>

      {showDeleteAccount && <DeleteAccountModal onClose={() => setShowDeleteAccount(false)} />}
      {showChangePassword && <ChangePasswordModal onClose={() => setShowChangePassword(false)} />}
    </div>
  );
}
