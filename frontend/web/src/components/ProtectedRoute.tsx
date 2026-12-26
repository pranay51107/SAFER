import { type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import type { UserRole } from "../types/api";
import { defaultPathForRole } from "../utils/navigation";
import { StateMessage } from "./ui";
import { useNativeAuth } from "./AuthProvider";

export function ProtectedRoute({ children, roles }: { children: ReactNode; roles?: UserRole[] }) {
  const { isAuthenticated, isLoading, principal } = useNativeAuth();
  const location = useLocation();
  if (isLoading) return <StateMessage kind="loading">Verifying session…</StateMessage>;
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ returnTo: location.pathname }} />;
  }
  if (!principal) return <StateMessage kind="error">Session profile unavailable.</StateMessage>;
  if (roles && !roles.includes(principal.role)) {
    return <Navigate to={defaultPathForRole(principal.role)} replace />;
  }
  return <>{children}</>;
}
