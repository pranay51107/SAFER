import type { UserRole } from "../types/api";

export interface NavigationItem {
  label: string;
  path: string;
  roles: UserRole[];
}

export const navigationItems: NavigationItem[] = [
  { label: "Overview", path: "/overview", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"] },
  { label: "Agent network", path: "/agents", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"] },
  { label: "Trust Assessment", path: "/trust", roles: ["SECURITY_ANALYST"] },
  { label: "Evidence Analysis", path: "/evidence", roles: ["SECURITY_ANALYST"] },
  { label: "Consensus & Fusion", path: "/consensus", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"] },
  { label: "Network Performance", path: "/network", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"] },
  { label: "Decision intelligence", path: "/decisions", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST"] },
  { label: "Simulation lab", path: "/simulations", roles: ["OPERATIONS_CONTROLLER"] },
  { label: "Experiments", path: "/experiments", roles: ["RESEARCHER"] },
  { label: "Reports", path: "/reports", roles: ["ADMINISTRATOR", "OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER"] },
  { label: "Security & Access", path: "/settings", roles: ["OPERATIONS_CONTROLLER", "SECURITY_ANALYST", "RESEARCHER", "ADMINISTRATOR"] },
];

export function navigationForRole(role: UserRole): NavigationItem[] {
  return navigationItems.filter((item) => item.roles.includes(role));
}

export function defaultPathForRole(role: UserRole): string {
  return navigationForRole(role)[0]?.path ?? "/";
}
