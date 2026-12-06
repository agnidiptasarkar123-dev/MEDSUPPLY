import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { apiRequest, onUnauthorizedSession } from "../api/client";
import type { AuthenticatedUser } from "../types/api";

interface AuthContextValue {
  user: AuthenticatedUser | null;
  loading: boolean;
  sessionExpiredMessage: string | null;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
  clearSessionExpiredMessage: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpiredMessage, setSessionExpiredMessage] = useState<
    string | null
  >(null);

  const refreshSession = useCallback(async () => {
    try {
      const resp = await apiRequest<AuthenticatedUser>("/api/v1/auth/me", {
        skipUnauthorizedBroadcast: true,
      });
      setUser(resp.data);
      setSessionExpiredMessage(null);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
    return onUnauthorizedSession(() => {
      setUser(null);
      setSessionExpiredMessage(
        "Your session expired or was revoked. Please sign in again.",
      );
    });
  }, [refreshSession]);

  const login = useCallback(async (username: string, password: string) => {
    const resp = await apiRequest<AuthenticatedUser>("/api/v1/auth/login", {
      method: "POST",
      body: { username, password },
      skipUnauthorizedBroadcast: true,
    });
    setUser(resp.data);
    setSessionExpiredMessage(null);
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiRequest<{ logged_out: boolean }>("/api/v1/auth/logout", {
        method: "POST",
        skipUnauthorizedBroadcast: true,
      });
    } finally {
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        sessionExpiredMessage,
        login,
        logout,
        refreshSession,
        clearSessionExpiredMessage: () => setSessionExpiredMessage(null),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
