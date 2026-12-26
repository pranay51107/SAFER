import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NativeAuthProvider } from "../components/AuthProvider";
import { SimulationPage } from "../pages/Pages";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("simulation batches", () => {
  it("submits independent runs with reproducible seeds and displays backend progress", async () => {
    const principal = {
      subject: "ops-one",
      email: "ops@example.com",
      role: "OPERATIONS_CONTROLLER" as const,
      organization_id: "org-one",
    };
    const submissions: Array<Record<string, unknown>> = [];
    sessionStorage.setItem("safer_native_access_token", "test-token");
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      let body: Record<string, unknown>;
      if (url.endsWith("/api/v1/simulations") && init?.method === "POST") {
        const submitted = JSON.parse(String(init.body)) as Record<string, unknown>;
        submissions.push(submitted);
        const index = submissions.length;
        body = {
          run_id: `simulation-${index}`,
          status: "completed",
          created_at: "2026-12-26T00:00:00Z",
          updated_at: "2026-12-26T00:00:01Z",
          configuration: submitted,
          progress: {
            current_simulation: index,
            total_simulations: submitted.number_of_simulations,
            current_tick: submitted.ticks_per_simulation,
            total_ticks: submitted.ticks_per_simulation,
            stage: "result_persistence",
            updated_at: "2026-12-26T00:00:01Z",
          },
        };
      } else if (url.includes("/results")) {
        const index = url.includes("simulation-1") ? 1 : 2;
        body = {
          run_id: `simulation-${index}`,
          status: "completed",
          result: {
            seed: submissions[index - 1].seed,
            safer_mae: index,
            arithmetic_mean_mae: index + 1,
          },
        };
      } else if (url.endsWith("/api/v1/simulations?page=1&page_size=25")) {
        body = { items: [], page: 1, page_size: 25, total: 0 };
      } else {
        body = principal;
      }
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
          <SimulationPage />
        </QueryClientProvider>
      </NativeAuthProvider>,
    );

    fireEvent.change(screen.getByLabelText("Number of simulations"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Total agents"), { target: { value: "12" } });
    fireEvent.change(screen.getByLabelText("Byzantine agents"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Execute runs" }));

    expect(await screen.findByText("Mean per-run SAFER MAE")).toBeInTheDocument();
    expect(submissions).toHaveLength(2);
    expect(submissions.map((submission) => submission.seed)).toEqual([42, 1042]);
    expect(submissions.map((submission) => submission.original_seed)).toEqual([42, 42]);
    expect(submissions.every((submission) =>
      submission.ticks_per_simulation === 10 && submission.number_of_simulations === 2
        && submission.simulated_jamming === true && submission.total_agents === 12
        && submission.byzantine_agents === 0
    )).toBe(true);
    expect(screen.getAllByText("10 / 10 ticks")).toHaveLength(2);
    expect(screen.getAllByText("Saving results")).toHaveLength(2);
    expect(screen.getAllByText("2026-12-26T00:00:01Z")).toHaveLength(2);
    expect(screen.getByText("100%")).toBeInTheDocument();
  });

  it("shows safe field-level details returned for an invalid run configuration", async () => {
    const principal = {
      subject: "ops-one",
      email: "ops@example.com",
      role: "OPERATIONS_CONTROLLER" as const,
      organization_id: "org-one",
    };
    sessionStorage.setItem("safer_native_access_token", "test-token");
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/v1/simulations") && init?.method === "POST") {
        return new Response(JSON.stringify({
          error: "invalid_request",
          message: "Request validation failed",
          request_id: "request-test",
          details: [{
            field: "byzantine_agents",
            message: "The supplied fields are inconsistent.",
          }],
        }), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        });
      }
      const body = url.endsWith("/api/v1/simulations?page=1&page_size=25")
        ? { items: [], page: 1, page_size: 25, total: 0 }
        : principal;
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
          <SimulationPage />
        </QueryClientProvider>
      </NativeAuthProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Execute runs" }));
    const details = await screen.findByRole("list", { name: "Request validation details" });
    expect(details).toHaveTextContent("byzantine_agents: The supplied fields are inconsistent.");
  });
});
