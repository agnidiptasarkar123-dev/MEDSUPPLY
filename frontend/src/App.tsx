import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Route, Routes, useNavigate } from "react-router-dom";
import { AmbientMesh } from "./components/AmbientMesh";
import { AppShell } from "./components/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import {
  GlassSurface,
  PageContainer,
  Skeleton,
  ToastProvider,
} from "./components/primitives";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";

const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const InventoryPage = lazy(() => import("./pages/InventoryPage"));
const PredictionsPage = lazy(() => import("./pages/PredictionsPage"));
const ExpiryPage = lazy(() => import("./pages/ExpiryPage"));
const RedistributionPage = lazy(() => import("./pages/RedistributionPage"));
const ProcurementPage = lazy(() => import("./pages/ProcurementPage"));
const DecisionReasoningPage = lazy(
  () => import("./pages/DecisionReasoningPage"),
);
const SimulationLabPage = lazy(() => import("./pages/SimulationLabPage"));
const NetworkPage = lazy(() => import("./pages/NetworkPage"));
const ReportsPage = lazy(() => import("./pages/ReportsPage"));
const ApprovalsAuditPage = lazy(() => import("./pages/ApprovalsAuditPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));

function PageLoadingSkeleton({ label }: { label: string }) {
  return (
    <PageContainer>
      <GlassSurface level="base" aria-label={label}>
        <div className="stack-md">
          <Skeleton height={28} label={label} />
          <Skeleton height={18} />
          <Skeleton height={180} />
        </div>
      </GlassSurface>
    </PageContainer>
  );
}

function AuthenticatedApp() {
  const { user, loading, pendingLandingRoute, consumePendingLandingRoute } =
    useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!user || !pendingLandingRoute) return;
    const target = consumePendingLandingRoute();
    if (target) {
      navigate(target, { replace: true });
    }
  }, [user, pendingLandingRoute, consumePendingLandingRoute, navigate]);

  if (loading) {
    return (
      <div className="login-stage">
        <GlassSurface
          level="base"
          heroShape
          className="login-panel"
          aria-label="Verifying active session"
        >
          <div className="stack-md">
            <Skeleton height={28} label="Verifying active session" />
            <Skeleton height={44} />
            <Skeleton height={44} />
          </div>
        </GlassSurface>
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return (
    <AppShell>
      <Suspense fallback={<PageLoadingSkeleton label="Loading workspace..." />}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/inventory" element={<InventoryPage />} />
          <Route path="/predictions" element={<PredictionsPage />} />
          <Route path="/expiry" element={<ExpiryPage />} />
          <Route path="/redistribution" element={<RedistributionPage />} />
          <Route path="/procurement" element={<ProcurementPage />} />
          <Route path="/reasoning" element={<DecisionReasoningPage />} />
          <Route path="/simulation-lab" element={<SimulationLabPage />} />
          <Route path="/network" element={<NetworkPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/approvals-audit" element={<ApprovalsAuditPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </AppShell>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <AmbientMesh />
            <BrowserRouter>
              <AuthenticatedApp />
            </BrowserRouter>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </ErrorBoundary>
  );
}

export default App;
