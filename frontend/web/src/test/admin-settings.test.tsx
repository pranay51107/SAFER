import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NativeAuthProvider } from "../components/AuthProvider";
import { SettingsPage } from "../pages/Pages";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("administrator account controls", () => {
  it("shows the administrator role correctly and disables self-lockout controls", async () => {
    const principal = {
      subject: "safer:admin-one",
      email: "admin@example.com",
      role: "ADMINISTRATOR" as const,
      organization_id: "org-one",
    };
    sessionStorage.setItem("safer_native_access_token", "test-token");
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.endsWith("/admin/users?page=1&page_size=100")
        ? {
            items: [{
              user_id: "admin-one",
              email: principal.email,
              role: "ADMINISTRATOR",
              status: "active",
            }],
            page: 1,
            page_size: 100,
            total: 1,
          }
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
          <SettingsPage />
        </QueryClientProvider>
      </NativeAuthProvider>,
    );

    const roleSelect = await screen.findByRole("combobox", { name: "Role for admin@example.com" });
    expect(roleSelect).toHaveValue("ADMINISTRATOR");
    expect(roleSelect).toBeDisabled();
    expect(screen.getByRole("button", { name: "Disable" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Create setup code" })).toBeDisabled();
  });
});
