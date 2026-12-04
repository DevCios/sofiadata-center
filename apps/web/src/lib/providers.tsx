"use client";

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { apiRequest } from "@/lib/api-client";
import type { AuthUser, BrandingConfig } from "@/lib/types";

const DEFAULT_BRANDING: BrandingConfig = {
  product_name: "SOFIA DATA",
  console_title: "SOFIA DATA Console",
  tagline: "Enterprise Remote Monitoring & Management",
  company_name: "SOFIA DATA",
  support_email: "support@sofiadata.local",
  logo_mark: "SD",
  theme: {
    primary: "#0f172a",
    accent: "#2563eb",
    surface: "#f8fafc",
    danger: "#dc2626",
    success: "#16a34a",
    warning: "#d97706",
  },
};

interface AppContextValue {
  branding: BrandingConfig;
  accessToken: string | null;
  user: AuthUser | null;
  activeTenantId: string | null;
  setActiveTenantId: (tenantId: string | null) => void;
  setSession: (token: string, user: AuthUser) => void;
  clearSession: () => void;
  hasPermission: (perm: string) => boolean;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProviders({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  const [branding, setBranding] = useState<BrandingConfig>(DEFAULT_BRANDING);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [activeTenantId, setActiveTenantId] = useState<string | null>(null);

  useEffect(() => {
    apiRequest<BrandingConfig>("/branding")
      .then((cfg) => {
        setBranding(cfg);
        const root = document.documentElement;
        root.style.setProperty("--brand-primary", cfg.theme.primary);
        root.style.setProperty("--brand-accent", cfg.theme.accent);
        root.style.setProperty("--brand-surface", cfg.theme.surface);
      })
      .catch(() => {
        // Fallback to default brand tokens when API is offline
      });
  }, []);

  const setSession = useCallback((token: string, authUser: AuthUser) => {
    setAccessToken(token);
    setUser(authUser);
    const firstTenant = authUser.memberships.find((m) => m.tenant_id !== null)?.tenant_id ?? null;
    setActiveTenantId(firstTenant);
  }, []);

  const clearSession = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setActiveTenantId(null);
    queryClient.clear();
  }, [queryClient]);

  const value = useMemo<AppContextValue>(() => {
    const activeMembership =
      user?.memberships.find((m) => m.tenant_id === activeTenantId) ??
      user?.memberships.find((m) => m.scope === "platform") ??
      user?.memberships[0];

    return {
      branding,
      accessToken,
      user,
      activeTenantId,
      setActiveTenantId,
      setSession,
      clearSession,
      hasPermission: (perm: string) => Boolean(activeMembership?.permissions.includes(perm)),
    };
  }, [branding, accessToken, user, activeTenantId, setSession, clearSession]);

  return (
    <QueryClientProvider client={queryClient}>
      <AppContext.Provider value={value}>{children}</AppContext.Provider>
    </QueryClientProvider>
  );
}

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) {
    throw new Error("useAppContext must be used inside AppProviders");
  }
  return ctx;
}
