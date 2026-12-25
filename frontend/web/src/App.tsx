import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { NativeAuthProvider } from "./components/AuthProvider";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { AppLayout } from "./layouts/AppLayout";
import {
  AgentNetworkPage,
  ConsensusPage,
  DecisionPage,
  EvidencePage,
  ExperimentPage,
  LandingPage,
  LoginPage,
  ForgotPasswordPage,
  ResetPasswordPage,
  NetworkPage,
  OverviewPage,
  ReportsPage,
  RegisterPage,
  SettingsPage,
  SimulationPage,
  TrustPage,
} from "./pages/Pages";
import type { UserRole } from "./types/api";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 15_000 },
  },
});

function RolePage({ roles, children }: { roles: UserRole[]; children: ReactNode }) {
  return <ProtectedRoute roles={roles}>{children}</ProtectedRoute>;
}

function RoutesView() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route path="/overview" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"]}><OverviewPage /></RolePage>} />
        <Route path="/agents" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"]}><AgentNetworkPage /></RolePage>} />
        <Route path="/trust" element={<RolePage roles={["SECURITY_ANALYST"]}><TrustPage /></RolePage>} />
        <Route path="/evidence" element={<RolePage roles={["SECURITY_ANALYST"]}><EvidencePage /></RolePage>} />
        <Route path="/consensus" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"]}><ConsensusPage /></RolePage>} />
        <Route path="/network" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"]}><NetworkPage /></RolePage>} />
        <Route path="/decisions" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"]}><DecisionPage /></RolePage>} />
        <Route path="/simulations" element={<RolePage roles={["OPERATIONS_CONTROLLER"]}><SimulationPage /></RolePage>} />
        <Route path="/experiments" element={<RolePage roles={["RESEARCHER"]}><ExperimentPage /></RolePage>} />
        <Route path="/reports" element={<RolePage roles={["ADMINISTRATOR", "OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"]}><ReportsPage /></RolePage>} />
        <Route path="/settings" element={<RolePage roles={["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER", "ADMINISTRATOR"]}><SettingsPage /></RolePage>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function Application() {
  return (
    <NativeAuthProvider>
      <QueryClientProvider client={queryClient}><RoutesView /></QueryClientProvider>
    </NativeAuthProvider>
  );
}

export default function App() {
  return <BrowserRouter><Application /></BrowserRouter>;
}
