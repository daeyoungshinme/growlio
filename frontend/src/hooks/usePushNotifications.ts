/**
 * FCM 푸시 알림 등록 훅 — Capacitor 네이티브 환경에서만 동작.
 *
 * 인증 상태가 활성화될 때 권한 요청 → 토큰 등록 → 백엔드에 저장.
 * 웹/PWA 환경에서는 아무 동작 없이 종료.
 */
import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import type { PluginListenerHandle } from "@capacitor/core";
import { useAuthStore } from "@/stores/authStore";
import { toast } from "@/utils/toast";
import { isNativePlatform } from "@/utils/platform";
import { registerPushToken } from "@/api/settings";
import { usePushNotificationStore } from "@/stores/pushNotificationStore";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { useLatestRef } from "@/hooks/useLatestRef";
import { assetManagementUrl, investPlanUrl } from "@/utils/tabUrl";
import { storageGet, storageRemove, storageSet } from "@/utils/safeStorage";
import { pushOptOutKey } from "@/constants/storageKeys";

function currentOptOutKey(): string | null {
  const userId = useAuthStore.getState().userId;
  return userId ? pushOptOutKey(userId) : null;
}

/** 설정탭 "다시 시도"·"켜기"에서 사용 — 실제 토큰 수신은 usePushNotifications()가 마운트해둔
 * "registration" 리스너가 처리하므로, 여기서는 끈 기록 해제 + 권한 재요청 + register() 호출만 한다. */
export async function retryPushRegistration(): Promise<void> {
  const { setStatus } = usePushNotificationStore.getState();
  if (!isNativePlatform()) {
    setStatus("unsupported");
    return;
  }
  const optOutKey = currentOptOutKey();
  if (optOutKey) storageRemove(optOutKey);
  setStatus("requesting");
  // 호출부가 void로 부르므로 여기서 잡지 않으면 처리되지 않은 rejection이 되고 버튼이 "확인 중"에 멈춘다
  try {
    const { PushNotifications } = await import("@capacitor/push-notifications");
    const permission = await PushNotifications.requestPermissions();
    if (permission.receive !== "granted") {
      setStatus("denied");
      return;
    }
    await PushNotifications.register();
  } catch {
    setStatus("error");
  }
}

/** 설정탭에서 푸시 알림을 끌 때 사용 — 백엔드에 저장된 FCM 토큰을 삭제하고 끈 기록을 남긴다.
 * 토큰 삭제가 실패하면 서버엔 토큰이 남아 푸시가 계속 오므로, 끈 기록·"꺼짐" 표시 없이 켜진 상태를 유지하고
 * 오류를 알린다(plans/118 C1). 호출부가 void로 부르므로 여기서 잡는다. */
export async function disablePushNotifications(): Promise<void> {
  const { status, setStatus } = usePushNotificationStore.getState();
  if (status === "requesting") return;
  // 요청 중에는 설정 버튼이 "확인 중..."으로 잠긴다 — 이중 탭으로 DELETE가 두 번 가지 않게(plans/119 C4)
  setStatus("requesting");
  try {
    await registerPushToken(null);
  } catch {
    setStatus(status);
    toast("푸시 알림을 끄지 못했습니다. 잠시 후 다시 시도하세요.", "error");
    return;
  }
  const optOutKey = currentOptOutKey();
  if (optOutKey) storageSet(optOutKey, "1");
  setStatus("disabled");
}

/** 백엔드 push_service.py의 data.type 값 → 앱 내 딥링크 경로 매핑 (data가 없거나 알 수 없는 type이면 null). */
export function resolvePushDeepLink(
  data: Record<string, string> | undefined | null,
): string | null {
  const type = data?.type;
  if (!type) return null;

  switch (type) {
    // 서버 중단으로 빠진 정기 적립(plans/163 A2) — 같은 포트폴리오 실행 화면에서 지금 실행
    case "REBALANCING":
    case "DCA_MISSED": {
      const portfolioId = data.portfolio_id;
      return portfolioId
        ? rebalancingUrl({ tab: "포트폴리오", portfolioId, openExecution: true })
        : rebalancingUrl({ tab: "진단" });
    }
    // 매수 만료·적립 해외 매수 환전 대기(plans/120)도 이력 탭에서 확인·다시 매수
    case "REBALANCING_PLAN_PENDING":
    case "REBALANCING_EXECUTED":
    case "REBALANCING_PLAN_EXECUTION_FAILED":
    case "REBALANCING_PLAN_EXPIRED":
    case "DCA_FX_REQUIRED":
      return rebalancingUrl({ tab: "이력" });
    // 세금·시장·하루 한도 게이트로 자동 실행이 보류된 알림 — 해결은 자동화 설정 조정이라 설정 모달로 연다
    // (예전엔 매핑이 없어 알림을 눌러도 앱 첫 화면에 머물렀다, plans/63 P3-4)
    // 동기화가 끊겨 자동 실행이 보류됨 — 해결은 계좌 다시 동기화라 계좌관리로 연다(메일엔 링크 없음)
    case "REBALANCING_STALE_SNAPSHOT_BLOCKED":
      return assetManagementUrl();
    case "REBALANCING_TAX_GATE_BLOCKED":
    case "REBALANCING_MARKET_GATE_BLOCKED":
    case "REBALANCING_DAILY_CAP_BLOCKED": {
      const portfolioId = data.portfolio_id;
      return portfolioId
        ? rebalancingUrl({ tab: "포트폴리오", portfolioId, openAlert: "1" })
        : rebalancingUrl({ tab: "포트폴리오" });
    }
    case "MARKET_SIGNAL":
    case "MARKET_SIGNAL_DIGEST":
      return rebalancingUrl({ tab: "진단" });
    case "GOAL_ASSET":
    case "GOAL_DEPOSIT":
      return investPlanUrl("적립 계획");
    case "GOAL_DIVIDEND":
      return investPlanUrl("배당 계획");
    case "DCA_CASH_SHORTFALL":
      return investPlanUrl("적립 계획");
    // 환전 계획 구간 환율 알림(plans/121) — 계획 › 환전 탭(plans/149)
    case "FX_PLAN":
      return investPlanUrl("환전");
    // 낙폭 추매 안내(plans/147) — 추매 카드를 펼치고 스크롤(InvestPlanPage `DIP_BUY_ANCHOR`)
    case "DCA_DIP_BUY":
      return `${investPlanUrl("적립 계획")}#dip-buy`;
    // 예전엔 매핑이 없어 눌러도 첫 화면에 머물렀다(plans/90 B5)
    case "CHALLENGE_REMINDER":
    case "CHALLENGE_WRAPUP":
      return investPlanUrl("챌린지");
    case "YEAR_END_TAX_REMINDER":
      return investPlanUrl("절세");
    case "RECOMMENDATION_DRIFT":
      return rebalancingUrl({ tab: "목표 조정", mode: "추천" });
    // 전술 국면 변경 — 백엔드 push_type이 소문자(tactical_regime_check.py)라 그대로 매핑
    case "tactical_regime":
    case "tactical_dip":
      return rebalancingUrl({ tab: "목표 조정", mode: "전술" });
    default:
      return null;
  }
}

export function usePushNotifications() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const userId = useAuthStore((s) => s.userId);
  const navigate = useNavigate();
  // navigate는 경로마다 새로 만들어진다 — deps에 넣으면 화면 이동마다 권한 요청·register·토큰 PUT이 반복된다
  const navigateRef = useLatestRef(navigate);
  const setStatus = usePushNotificationStore((s) => s.setStatus);

  useEffect(() => {
    if (!isNativePlatform()) {
      setStatus("unsupported");
      return;
    }
    if (!isAuthenticated) return;

    const handles: PluginListenerHandle[] = [];
    let cancelled = false;

    async function setup() {
      const { PushNotifications } = await import("@capacitor/push-notifications");

      // 리스너는 권한·끈 기록 확인보다 먼저 붙인다 — 거부·끔 상태에서 일찍 return하면 설정탭 "다시 시도"가
      // register()를 불러도 토큰을 받을 리스너가 없어 상태가 "requesting"에 멈췄다(plans/117 C3)
      // FCM 토큰 수신 → 백엔드 등록
      const h1 = await PushNotifications.addListener("registration", async ({ value }) => {
        if (cancelled) return;
        try {
          await registerPushToken(value);
          setStatus("registered");
        } catch {
          // 푸시는 선택적 기능 — 실패해도 앱 동작에 영향 없음
          setStatus("error");
        }
      });

      // 앱 포그라운드 상태에서 알림 수신
      const h2 = await PushNotifications.addListener("pushNotificationReceived", (notification) => {
        if (cancelled) return;
        // 기본 type은 "error"라 일반 알림이 빨간 토스트·오류 진동으로 보였다
        toast(notification.body ?? notification.title ?? "새 알림이 도착했습니다", "info");
      });

      // 알림 탭(백그라운드/종료 상태에서 열람) → 관련 화면으로 딥링크 이동
      const h3 = await PushNotifications.addListener(
        "pushNotificationActionPerformed",
        (action) => {
          if (cancelled) return;
          const path = resolvePushDeepLink(action.notification.data);
          if (path) void navigateRef.current(path);
        },
      );

      // FCM 등록 실패(구글 플레이 서비스 없음·네트워크) — 없으면 상태가 "requesting"에 멈춘다(plans/115 B4)
      const h4 = await PushNotifications.addListener("registrationError", () => {
        if (!cancelled) setStatus("error");
      });

      if (cancelled) {
        await Promise.all([h1.remove(), h2.remove(), h3.remove(), h4.remove()]);
        return;
      }
      handles.push(h1, h2, h3, h4);

      if (userId && storageGet(pushOptOutKey(userId)) === "1") {
        setStatus("disabled");
        return;
      }

      setStatus("requesting");
      const permission = await PushNotifications.requestPermissions();
      if (cancelled) return;
      if (permission.receive !== "granted") {
        setStatus("denied");
        return;
      }

      await PushNotifications.register();
    }

    // 권한 요청·register가 throw하면 처리되지 않은 rejection으로 남고 상태가 "requesting"에 멈췄다
    setup().catch(() => {
      if (!cancelled) setStatus("error");
    });

    return () => {
      cancelled = true;
      handles.forEach((h) => h.remove());
    };
  }, [isAuthenticated, userId, navigateRef, setStatus]);
}
