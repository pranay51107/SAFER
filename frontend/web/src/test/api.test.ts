import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiDownload, apiRequest } from "../services/api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("API access token handling", () => {
  it("fails explicitly without issuing an unauthenticated request", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest("/auth/me", undefined)).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
    } satisfies Partial<ApiError>);
    await expect(apiDownload("/reports/report-1/export", undefined)).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("sends the access token as a bearer header", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ subject: "auth0|test" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest("/auth/me", "test-access-token")).resolves.toEqual({
      subject: "auth0|test",
    });

    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init.headers).get("Authorization")).toBe(
      "Bearer test-access-token",
    );
  });

  it("preserves safe validation details for the form to display", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        error: "invalid_request",
        message: "Request validation failed",
        request_id: "request-test",
        details: [{ field: "byzantine_agents", message: "The supplied fields are inconsistent." }],
      }), {
        status: 422,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest("/simulations", "test-access-token")).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      details: [{ field: "byzantine_agents", message: "The supplied fields are inconsistent." }],
    } satisfies Partial<ApiError>);
  });
});
