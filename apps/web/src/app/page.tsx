"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { finalizeSlug, SLUG_PATTERN, toSlugInput } from "@/lib/slug";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Boxes,
  Building2,
  ClipboardList,
  LayoutDashboard,
  FileBarChart,
  LifeBuoy,
  LogOut,
  MapPin,
  Network,
  Monitor,
  Package,
  Shield,
  Terminal,
  Users,
  Zap,
} from "lucide-react";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import { useAppContext } from "@/lib/providers";
import type {
  AlertItem,
  AuditLogItem,
  AutomationJobItem,
  AutomationScriptItem,
  CriticalDeviceItem,
  DeviceItem,
  EnrollmentTokenCreatedItem,
  PaginatedResponse,
  RemoteAccessPolicyItem,
  RemoteSessionItem,
  Site,
  Tenant,
  TicketDetail,
  UserItem,
} from "@/lib/types";
import { AsyncState, Button, Card, Input, StatusBadge } from "@/components/ui/primitives";
import { DeviceSoftwarePanel } from "@/components/software/device-software-panel";
import { SoftwareDeploymentsPanel } from "@/components/software/software-deployments-panel";
import { AnsiblePanel } from "@/components/automation/ansible-panel";
import { PatchDeploymentsPanel } from "@/components/software/patch-deployments-panel";
import { PatchCompliancePanel } from "@/components/software/patch-compliance-panel";
import { NetworkPanel } from "@/components/network/network-panel";
import { TicketsPanel } from "@/components/tickets/tickets-panel";
import { ReportsPanel } from "@/components/reports/reports-panel";
import { AssetsPanel } from "@/components/assets/assets-panel";

type NavSection =
  | "dashboard"
  | "tenants"
  | "sites"
  | "devices"
  | "monitoring"
  | "software"
  | "network"
  | "tickets"
  | "reports"
  | "assets"
  | "remote"
  | "automation"
  | "users"
  | "audit";

export default function ConsoleHomePage() {
  const queryClient = useQueryClient();
  const {
    branding,
    accessToken,
    user,
    activeTenantId,
    setActiveTenantId,
    clearSession,
    hasPermission,
  } = useAppContext();
  const [section, setSection] = useState<NavSection>("dashboard");
  const [ticketFocus, setTicketFocus] = useState<string | null>(null);
  const [newTenantName, setNewTenantName] = useState("");
  const [newTenantSlug, setNewTenantSlug] = useState("");
  // Until the user edits the slug by hand, it follows the company name.
  const [slugEdited, setSlugEdited] = useState(false);
  const [newSiteCode, setNewSiteCode] = useState("");
  const [newSiteName, setNewSiteName] = useState("");
  const [newTokenName, setNewTokenName] = useState("");
  const [newTokenSiteId, setNewTokenSiteId] = useState("");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [remoteDeviceId, setRemoteDeviceId] = useState("");
  const [remoteMode, setRemoteMode] = useState<"desktop" | "terminal" | "files">("desktop");
  const [remoteAccessType, setRemoteAccessType] = useState<"attended" | "unattended">("attended");
  const [remoteReason, setRemoteReason] = useState("");
  const [scriptName, setScriptName] = useState("");
  const [scriptBody, setScriptBody] = useState("Get-ComputerInfo | Select-Object CsName, OsName");
  const [scriptRisk, setScriptRisk] = useState<"low" | "medium" | "high" | "critical">("low");
  const [jobScriptId, setJobScriptId] = useState("");
  const [jobDeviceId, setJobDeviceId] = useState("");
  const [jobName, setJobName] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const formErrorRef = useRef<HTMLDivElement>(null);
  // The banner sits at the top of the page: bring it into view so an error on a
  // form further down is not missed.
  useEffect(() => {
    if (formError) formErrorRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [formError]);

  const tenantsQuery = useQuery({
    queryKey: ["tenants", accessToken],
    queryFn: () =>
      apiRequestAll<Tenant>("/tenants", { token: accessToken }),
    enabled: Boolean(accessToken) && hasPermission("tenants:read"),
  });

  const sitesQuery = useQuery({
    queryKey: ["sites", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<Site>>("/sites", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("sites:read"),
  });

  const usersQuery = useQuery({
    queryKey: ["users", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<UserItem>>("/users", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && hasPermission("users:read"),
  });

  const auditQuery = useQuery({
    queryKey: ["audit", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<AuditLogItem>>("/audit-logs", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && hasPermission("audit:read"),
  });

  const devicesQuery = useQuery({
    queryKey: ["devices", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<DeviceItem>>("/devices", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("devices:read"),
  });

  const createEnrollmentTokenMutation = useMutation({
    mutationFn: () =>
      apiRequest<EnrollmentTokenCreatedItem>("/enrollment-tokens", {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body: {
          name: newTokenName || "Windows Endpoint Token",
          max_uses: 10,
          expires_in_hours: 24,
          site_id: newTokenSiteId || null,
        },
      }),
    onSuccess: (data) => {
      setNewTokenName("");
      setCreatedToken(data.raw_token);
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const updateDeviceSiteMutation = useMutation({
    mutationFn: ({ deviceId, siteId }: { deviceId: string; siteId: string }) =>
      apiRequest<DeviceItem>(`/devices/${deviceId}`, {
        method: "PATCH",
        token: accessToken,
        tenantId: activeTenantId,
        body: { site_id: siteId || null },
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["devices"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const revokeDeviceMutation = useMutation({
    mutationFn: (deviceId: string) =>
      apiRequest<DeviceItem>(`/devices/${deviceId}/revoke`, {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["devices"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const criticalDevicesQuery = useQuery({
    queryKey: ["critical-devices", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<CriticalDeviceItem[]>("/monitoring/critical-devices", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("monitoring:read"),
  });

  const alertsQuery = useQuery({
    queryKey: ["alerts", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<AlertItem>>("/alerts", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("alerts:read"),
    refetchInterval: 30000,
  });

  const alertActionMutation = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "acknowledge" | "resolve" }) =>
      apiRequest<AlertItem>(`/alerts/${id}/${action}`, {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["alerts"] });
      queryClient.invalidateQueries({ queryKey: ["critical-devices"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const alertTicketMutation = useMutation({
    mutationFn: (alertId: string) =>
      apiRequest<TicketDetail>(`/tickets/from-alert/${alertId}`, {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
      }),
    onSuccess: (ticket) => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["tickets"] });
      queryClient.invalidateQueries({ queryKey: ["ticket-summary"] });
      setTicketFocus(ticket.id);
      setSection("tickets");
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const remotePolicyQuery = useQuery({
    queryKey: ["remote-policy", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<RemoteAccessPolicyItem>("/remote-access/policy", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("remote:manage"),
  });

  const remoteSessionsQuery = useQuery({
    queryKey: ["remote-sessions", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<RemoteSessionItem>>("/remote-access/sessions", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("remote:manage"),
  });

  const createRemoteSessionMutation = useMutation({
    mutationFn: () =>
      apiRequest<RemoteSessionItem>("/remote-access/sessions", {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body: {
          device_id: remoteDeviceId,
          mode: remoteMode,
          access_type: remoteAccessType,
          reason: remoteReason,
        },
      }),
    onSuccess: () => {
      setRemoteReason("");
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["remote-sessions"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const remoteSessionActionMutation = useMutation({
    mutationFn: ({ id, action, body }: { id: string; action: string; body?: Record<string, unknown> }) =>
      apiRequest<RemoteSessionItem>(`/remote-access/sessions/${id}/${action}`, {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body,
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["remote-sessions"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const updateRemotePolicyMutation = useMutation({
    mutationFn: (body: Partial<RemoteAccessPolicyItem>) =>
      apiRequest<RemoteAccessPolicyItem>("/remote-access/policy", {
        method: "PATCH",
        token: accessToken,
        tenantId: activeTenantId,
        body,
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["remote-policy"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const scriptsQuery = useQuery({
    queryKey: ["automation-scripts", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<AutomationScriptItem>>("/automation/scripts", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("automation:read"),
  });

  const jobsQuery = useQuery({
    queryKey: ["automation-jobs", accessToken, activeTenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<AutomationJobItem>>("/automation/jobs", {
        token: accessToken,
        tenantId: activeTenantId,
      }),
    enabled: Boolean(accessToken) && Boolean(activeTenantId) && hasPermission("automation:read"),
  });

  const createScriptMutation = useMutation({
    mutationFn: () =>
      apiRequest<AutomationScriptItem>("/automation/scripts", {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body: { name: scriptName, shell: "pwsh", body: scriptBody, risk_level: scriptRisk },
      }),
    onSuccess: () => {
      setScriptName("");
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["automation-scripts"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const createJobMutation = useMutation({
    mutationFn: () =>
      apiRequest<AutomationJobItem>("/automation/jobs", {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body: { script_id: jobScriptId, name: jobName, device_ids: [jobDeviceId] },
      }),
    onSuccess: () => {
      setJobName("");
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const jobActionMutation = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "approve" | "cancel" }) =>
      apiRequest<AutomationJobItem>(`/automation/jobs/${id}/${action}`, {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
      }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const createTenantMutation = useMutation({
    mutationFn: () =>
      apiRequest<Tenant>("/tenants", {
        method: "POST",
        token: accessToken,
        body: { name: newTenantName.trim(), slug: finalizeSlug(newTenantSlug) },
      }),
    onSuccess: () => {
      setNewTenantName("");
      setNewTenantSlug("");
      setSlugEdited(false);
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["tenants"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    // The error is shown next to the form (see the tenants section).
  });

  const createSiteMutation = useMutation({
    mutationFn: () =>
      apiRequest<Site>("/sites", {
        method: "POST",
        token: accessToken,
        tenantId: activeTenantId,
        body: { code: newSiteCode, name: newSiteName, timezone: "UTC" },
      }),
    onSuccess: () => {
      setNewSiteCode("");
      setNewSiteName("");
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["sites"] });
      queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const handleLogout = async () => {
    try {
      await apiRequest("/auth/logout", { method: "POST", token: accessToken });
    } catch {
      // Clear local session regardless of network outcome
    }
    clearSession();
  };

  if (!accessToken || !user) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center bg-slate-950 px-4 text-center text-white">
        <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-600 text-lg font-bold">
          {branding.logo_mark}
        </div>
        <h1 className="text-2xl font-semibold">{branding.console_title}</h1>
        <p className="mt-2 max-w-md text-sm text-slate-400">{branding.tagline}</p>
        <Link
          href="/login"
          className="mt-6 rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500"
        >
          Acceder a la consola
        </Link>
      </main>
    );
  }

  const navItems: Array<{ id: NavSection; label: string; icon: React.ReactNode }> = [
    { id: "dashboard", label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" /> },
    { id: "tenants", label: "Empresas", icon: <Building2 className="h-4 w-4" /> },
    { id: "sites", label: "Sucursales", icon: <MapPin className="h-4 w-4" /> },
    { id: "devices", label: "Dispositivos", icon: <Monitor className="h-4 w-4" /> },
    { id: "monitoring", label: "Monitoreo y Alertas", icon: <Activity className="h-4 w-4" /> },
    { id: "software", label: "Software y Parches", icon: <Package className="h-4 w-4" /> },
    { id: "network", label: "Red", icon: <Network className="h-4 w-4" /> },
    { id: "tickets", label: "Mesa de ayuda", icon: <LifeBuoy className="h-4 w-4" /> },
    { id: "reports", label: "Reportes", icon: <FileBarChart className="h-4 w-4" /> },
    { id: "assets", label: "Activos", icon: <Boxes className="h-4 w-4" /> },
    { id: "remote", label: "Acceso Remoto", icon: <Terminal className="h-4 w-4" /> },
    { id: "automation", label: "Automatización", icon: <Zap className="h-4 w-4" /> },
    { id: "users", label: "Usuarios y RBAC", icon: <Users className="h-4 w-4" /> },
    { id: "audit", label: "Auditoría", icon: <ClipboardList className="h-4 w-4" /> },
  ];

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="hidden w-64 flex-col bg-slate-900 text-slate-100 md:flex">
        <div className="flex items-center gap-3 border-b border-slate-800 px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600 text-xs font-bold">
            {branding.logo_mark}
          </div>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{branding.product_name}</p>
            <p className="truncate text-xs text-slate-400">Core Multi-Tenant</p>
          </div>
        </div>
        <nav className="flex-1 space-y-1 p-3" aria-label="Navegación principal">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setTicketFocus(null);
                setSection(item.id);
                if (item.id === "monitoring") {
                  // These queries live on the page, so opening the section shows fresh data.
                  queryClient.invalidateQueries({ queryKey: ["alerts"] });
                  queryClient.invalidateQueries({ queryKey: ["critical-devices"] });
                }
              }}
              className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${
                section === item.id
                  ? "bg-blue-600 text-white"
                  : "text-slate-300 hover:bg-slate-800 hover:text-white"
              }`}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="border-t border-slate-800 p-4 text-xs text-slate-400">
          <p className="truncate font-medium text-slate-200">{user.full_name}</p>
          <p className="truncate">{user.email}</p>
          <Button
            variant="ghost"
            onClick={handleLogout}
            className="mt-3 w-full justify-start text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <LogOut className="h-4 w-4" /> Cerrar sesión
          </Button>
        </div>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-3">
          <div className="flex items-center gap-3">
            <label htmlFor="tenant-selector" className="text-xs font-medium text-slate-500">
              Empresa activa (Tenant):
            </label>
            <select
              id="tenant-selector"
              value={activeTenantId ?? ""}
              onChange={(e) => setActiveTenantId(e.target.value || null)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
            >
              <option value="">Vista Plataforma (Global)</option>
              {(tenantsQuery.data?.items ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.slug})
                </option>
              ))}
            </select>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <Shield className="h-4 w-4 text-emerald-600" />
            <span className="text-slate-600">
              MFA: {user.is_mfa_enabled ? "Activo" : user.mfa_required ? "Requerido" : "Opcional"}
            </span>
          </div>
        </header>

        <main className="flex-1 space-y-6 p-6">
          {formError && (
            <div
              ref={formErrorRef}
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700"
            >
              {formError}
            </div>
          )}

          {section === "dashboard" && (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Card title="Empresas">
                <p className="text-3xl font-bold text-slate-900">
                  {tenantsQuery.data?.meta.total_items ?? 0}
                </p>
              </Card>
              <Card title="Sucursales (Tenant activo)">
                <p className="text-3xl font-bold text-slate-900">
                  {sitesQuery.data?.meta.total_items ?? 0}
                </p>
              </Card>
              <Card title="Usuarios">
                <p className="text-3xl font-bold text-slate-900">
                  {usersQuery.data?.meta.total_items ?? 0}
                </p>
              </Card>
              <Card title="Eventos de Auditoría">
                <p className="text-3xl font-bold text-slate-900">
                  {auditQuery.data?.meta.total_items ?? 0}
                </p>
              </Card>
            </div>
          )}

          {section === "tenants" && (
            <Card title="Empresas (Tenants)" description="Administración multiempresa con aislamiento backend + RLS">
              {hasPermission("tenants:create") && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    createTenantMutation.mutate();
                  }}
                  className="mb-5 space-y-2"
                >
                  <div className="grid gap-3 sm:grid-cols-3">
                    <Input
                      aria-label="Nombre de la empresa"
                      placeholder="Nombre empresa (ej. ACME Corp)"
                      value={newTenantName}
                      onChange={(e) => {
                        setNewTenantName(e.target.value);
                        if (!slugEdited) setNewTenantSlug(finalizeSlug(e.target.value));
                      }}
                      required
                    />
                    <Input
                      aria-label="Slug de la empresa"
                      aria-describedby="tenant-slug-help"
                      placeholder="Slug (ej. acme-corp)"
                      value={newTenantSlug}
                      onChange={(e) => {
                        setSlugEdited(true);
                        setNewTenantSlug(toSlugInput(e.target.value));
                      }}
                      onBlur={() => setNewTenantSlug((s) => finalizeSlug(s))}
                      pattern={SLUG_PATTERN}
                      title="Solo minúsculas, números y guiones (ej. acme-corp)"
                      minLength={2}
                      maxLength={63}
                      required
                    />
                    <Button type="submit" disabled={createTenantMutation.isPending}>
                      {createTenantMutation.isPending ? "Creando..." : "Crear empresa"}
                    </Button>
                  </div>
                  <p id="tenant-slug-help" className="text-xs text-slate-500">
                    El slug identifica a la empresa en URLs: solo minúsculas, números y guiones. Se
                    genera a partir del nombre.
                  </p>
                  {createTenantMutation.error && (
                    <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
                      No se pudo crear la empresa: {createTenantMutation.error.message}
                    </p>
                  )}
                </form>
              )}
              <AsyncState
                loading={tenantsQuery.isLoading}
                error={tenantsQuery.error}
                empty={(tenantsQuery.data?.items.length ?? 0) === 0}
              >
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-2">Nombre</th>
                        <th className="py-2">Slug</th>
                        <th className="py-2">Estado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(tenantsQuery.data?.items ?? []).map((t) => (
                        <tr key={t.id}>
                          <td className="py-2.5 font-medium text-slate-900">{t.name}</td>
                          <td className="py-2.5 font-mono text-xs text-slate-600">{t.slug}</td>
                          <td className="py-2.5">
                            <StatusBadge status={t.status} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </AsyncState>
            </Card>
          )}

          {section === "sites" && (
            <Card title="Sucursales" description="Seleccione un tenant en la barra superior para administrar sus sucursales">
              {!activeTenantId ? (
                <p className="text-sm text-slate-500">
                  Seleccione una empresa en el selector superior para ver o crear sucursales.
                </p>
              ) : (
                <>
                  {hasPermission("sites:create") && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        createSiteMutation.mutate();
                      }}
                      className="mb-5 grid gap-3 sm:grid-cols-3"
                    >
                      <Input
                        placeholder="Código (ej. HQ-01)"
                        value={newSiteCode}
                        onChange={(e) => setNewSiteCode(e.target.value)}
                        required
                      />
                      <Input
                        placeholder="Nombre sucursal"
                        value={newSiteName}
                        onChange={(e) => setNewSiteName(e.target.value)}
                        required
                      />
                      <Button type="submit" disabled={createSiteMutation.isPending}>
                        Crear sucursal
                      </Button>
                    </form>
                  )}
                  <AsyncState
                    loading={sitesQuery.isLoading}
                    error={sitesQuery.error}
                    empty={(sitesQuery.data?.items.length ?? 0) === 0}
                  >
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                        <tr>
                          <th className="py-2">Código</th>
                          <th className="py-2">Nombre</th>
                          <th className="py-2">Zona horaria</th>
                          <th className="py-2">Estado</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(sitesQuery.data?.items ?? []).map((s) => (
                          <tr key={s.id}>
                            <td className="py-2.5 font-mono text-xs">{s.code}</td>
                            <td className="py-2.5 font-medium">{s.name}</td>
                            <td className="py-2.5 text-slate-600">{s.timezone}</td>
                            <td className="py-2.5">
                              <StatusBadge status={s.status} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </AsyncState>
                </>
              )}
            </Card>
          )}

          {section === "users" && (
            <Card title="Usuarios y Roles (RBAC)">
              <AsyncState
                loading={usersQuery.isLoading}
                error={usersQuery.error}
                empty={(usersQuery.data?.items.length ?? 0) === 0}
              >
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2">Nombre</th>
                      <th className="py-2">Correo</th>
                      <th className="py-2">Roles</th>
                      <th className="py-2">MFA</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(usersQuery.data?.items ?? []).map((u) => (
                      <tr key={u.id}>
                        <td className="py-2.5 font-medium">{u.full_name}</td>
                        <td className="py-2.5 text-slate-600">{u.email}</td>
                        <td className="py-2.5 text-xs">
                          {u.memberships.map((m) => m.role_name).join(", ")}
                        </td>
                        <td className="py-2.5">
                          <StatusBadge status={u.is_mfa_enabled ? "active" : "pending"} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </AsyncState>
            </Card>
          )}

          {section === "devices" && (
            <Card
              title="Dispositivos (Endpoint Agent)"
              description="Enrolamiento criptográfico Ed25519, estado online/offline y revocación"
            >
              {!activeTenantId ? (
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para administrar dispositivos y tokens de enrolamiento.
                </p>
              ) : (
                <div className="space-y-4">
                  {hasPermission("devices:enroll") && (
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                      <p className="text-xs font-semibold uppercase text-slate-500">
                        Generar token de enrolamiento (24h, hasta 10 equipos)
                      </p>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <Input
                          placeholder="Etiqueta (ej. Oficina Central Windows)"
                          value={newTokenName}
                          onChange={(e) => setNewTokenName(e.target.value)}
                          className="max-w-xs"
                        />
                        <select
                          aria-label="Sucursal del token"
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={newTokenSiteId}
                          onChange={(e) => setNewTokenSiteId(e.target.value)}
                        >
                          <option value="">Sin sucursal</option>
                          {(sitesQuery.data?.items ?? []).map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name}
                            </option>
                          ))}
                        </select>
                        <Button
                          onClick={() => createEnrollmentTokenMutation.mutate()}
                          disabled={createEnrollmentTokenMutation.isPending}
                        >
                          Generar token
                        </Button>
                      </div>
                      {createdToken && (
                        <div className="mt-3 rounded border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
                          <p className="font-semibold">Token generado (se muestra una sola vez):</p>
                          <p className="mt-1 break-all font-mono">{createdToken}</p>
                        </div>
                      )}
                    </div>
                  )}

                  <AsyncState
                    loading={devicesQuery.isLoading}
                    error={devicesQuery.error}
                    empty={(devicesQuery.data?.items.length ?? 0) === 0}
                  >
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Hostname</th>
                            <th className="py-2">SO / Agente</th>
                            <th className="py-2">Sucursal</th>
                            <th className="py-2">Estado</th>
                            <th className="py-2">Último Heartbeat</th>
                            <th className="py-2">Acciones</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(devicesQuery.data?.items ?? []).map((d) => (
                            <tr key={d.id}>
                              <td className="py-2.5 font-medium">{d.hostname}</td>
                              <td className="py-2.5 text-xs text-slate-600">
                                {d.os_family} ({d.arch}) · v{d.agent_version}
                              </td>
                              <td className="py-2.5">
                                {hasPermission("devices:update") && d.status !== "revoked" ? (
                                  <select
                                    aria-label={`Sucursal de ${d.hostname}`}
                                    className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                                    value={d.site_id ?? ""}
                                    disabled={updateDeviceSiteMutation.isPending}
                                    onChange={(e) =>
                                      updateDeviceSiteMutation.mutate({ deviceId: d.id, siteId: e.target.value })
                                    }
                                  >
                                    <option value="">Sin sucursal</option>
                                    {(sitesQuery.data?.items ?? []).map((s) => (
                                      <option key={s.id} value={s.id}>
                                        {s.name}
                                      </option>
                                    ))}
                                  </select>
                                ) : (
                                  <span className="text-xs text-slate-600">
                                    {(sitesQuery.data?.items ?? []).find((s) => s.id === d.site_id)?.name ?? "—"}
                                  </span>
                                )}
                              </td>
                              <td className="py-2.5">
                                <StatusBadge
                                  status={
                                    d.status === "online"
                                      ? "active"
                                      : d.status === "revoked"
                                        ? "denied"
                                        : "pending"
                                  }
                                />
                              </td>
                              <td className="py-2.5 font-mono text-xs text-slate-600">
                                {d.last_seen_at ?? "—"}
                              </td>
                              <td className="py-2.5">
                                {hasPermission("devices:revoke") && d.status !== "revoked" && (
                                  <Button
                                    variant="secondary"
                                    onClick={() => revokeDeviceMutation.mutate(d.id)}
                                    disabled={revokeDeviceMutation.isPending}
                                  >
                                    Revocar
                                  </Button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </AsyncState>
                </div>
              )}
            </Card>
          )}

          {section === "monitoring" && (
            <div className="space-y-6">
              <Card
                title="Equipos con Recursos Críticos"
                description="Detección automática de CPU/RAM/Disco sobre umbral (agente nativo o Zabbix Agent 2)"
              >
                {!activeTenantId ? (
                  <p className="text-sm text-slate-600">
                    Selecciona una empresa activa en la barra superior para consultar monitoreo y alertas.
                  </p>
                ) : (
                  <AsyncState
                    loading={criticalDevicesQuery.isLoading}
                    error={criticalDevicesQuery.error}
                    empty={(criticalDevicesQuery.data?.length ?? 0) === 0}
                  >
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Hostname</th>
                            <th className="py-2">CPU</th>
                            <th className="py-2">RAM</th>
                            <th className="py-2">Disco</th>
                            <th className="py-2">Alertas Abiertas</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(criticalDevicesQuery.data ?? []).map((c) => (
                            <tr key={c.device_id}>
                              <td className="py-2.5 font-medium">{c.hostname}</td>
                              <td className="py-2.5 font-mono text-xs">{c.cpu_percent.toFixed(1)}%</td>
                              <td className="py-2.5 font-mono text-xs">{c.ram_percent.toFixed(1)}%</td>
                              <td className="py-2.5 font-mono text-xs">{c.disk_percent.toFixed(1)}%</td>
                              <td className="py-2.5 font-semibold text-rose-600">{c.open_alerts_count}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </AsyncState>
                )}
              </Card>

              <Card title="Alertas de Monitoreo" description="Aisladas por tenant con reconocimiento y resolución auditados">
                {!activeTenantId ? (
                  <p className="text-sm text-slate-600">Selecciona una empresa activa para ver sus alertas.</p>
                ) : (
                  <AsyncState
                    loading={alertsQuery.isLoading}
                    error={alertsQuery.error}
                    empty={(alertsQuery.data?.items.length ?? 0) === 0}
                  >
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Alerta</th>
                            <th className="py-2">Severidad</th>
                            <th className="py-2">Estado</th>
                            <th className="py-2">Acciones</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(alertsQuery.data?.items ?? []).map((a) => (
                            <tr key={a.id}>
                              <td className="py-2.5">
                                <p className="font-medium">{a.title}</p>
                                <p className="text-xs text-slate-500">{a.message}</p>
                              </td>
                              <td className="py-2.5">
                                <StatusBadge status={a.severity === "critical" ? "denied" : "pending"} />
                              </td>
                              <td className="py-2.5">
                                <StatusBadge
                                  status={
                                    a.status === "resolved"
                                      ? "active"
                                      : a.status === "acknowledged"
                                        ? "pending"
                                        : "denied"
                                  }
                                />
                              </td>
                              <td className="py-2.5">
                                <div className="flex flex-wrap gap-2">
                                  {hasPermission("tickets:write") && a.status !== "resolved" && (
                                    <Button
                                      variant="secondary"
                                      disabled={alertTicketMutation.isPending}
                                      onClick={() => alertTicketMutation.mutate(a.id)}
                                    >
                                      Crear ticket
                                    </Button>
                                  )}
                                  {hasPermission("alerts:manage") && a.status !== "resolved" && (
                                    <div className="flex gap-2">
                                      {a.status === "open" && (
                                        <Button
                                          variant="secondary"
                                          onClick={() =>
                                            alertActionMutation.mutate({ id: a.id, action: "acknowledge" })
                                          }
                                        >
                                          Reconocer
                                        </Button>
                                      )}
                                      <Button
                                        onClick={() =>
                                          alertActionMutation.mutate({ id: a.id, action: "resolve" })
                                        }
                                      >
                                        Resolver
                                      </Button>
                                    </div>
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </AsyncState>
                )}
              </Card>
            </div>
          )}

          {section === "software" &&
            (!activeTenantId ? (
              <Card title="Software y Parches">
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para consultar software y parches.
                </p>
              </Card>
            ) : !hasPermission("monitoring:read") && !hasPermission("automation:read") ? (
              <Card title="Software y Parches">
                <p className="text-sm text-slate-600">No tienes permiso para consultar el inventario.</p>
              </Card>
            ) : (
              <div key={activeTenantId} className="space-y-6">
                {hasPermission("monitoring:read") && (
                  <PatchCompliancePanel accessToken={accessToken} tenantId={activeTenantId} />
                )}
                {hasPermission("automation:read") && (
                  <SoftwareDeploymentsPanel
                    accessToken={accessToken}
                    tenantId={activeTenantId}
                    currentUserId={user?.id ?? null}
                    canWrite={hasPermission("automation:write")}
                    canApprove={hasPermission("automation:approve")}
                  />
                )}
                {hasPermission("automation:read") && (
                  <PatchDeploymentsPanel
                    accessToken={accessToken}
                    tenantId={activeTenantId}
                    currentUserId={user?.id ?? null}
                    canWrite={hasPermission("automation:write")}
                    canApprove={hasPermission("automation:approve")}
                  />
                )}
                {hasPermission("monitoring:read") && (
                  <DeviceSoftwarePanel accessToken={accessToken} tenantId={activeTenantId} />
                )}
              </div>
            ))}

          {section === "network" &&
            (!activeTenantId ? (
              <Card title="Red">
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para consultar sus equipos de red.
                </p>
              </Card>
            ) : !hasPermission("network:read") ? (
              <Card title="Red">
                <p className="text-sm text-slate-600">No tienes permiso para consultar el monitoreo de red.</p>
              </Card>
            ) : (
              <NetworkPanel
                key={activeTenantId}
                accessToken={accessToken}
                tenantId={activeTenantId}
                canWrite={hasPermission("network:write")}
              />
            ))}

          {section === "tickets" &&
            (!activeTenantId ? (
              <Card title="Mesa de ayuda">
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para gestionar sus tickets.
                </p>
              </Card>
            ) : !hasPermission("tickets:read") ? (
              <Card title="Mesa de ayuda">
                <p className="text-sm text-slate-600">No tienes permiso para consultar los tickets.</p>
              </Card>
            ) : (
              <TicketsPanel
                key={activeTenantId}
                accessToken={accessToken}
                tenantId={activeTenantId}
                canWrite={hasPermission("tickets:write")}
                canManage={hasPermission("tickets:manage")}
                focusTicketId={ticketFocus}
              />
            ))}

          {section === "reports" &&
            (!activeTenantId ? (
              <Card title="Reportes">
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para generar sus reportes.
                </p>
              </Card>
            ) : !hasPermission("reports:read") ? (
              <Card title="Reportes">
                <p className="text-sm text-slate-600">No tienes permiso para consultar reportes.</p>
              </Card>
            ) : (
              <ReportsPanel
                key={activeTenantId}
                accessToken={accessToken}
                tenantId={activeTenantId}
                hasPermission={hasPermission}
              />
            ))}

          {section === "assets" &&
            (!activeTenantId ? (
              <Card title="Activos">
                <p className="text-sm text-slate-600">
                  Selecciona una empresa activa en la barra superior para gestionar sus activos.
                </p>
              </Card>
            ) : !hasPermission("assets:read") ? (
              <Card title="Activos">
                <p className="text-sm text-slate-600">No tienes permiso para consultar activos.</p>
              </Card>
            ) : (
              <AssetsPanel
                key={activeTenantId}
                accessToken={accessToken}
                tenantId={activeTenantId}
                canWrite={hasPermission("assets:write")}
                canManage={hasPermission("assets:manage")}
              />
            ))}

          {section === "remote" && (
            <div className="space-y-6">
              <Card
                title="Acceso Remoto Seguro (MeshCentral)"
                description="Sesiones detrás de NAT con consentimiento, políticas por tenant y auditoría completa"
              >
                {!activeTenantId ? (
                  <p className="text-sm text-slate-600">
                    Selecciona una empresa activa en la barra superior para gestionar sesiones remotas.
                  </p>
                ) : (
                  <div className="space-y-5">
                    {remotePolicyQuery.data && hasPermission("remote:policy_write") && (
                      <div className="flex flex-wrap items-center gap-4 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                        <span className="font-semibold uppercase text-slate-600">Política del Tenant:</span>
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={remotePolicyQuery.data.require_user_consent}
                            onChange={(e) =>
                              updateRemotePolicyMutation.mutate({
                                require_user_consent: e.target.checked,
                              })
                            }
                          />
                          Exigir consentimiento en acceso atendido
                        </label>
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={remotePolicyQuery.data.allow_unattended_access}
                            onChange={(e) =>
                              updateRemotePolicyMutation.mutate({
                                allow_unattended_access: e.target.checked,
                              })
                            }
                          />
                          Permitir acceso desatendido
                        </label>
                      </div>
                    )}

                    {hasPermission("remote:connect") && (
                      <div className="grid gap-3 rounded-lg border border-slate-200 p-4 md:grid-cols-5">
                        <select
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={remoteDeviceId}
                          onChange={(e) => setRemoteDeviceId(e.target.value)}
                        >
                          <option value="">Seleccionar dispositivo...</option>
                          {(devicesQuery.data?.items ?? [])
                            .filter((d) => d.status !== "revoked")
                            .map((d) => (
                              <option key={d.id} value={d.id}>
                                {d.hostname} ({d.status})
                              </option>
                            ))}
                        </select>
                        <select
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={remoteMode}
                          onChange={(e) => setRemoteMode(e.target.value as "desktop" | "terminal" | "files")}
                        >
                          <option value="desktop">Escritorio remoto</option>
                          <option value="terminal">Terminal remota</option>
                          <option value="files">Transferencia de archivos</option>
                        </select>
                        <select
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={remoteAccessType}
                          onChange={(e) => setRemoteAccessType(e.target.value as "attended" | "unattended")}
                        >
                          <option value="attended">Atendido (con consentimiento)</option>
                          <option value="unattended">Desatendido (según política)</option>
                        </select>
                        <Input
                          placeholder="Motivo del soporte (obligatorio)"
                          value={remoteReason}
                          onChange={(e) => setRemoteReason(e.target.value)}
                        />
                        <Button
                          onClick={() => createRemoteSessionMutation.mutate()}
                          disabled={!remoteDeviceId || remoteReason.trim().length < 3 || createRemoteSessionMutation.isPending}
                        >
                          Iniciar sesión
                        </Button>
                      </div>
                    )}

                    <AsyncState
                      loading={remoteSessionsQuery.isLoading}
                      error={remoteSessionsQuery.error}
                      empty={(remoteSessionsQuery.data?.items.length ?? 0) === 0}
                    >
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-sm">
                          <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                            <tr>
                              <th className="py-2">Modo / Tipo</th>
                              <th className="py-2">Motivo</th>
                              <th className="py-2">Estado</th>
                              <th className="py-2">Acciones</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {(remoteSessionsQuery.data?.items ?? []).map((s) => (
                              <tr key={s.id}>
                                <td className="py-2.5 text-xs font-medium">
                                  {s.mode} · {s.access_type}
                                </td>
                                <td className="py-2.5 text-slate-600">{s.reason}</td>
                                <td className="py-2.5">
                                  <StatusBadge
                                    status={
                                      s.status === "active"
                                        ? "active"
                                        : s.status === "awaiting_consent"
                                          ? "pending"
                                          : "denied"
                                    }
                                  />
                                </td>
                                <td className="py-2.5">
                                  <div className="flex flex-wrap gap-2">
                                    {s.status === "awaiting_consent" && (
                                      <span className="self-center text-xs text-slate-500">
                                        Esperando al usuario del equipo
                                      </span>
                                    )}
                                    {s.status === "active" && s.launch_url && (
                                      <a
                                        href={s.launch_url}
                                        target="_blank"
                                        rel="noreferrer"
                                        className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
                                      >
                                        Abrir MeshCentral
                                      </a>
                                    )}
                                    {(s.status === "active" || s.status === "awaiting_consent") && (
                                      <Button
                                        variant="secondary"
                                        onClick={() =>
                                          remoteSessionActionMutation.mutate({
                                            id: s.id,
                                            action: "revoke",
                                          })
                                        }
                                      >
                                        Revocar
                                      </Button>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </AsyncState>
                  </div>
                )}
              </Card>
            </div>
          )}

          {section === "automation" && (
            <div className="space-y-6">
              <Card
                title="Automation Engine — Biblioteca de Scripts (PowerShell 7)"
                description="Scripts verificados con SHA-256, niveles de riesgo y aprobaciones obligatorias"
              >
                {!activeTenantId ? (
                  <p className="text-sm text-slate-600">
                    Selecciona una empresa activa en la barra superior para gestionar automatizaciones.
                  </p>
                ) : (
                  <div className="space-y-4">
                    {hasPermission("automation:write") && (
                      <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
                        <div className="grid gap-3 md:grid-cols-3">
                          <Input
                            placeholder="Nombre del script (ej. Limpiar Temp)"
                            value={scriptName}
                            onChange={(e) => setScriptName(e.target.value)}
                          />
                          <select
                            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                            value={scriptRisk}
                            onChange={(e) =>
                              setScriptRisk(e.target.value as "low" | "medium" | "high" | "critical")
                            }
                          >
                            <option value="low">Riesgo Bajo</option>
                            <option value="medium">Riesgo Medio</option>
                            <option value="high">Riesgo Alto (requiere aprobación)</option>
                            <option value="critical">Riesgo Crítico (requiere aprobación)</option>
                          </select>
                          <Button
                            onClick={() => createScriptMutation.mutate()}
                            disabled={scriptName.trim().length < 2 || createScriptMutation.isPending}
                          >
                            Guardar script
                          </Button>
                        </div>
                        <textarea
                          className="w-full rounded-lg border border-slate-300 bg-white p-2 font-mono text-xs"
                          rows={3}
                          value={scriptBody}
                          onChange={(e) => setScriptBody(e.target.value)}
                        />
                      </div>
                    )}

                    <AsyncState
                      loading={scriptsQuery.isLoading}
                      error={scriptsQuery.error}
                      empty={(scriptsQuery.data?.items.length ?? 0) === 0}
                    >
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Script</th>
                            <th className="py-2">Riesgo</th>
                            <th className="py-2">SHA-256</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(scriptsQuery.data?.items ?? []).map((sc) => (
                            <tr key={sc.id}>
                              <td className="py-2.5 font-medium">{sc.name}</td>
                              <td className="py-2.5 text-xs uppercase">{sc.risk_level}</td>
                              <td className="py-2.5 font-mono text-xs text-slate-500">
                                {sc.sha256_hash.slice(0, 16)}…
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </AsyncState>
                  </div>
                )}
              </Card>

              <Card title="Despacho de Tareas y Aprobaciones" description="Ejecución controlada, concurrencia y auditoría">
                {!activeTenantId ? (
                  <p className="text-sm text-slate-600">Selecciona una empresa activa para ver o despachar tareas.</p>
                ) : (
                  <div className="space-y-4">
                    {hasPermission("automation:write") && (
                      <div className="grid gap-3 rounded-lg border border-slate-200 p-4 md:grid-cols-4">
                        <select
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={jobScriptId}
                          onChange={(e) => setJobScriptId(e.target.value)}
                        >
                          <option value="">Seleccionar script...</option>
                          {(scriptsQuery.data?.items ?? []).map((sc) => (
                            <option key={sc.id} value={sc.id}>
                              {sc.name} ({sc.risk_level})
                            </option>
                          ))}
                        </select>
                        <select
                          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                          value={jobDeviceId}
                          onChange={(e) => setJobDeviceId(e.target.value)}
                        >
                          <option value="">Seleccionar dispositivo...</option>
                          {(devicesQuery.data?.items ?? [])
                            .filter((d) => d.status !== "revoked")
                            .map((d) => (
                              <option key={d.id} value={d.id}>
                                {d.hostname}
                              </option>
                            ))}
                        </select>
                        <Input
                          placeholder="Nombre de la ejecución"
                          value={jobName}
                          onChange={(e) => setJobName(e.target.value)}
                        />
                        <Button
                          onClick={() => createJobMutation.mutate()}
                          disabled={!jobScriptId || !jobDeviceId || jobName.trim().length < 2}
                        >
                          Despachar tarea
                        </Button>
                      </div>
                    )}

                    <AsyncState
                      loading={jobsQuery.isLoading}
                      error={jobsQuery.error}
                      empty={(jobsQuery.data?.items.length ?? 0) === 0}
                    >
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Tarea</th>
                            <th className="py-2">Estado</th>
                            <th className="py-2">Acciones</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(jobsQuery.data?.items ?? []).map((j) => (
                            <tr key={j.id}>
                              <td className="py-2.5 font-medium">{j.name}</td>
                              <td className="py-2.5">
                                <StatusBadge
                                  status={
                                    j.status === "completed"
                                      ? "active"
                                      : j.status === "awaiting_approval" || j.status === "queued"
                                        ? "pending"
                                        : "denied"
                                  }
                                />
                              </td>
                              <td className="py-2.5">
                                <div className="flex gap-2">
                                  {j.status === "awaiting_approval" &&
                                    hasPermission("automation:approve") &&
                                    j.created_by_user_id !== user?.id && (
                                    <Button
                                      onClick={() => jobActionMutation.mutate({ id: j.id, action: "approve" })}
                                    >
                                      Aprobar
                                    </Button>
                                  )}
                                  {(j.status === "awaiting_approval" || j.status === "queued" || j.status === "scheduled") &&
                                    hasPermission("automation:write") && (
                                      <Button
                                        variant="secondary"
                                        onClick={() => jobActionMutation.mutate({ id: j.id, action: "cancel" })}
                                      >
                                        Cancelar
                                      </Button>
                                    )}
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </AsyncState>
                  </div>
                )}
              </Card>
              {activeTenantId && hasPermission("automation:read") && (
                <AnsiblePanel
                  accessToken={accessToken}
                  tenantId={activeTenantId}
                  currentUserId={user?.id ?? null}
                  canWrite={hasPermission("automation:write")}
                  canApprove={hasPermission("automation:approve")}
                />
              )}
            </div>
          )}

          {section === "audit" && (
            <Card title="Auditoría Inmutable" description="Registro cronológico append-only de operaciones">
              <AsyncState
                loading={auditQuery.isLoading}
                error={auditQuery.error}
                empty={(auditQuery.data?.items.length ?? 0) === 0}
              >
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-2">Fecha (UTC)</th>
                        <th className="py-2">Acción</th>
                        <th className="py-2">Recurso</th>
                        <th className="py-2">Resultado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(auditQuery.data?.items ?? []).map((a) => (
                        <tr key={a.id}>
                          <td className="py-2.5 font-mono text-xs text-slate-600">{a.created_at}</td>
                          <td className="py-2.5 font-medium">{a.action}</td>
                          <td className="py-2.5 text-slate-600">{a.resource_type}</td>
                          <td className="py-2.5">
                            <StatusBadge status={a.outcome} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </AsyncState>
            </Card>
          )}
        </main>
      </div>
    </div>
  );
}
