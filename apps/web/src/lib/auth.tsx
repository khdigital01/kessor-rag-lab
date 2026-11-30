"use client";

import { useQuery } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, type ReactNode } from "react";
import { ApiError, apiGet, onUnauthorized, setCsrfToken } from "./api";
import type { Classification, Me } from "./types";
import { CLASSIFICATIONS } from "./types";

interface AuthValue {
  me: Me;
  can: (perm: string) => boolean;
  hasRole: (role: string) => boolean;
  clearanceLevel: number;
  allowedClassifications: Classification[];
}

const AuthContext = createContext<AuthValue | null>(null);

export function useMeQuery() {
  return useQuery<Me, ApiError>({
    queryKey: ["me"],
    queryFn: () => apiGet<Me>("/me"),
    retry: false,
    staleTime: 60_000,
  });
}

export function AuthGate({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const q = useMeQuery();

  useEffect(() => {
    onUnauthorized(() => {
      const next = window.location.pathname + window.location.search;
      router.replace(`/login?next=${encodeURIComponent(next)}`);
    });
    return () => onUnauthorized(null);
  }, [router]);

  useEffect(() => {
    if (q.error?.status === 401) {
      const next = pathname + (typeof window !== "undefined" ? window.location.search : "");
      router.replace(`/login?next=${encodeURIComponent(next)}`);
    }
  }, [q.error, pathname, router]);

  useEffect(() => {
    if (q.data) setCsrfToken(q.data.csrf_token);
  }, [q.data]);

  const mustChange = Boolean(q.data?.must_change_password) && pathname !== "/change-password";
  useEffect(() => {
    // A temporary password must be changed before anything else (the API enforces this too).
    if (mustChange) router.replace(`/change-password?next=${encodeURIComponent(pathname)}`);
  }, [mustChange, pathname, router]);

  if (!q.data || mustChange) return <>{fallback}</>;
  const me = q.data;
  const level = CLASSIFICATIONS.indexOf(me.clearance);
  const value: AuthValue = {
    me,
    can: (perm) => me.permissions.includes(perm),
    hasRole: (role) => me.roles.includes(role),
    clearanceLevel: level,
    allowedClassifications: CLASSIFICATIONS.filter((_, i) => i <= level),
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthGate");
  return ctx;
}
