import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NativeAuthProvider } from "../components/AuthProvider";
import { ReportsPage } from "../pages/Pages";

const principal = {
  subject: "user-1",
  email: "analyst@example.com",
  role: "SECURITY_ANALYST" as const,
  organization_id: "org-1",
};

const reports = {
  items: [{
    report_id: "run-1",
    run_type: "simulation",
    created_at: "2026-12-25T00:00:00Z",
    completed_at: "2026-12-25T00:00:01Z",
  }],
  page: 1,
  page_size: 50,
  total: 1,
};

const reportDetails = {
  report_id: "run-1",
  run_type: "simulation",
  created_at: "2026-12-25T00:00:00Z",
  completed_at: "2026-12-25T00:00:01Z",
  configuration: { ticks: 2, seed: 17, jamming_enabled: false },
  result: {
    agents: [{ agent_id: "agent-1", status: "active" }],
    evidence: [{ evidence_id: "evidence-1", source: "sensor-1" }],
    trust_states: { "agent-1": { expected_trust: 0.7 } },
    decisions: [{ decision_id: "decision-1", outcome: "continue" }],
    network_events: [{ delivery_status: "summary" }],
    mesh_metrics: { packet_delivery_ratio: 0.8 },
    safer_mae: 0.1,
  },
};

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("report details", () => {
  it("opens a report and displays the returned configuration and technical results", async () => {
    sessionStorage.setItem("safer_native_access_token", "test-token");
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      const body = url.endsWith("/reports?page=1&page_size=50")
        ? reports
        : url.endsWith("/reports/run-1")
          ? reportDetails
          : principal;
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

      it("filters administrator audit reports by recorded action", async () => {
        const admin = {
          ...principal,
          role: "ADMINISTRATOR" as const,
        };
        const auditReports = {
          items: [
            {
              report_id: "audit-invite",
              category: "Administrative and audit",
              configuration: { actor_id: "admin-1", action: "user.invite", target_id: "user-2", outcome: "success" },
              created_at: "2026-12-25T00:00:00Z",
              completed_at: "2026-12-25T00:00:00Z",
            },
            {
              report_id: "audit-role",
              category: "Administrative and audit",
              configuration: { actor_id: "admin-1", action: "user.role_change", target_id: "user-3", outcome: "success" },
              created_at: "2026-12-25T00:00:00Z",
              completed_at: "2026-12-25T00:00:00Z",
            },
          ],
          page: 1,
          page_size: 50,
          total: 2,
        };
        sessionStorage.setItem("safer_native_access_token", "test-token");
        const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          const body = url.endsWith("/reports?page=1&page_size=50")
            ? auditReports
            : admin;
          return new Response(JSON.stringify(body), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        });
        vi.stubGlobal("fetch", fetchMock);
        const queryClient = new QueryClient({
          defaultOptions: { queries: { retry: false } },
        });

        render(
          <NativeAuthProvider>
            <QueryClientProvider client={queryClient}>
              <ReportsPage />
            </QueryClientProvider>
          </NativeAuthProvider>,
        );

        expect(await screen.findByText("user.invite")).toBeInTheDocument();
        expect(screen.getByText("user.role_change")).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText("Filter audit reports by actor, action, resource or outcome"), {
          target: { value: "role_change" },
        });
        expect(screen.getByText("user.role_change")).toBeInTheDocument();
        expect(screen.queryByText("user.invite")).not.toBeInTheDocument();
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <NativeAuthProvider>
        <QueryClientProvider client={queryClient}>
          <ReportsPage />
        </QueryClientProvider>
      </NativeAuthProvider>,
    );

    await screen.findByText("run-1");
    fireEvent.click(screen.getByRole("button", { name: "View Details" }));

    expect(await screen.findByText("Report details")).toBeInTheDocument();
    expect(await screen.findByText("Configuration")).toBeInTheDocument();
    expect(screen.getByText("17")).toBeInTheDocument();
    expect(screen.getByText("Evidence")).toBeInTheDocument();
    expect(screen.getByText("Network metrics")).toBeInTheDocument();
    expect(screen.getByText("0.8")).toBeInTheDocument();
    const detailRequest = fetchMock.mock.calls.find(([input]) => String(input).endsWith("/reports/run-1"));
    expect(detailRequest).toBeDefined();
    expect(new Headers(detailRequest?.[1]?.headers).get("Authorization")).toBe("Bearer test-token");
  });
});
