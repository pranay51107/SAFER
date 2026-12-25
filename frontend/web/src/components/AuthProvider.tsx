import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type PropsWithChildren,
} from "react";
import type { Principal } from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "safer_native_access_token";

interface NativeAuthContextValue {
  token: string | null;
  principal: Principal | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  getAccessTokenSilently: () => Promise<string>;
}

const NativeAuthContext = createContext<NativeAuthContextValue | null>(null);

export function NativeAuthProvider({ children }: PropsWithChildren) {
  const [token, setToken] = useState<string | null>(() => sessionStorage.getItem(TOKEN_KEY));
  const [principal, setPrincipal] = useState<Principal | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    if (!token) {
      setPrincipal(null);
      setIsLoading(false);
      return;
    }
    const friendlySessionMessage = (status: number) =>
      status === 401 ? "Your secure session has expired. Sign in again." : "Your account information could not be loaded.";
    setIsLoading(true);
    void fetch(`${API_BASE}/api/v1/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error(friendlySessionMessage(response.status));
        return (await response.json()) as Principal;
      })
      .then(setPrincipal)
      .catch(() => {
        sessionStorage.removeItem(TOKEN_KEY);
        setToken(null);
        setPrincipal(null);
      })
      .finally(() => setIsLoading(false));
  }, [token]);

  const login = useCallback(async (email: string, password: string) => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
    } catch {
      throw new Error("We couldn't connect to SAFER. Please try again shortly.");
    }
    const body = await response.json().catch(() => null);
    if (!response.ok) {
      if (response.status === 401) throw new Error("Incorrect email or password. Please try again.");
      if (response.status === 403) throw new Error(body?.message ?? "You don't have permission to access this account.");
      if (response.status === 429) throw new Error("Too many attempts. Please wait before trying again.");
      if (response.status >= 500) throw new Error("We couldn't connect to SAFER. Please try again shortly.");
      throw new Error(body?.message ?? "Sign-in could not be completed.");
    }
    const nextToken = body.access_token as string;
    sessionStorage.setItem(TOKEN_KEY, nextToken);
    setPrincipal(body.principal as Principal);
    setToken(nextToken);
  }, []);

  const logout = useCallback(async () => {
    if (token) {
      await fetch(`${API_BASE}/api/v1/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => undefined);
    }
    sessionStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setPrincipal(null);
  }, [token]);

  const getAccessTokenSilently = useCallback(async () => {
    if (!token) throw new Error("The authenticated session did not provide an access token.");
    return token;
  }, [token]);

  const value = useMemo(
    () => ({
      token,
      principal,
      isAuthenticated: Boolean(token),
      isLoading,
      login,
      logout,
      getAccessTokenSilently,
    }),
    [token, principal, isLoading, login, logout, getAccessTokenSilently],
  );

  return <NativeAuthContext.Provider value={value}>{children}</NativeAuthContext.Provider>;
}

export function useNativeAuth() {
  const value = useContext(NativeAuthContext);
  if (!value) throw new Error("NativeAuthProvider is required");
  return value;
}
