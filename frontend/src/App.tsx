import { lazy, LazyExoticComponent, Suspense, useCallback, useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import AppLayout from "./components/layout/AppLayout";
import ErrorBoundary from "./components/ErrorBoundary";
import PageLoader from "./components/common/PageLoader";
import TopLoadingBar from "./components/common/TopLoadingBar";
import Toaster from "./components/Toaster";
import { useAuthStore, AUTH_ME_CACHE_KEY } from "./stores/authStore";
import { useThemeStore } from "./stores/themeStore";
import { usePushNotifications } from "./hooks/usePushNotifications";
import { useSyncAllWatcher } from "./hooks/useSyncAllWatcher";
import { useWidget } from "./hooks/useWidget";
import { useMainPageFetching } from "./hooks/usePortfolioTabFetching";
import BiometricGuard from "./components/common/BiometricGuard";
import { isHomeEntryPath, prefetchDashboardData as prefetchQueries } from "./api/prefetch";
import { storageRemove } from "./utils/safeStorage";
import { CACHE_OWNER_CHANGED_EVENT } from "./utils/cacheOwner";
import { runWhenIdle } from "./lib/idle";
import { loadAssetsPage } from "./lib/routePreload";
import { readValidStoredToken } from "./lib/storedSession";

const LoginPage = lazy(() => import("./pages/LoginPage"));
const RegisterPage = lazy(() => import("./pages/RegisterPage"));
const ForgotPasswordPage = lazy(() => import("./pages/ForgotPasswordPage"));
const ResetPasswordPage = lazy(() => import("./pages/ResetPasswordPage"));
const AuthCallbackPage = lazy(() => import("./pages/AuthCallbackPage"));
const RebalancingPlanConfirmPage = lazy(() => import("./pages/RebalancingPlanConfirmPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
// 하위 페이지(투자현황·계좌관리)를 부모 청크와 동시에 받는다(plans/213 C2)
const AssetsPage = lazy(() => loadAssetsPage());
const InvestPlanPage = lazy(() => import("./pages/InvestPlanPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const NotificationSettingsPage = lazy(() => import("./pages/NotificationSettingsPage"));
const AlertInboxPage = lazy(() => import("./pages/AlertInboxPage"));
const RebalancingPage = lazy(() => import("./pages/RebalancingPage"));
const AnnualReportPage = lazy(() => import("./pages/AnnualReportPage"));

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const isAuthChecking = useAuthStore((s) => s.isAuthChecking);
  if (isAuthChecking) return <PageLoader />;
  return isAuthenticated ? <>{children}</> : <Navigate to="/login" replace />;
}

function LazyRoute({ Component }: { Component: LazyExoticComponent<() => React.JSX.Element> }) {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary resetKey={pathname}>
      <Suspense fallback={<PageLoader />}>
        <Component />
      </Suspense>
    </ErrorBoundary>
  );
}

/** 로딩 바 전용 leaf — useIsFetching 카운트가 바뀔 때마다 리렌더되므로 라우트 트리와 분리한다
 * (AppRoutes에 두면 로드 버스트·폴링 때마다 현재 페이지 전체가 다시 렌더됐다) */
function AppTopLoadingBar() {
  const isAuthChecking = useAuthStore((s) => s.isAuthChecking);
  const isPageLoading = useMainPageFetching();
  return <TopLoadingBar isVisible={isAuthChecking || isPageLoading} />;
}

function AppRoutes() {
  usePushNotifications();
  useSyncAllWatcher();

  return (
    <>
      <AppTopLoadingBar />
      <Routes>
        <Route path="/login" element={<LazyRoute Component={LoginPage} />} />
        <Route path="/register" element={<LazyRoute Component={RegisterPage} />} />
        <Route path="/forgot-password" element={<LazyRoute Component={ForgotPasswordPage} />} />
        <Route path="/reset-password" element={<LazyRoute Component={ResetPasswordPage} />} />
        <Route path="/auth/callback" element={<LazyRoute Component={AuthCallbackPage} />} />
        <Route
          path="/rebalancing/plan-confirm"
          element={<LazyRoute Component={RebalancingPlanConfirmPage} />}
        />
        <Route
          path="/"
          element={
            <ErrorBoundary>
              <PrivateRoute>
                <BiometricGuard>
                  <AppLayout />
                </BiometricGuard>
              </PrivateRoute>
            </ErrorBoundary>
          }
        >
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="dashboard" element={<LazyRoute Component={DashboardPage} />} />
          <Route path="assets" element={<LazyRoute Component={AssetsPage} />} />
          <Route path="invest-plan" element={<LazyRoute Component={InvestPlanPage} />} />
          <Route path="settings" element={<LazyRoute Component={SettingsPage} />} />
          <Route
            path="settings/notifications"
            element={<LazyRoute Component={NotificationSettingsPage} />}
          />
          <Route path="settings/inbox" element={<LazyRoute Component={AlertInboxPage} />} />
          <Route path="rebalancing" element={<LazyRoute Component={RebalancingPage} />} />
          <Route path="annual-report" element={<LazyRoute Component={AnnualReportPage} />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Route>
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </>
  );
}

export default function App() {
  const isDark = useThemeStore((s) => s.isDark);
  const checkAuth = useAuthStore((s) => s.checkAuth);
  const logout = useAuthStore((s) => s.logout);
  const queryClient = useQueryClient();
  useWidget();

  useEffect(() => {
    document.documentElement.classList.toggle("dark", isDark);
  }, [isDark]);

  const prefetchDashboardData = useCallback(() => {
    // 딥링크로 다른 화면에 들어온 부팅이면 홈 데이터·청크를 받지 않는다(plans/151 B3)
    if (!isHomeEntryPath(window.location.pathname)) return;
    prefetchQueries(queryClient);
    import("./pages/DashboardPage").catch(() => {});
  }, [queryClient]);

  useEffect(() => {
    // 세션이 감지되는 순간(localStorage, 네트워크 전) prefetch를 /auth/me와 병렬 실행
    const run = () => void checkAuth(prefetchDashboardData);
    // 낙관적 로그인 + 유효한 저장 토큰이면 화면과 API가 SDK 없이 돈다 — SDK(약 200KB) 로드·세션 확인을 첫 렌더·
    // 데이터 요청과 경쟁시키지 않고 유휴 시간에(plans/213 B2). 홈 데이터는 persist 복원 직후 이미 받기 시작한다
    if (useAuthStore.getState().isAuthenticated && readValidStoredToken()) runWhenIdle(run);
    else run();
  }, [checkAuth, prefetchDashboardData]);

  useEffect(() => {
    const handleSessionExpired = () => {
      // clear()의 제거 이벤트를 persister가 받아 빈 상태를 다시 저장하므로(5s throttle) persist 캐시도
      // 사실상 비워진다 — 공용 기기에서 다음 사용자에게 이전 데이터가 보이지 않는 쪽이라 의도대로 둔다.
      // 저장소 키 자체 삭제는 명시적 로그아웃(useLogout.ts)·탈퇴에서 한다.
      queryClient.clear();
      storageRemove(AUTH_ME_CACHE_KEY);
      void logout();
    };
    window.addEventListener("growlio:session-expired", handleSessionExpired);
    return () => window.removeEventListener("growlio:session-expired", handleSessionExpired);
  }, [logout, queryClient]);

  useEffect(() => {
    // 다른 사용자가 로그인함 — 이전 사용자의 메모리 캐시를 비운다(persist 키는 claimCacheOwner가 지움)
    const handleOwnerChanged = () => queryClient.clear();
    window.addEventListener(CACHE_OWNER_CHANGED_EVENT, handleOwnerChanged);
    return () => window.removeEventListener(CACHE_OWNER_CHANGED_EVENT, handleOwnerChanged);
  }, [queryClient]);

  return (
    <>
      <Toaster />
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </>
  );
}
