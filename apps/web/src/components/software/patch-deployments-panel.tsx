"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  DeviceItem,
  MaintenanceWindowItem,
  PaginatedResponse,
  PatchDeploymentDetail,
  PatchDeploymentItem,
  RebootPolicy,
  Site,
} from "@/lib/types";
import { AsyncState, Button, Card, Input } from "@/components/ui/primitives";

// Same allow-list as the API and the agent: no drivers or feature upgrades.
const CLASSIFICATIONS: { value: string; label: string }[] = [
  { value: "Critical Updates", label: "Críticas" },
  { value: "Security Updates", label: "Seguridad" },
  { value: "Definition Updates", label: "Definiciones (antivirus)" },
  { value: "Update Rollups", label: "Paquetes acumulativos" },
  { value: "Updates", label: "Actualizaciones" },
];

const DAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];

const JOB_STATUS_LABEL: Record<string, string> = {
  awaiting_approval: "Pendiente de aprobación",
  queued: "Aprobado · espera la ventana",
  running: "En curso",
  completed: "Completado",
  completed_with_errors: "Completado con errores",
  canceled: "Cancelado",
};

const TARGET_STATE: Record<string, { label: string; tone: string }> = {
  pending: { label: "Pendiente", tone: "bg-slate-100 text-slate-700" },
  running: { label: "Instalando", tone: "bg-sky-50 text-sky-700" },
  verified: { label: "Instalado", tone: "bg-emerald-50 text-emerald-700" },
  reboot_pending: { label: "Falta reiniciar", tone: "bg-amber-50 text-amber-800" },
  not_applicable: { label: "No aplicaba", tone: "bg-slate-100 text-slate-700" },
  failed: { label: "Falló", tone: "bg-red-50 text-red-700" },
  canceled: { label: "Cancelado", tone: "bg-slate-100 text-slate-500" },
};

function StateBadge({ state }: { state: string }) {
  const s = TARGET_STATE[state] ?? { label: state, tone: "bg-slate-100 text-slate-700" };
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${s.tone}`}>{s.label}</span>;
}

function describeWindow(w: MaintenanceWindowItem): string {
  const days = w.days_of_week.map((d) => DAYS[d]).join(", ");
  const hours = Math.floor(w.duration_minutes / 60);
  const minutes = w.duration_minutes % 60;
  const duration = minutes ? `${hours} h ${minutes} min` : `${hours} h`;
  return `${days} · ${w.start_time.slice(0, 5)} · ${duration} · ${w.timezone}`;
}

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function PatchDeploymentsPanel({
  accessToken,
  tenantId,
  currentUserId,
  canWrite,
  canApprove,
}: {
  accessToken: string | null;
  tenantId: string;
  currentUserId: string | null;
  canWrite: boolean;
  canApprove: boolean;
}) {
  const queryClient = useQueryClient();
  const opts = { token: accessToken, tenantId };

  // Maintenance window form
  const [winName, setWinName] = useState("");
  const [winTz, setWinTz] = useState(browserTimezone);
  const [winDays, setWinDays] = useState<number[]>([5]);
  const [winStart, setWinStart] = useState("22:00");
  const [winHours, setWinHours] = useState(4);
  const [winError, setWinError] = useState<string | null>(null);

  // Deployment form
  const [name, setName] = useState("");
  const [kbText, setKbText] = useState("");
  const [classes, setClasses] = useState<string[]>(["Security Updates", "Critical Updates"]);
  const [targetMode, setTargetMode] = useState<"site" | "devices">("site");
  const [siteId, setSiteId] = useState("");
  const [targets, setTargets] = useState<string[]>([]);
  const [windowId, setWindowId] = useState("");
  const [reboot, setReboot] = useState<RebootPolicy>("never");
  const [deployError, setDeployError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const windowsQuery = useQuery({
    queryKey: ["maintenance-windows", accessToken, tenantId],
    queryFn: () => apiRequest<MaintenanceWindowItem[]>("/software/maintenance-windows", opts),
    enabled: Boolean(accessToken),
    refetchInterval: 60000,
  });
  const sitesQuery = useQuery({
    queryKey: ["sites-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(accessToken),
  });
  const devicesQuery = useQuery({
    queryKey: ["devices-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", opts),
    enabled: Boolean(accessToken),
  });
  const deploymentsQuery = useQuery({
    queryKey: ["patch-deployments", accessToken, tenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<PatchDeploymentItem>>("/software/patch-deployments?page_size=50", opts),
    enabled: Boolean(accessToken),
    refetchInterval: 15000,
  });
  const detailQuery = useQuery({
    queryKey: ["patch-deployment", accessToken, tenantId, openId],
    queryFn: () => apiRequest<PatchDeploymentDetail>(`/software/patch-deployments/${openId}`, opts),
    enabled: Boolean(accessToken) && Boolean(openId),
    refetchInterval: 15000,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["patch-deployments"] });
    queryClient.invalidateQueries({ queryKey: ["patch-deployment"] });
    queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
  };

  const createWindow = useMutation({
    mutationFn: () =>
      apiRequest<MaintenanceWindowItem>("/software/maintenance-windows", {
        ...opts,
        method: "POST",
        body: {
          name: winName.trim(),
          timezone: winTz.trim(),
          days_of_week: winDays,
          start_time: winStart,
          duration_minutes: Math.round(winHours * 60),
        },
      }),
    onSuccess: () => {
      setWinName("");
      setWinError(null);
      queryClient.invalidateQueries({ queryKey: ["maintenance-windows"] });
    },
    onError: (err: Error) => setWinError(err.message),
  });

  const createDeployment = useMutation({
    mutationFn: () => {
      const kbs = kbText
        .split(/[\s,;]+/)
        .map((k) => k.trim())
        .filter(Boolean)
        .map((k) => (/^\d+$/.test(k) ? `KB${k}` : k.toUpperCase()));
      return apiRequest<PatchDeploymentItem>("/software/patch-deployments", {
        ...opts,
        method: "POST",
        body: {
          name: name.trim(),
          kbs,
          classifications: classes,
          ...(targetMode === "site" ? { site_id: siteId } : { device_ids: targets }),
          maintenance_window_id: windowId || null,
          reboot_policy: windowId ? reboot : "never",
        },
      });
    },
    onSuccess: (dep) => {
      setName("");
      setKbText("");
      setTargets([]);
      setDeployError(null);
      setOpenId(dep.id);
      refresh();
    },
    onError: (err: Error) => setDeployError(err.message),
  });

  const jobAction = useMutation({
    mutationFn: ({ jobId, action }: { jobId: string; action: "approve" | "cancel" }) =>
      apiRequest(`/automation/jobs/${jobId}/${action}`, { ...opts, method: "POST" }),
    onSuccess: () => {
      setActionError(null);
      refresh();
    },
    onError: (err: Error) => setActionError(err.message),
  });

  const windows = windowsQuery.data ?? [];
  const sites = sitesQuery.data?.items ?? [];
  const windowsDevices = (devicesQuery.data?.items ?? []).filter(
    (d) => d.os_family === "windows" && d.status !== "revoked"
  );
  const deployments = deploymentsQuery.data?.items ?? [];

  const toggle = <T,>(list: T[], value: T) =>
    list.includes(value) ? list.filter((x) => x !== value) : [...list, value];

  const canSubmit =
    name.trim().length >= 2 &&
    (kbText.trim() !== "" || classes.length > 0) &&
    (targetMode === "site" ? Boolean(siteId) : targets.length > 0);

  return (
    <div className="space-y-6">
      <Card
        title="Ventanas de mantenimiento"
        description="Los parches solo se instalan, y los equipos solo se reinician, dentro de una ventana."
      >
        {canWrite && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createWindow.mutate();
            }}
            className="mb-4 space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-4">
              <Input
                aria-label="Nombre de la ventana"
                placeholder="Nombre (ej. Sábado noche)"
                value={winName}
                onChange={(e) => setWinName(e.target.value)}
                minLength={2}
                required
              />
              <Input
                aria-label="Zona horaria"
                placeholder="Zona horaria (ej. America/Lima)"
                value={winTz}
                onChange={(e) => setWinTz(e.target.value)}
                required
              />
              <Input
                aria-label="Hora de inicio"
                type="time"
                value={winStart}
                onChange={(e) => setWinStart(e.target.value)}
                required
              />
              <Input
                aria-label="Duración en horas"
                type="number"
                min={0.5}
                max={12}
                step={0.5}
                value={winHours}
                onChange={(e) => setWinHours(Number(e.target.value))}
                required
              />
            </div>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              {DAYS.map((label, i) => (
                <label key={label} className="flex items-center gap-1">
                  <input type="checkbox" checked={winDays.includes(i)} onChange={() => setWinDays(toggle(winDays, i))} />
                  {label}
                </label>
              ))}
              <Button type="submit" disabled={createWindow.isPending || winDays.length === 0}>
                Crear ventana
              </Button>
            </div>
            <p className="text-xs text-slate-500">
              Hora de inicio y duración (0,5 a 12 h) en la zona horaria de los equipos.
            </p>
            {winError && (
              <p role="alert" className="text-sm text-red-700">
                {winError}
              </p>
            )}
          </form>
        )}
        <AsyncState
          loading={windowsQuery.isLoading}
          error={windowsQuery.error}
          empty={windows.length === 0}
          emptyLabel="No hay ventanas de mantenimiento."
        >
          <ul className="divide-y divide-slate-100 text-sm">
            {windows.map((w) => (
              <li key={w.id} className="flex items-center justify-between py-2">
                <span>
                  <span className="font-medium text-slate-900">{w.name}</span>{" "}
                  <span className="text-slate-500">{describeWindow(w)}</span>
                </span>
                {w.is_open_now && (
                  <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                    Abierta ahora
                  </span>
                )}
              </li>
            ))}
          </ul>
        </AsyncState>
      </Card>

      {canWrite && (
        <Card
          title="Nuevo despliegue de parches"
          description="Apruebe actualizaciones por KB o por clasificación. Requiere la aprobación de otra persona."
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createDeployment.mutate();
            }}
            className="space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Input
                aria-label="Nombre del despliegue"
                placeholder="Nombre (ej. Parches de diciembre)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
              <Input
                aria-label="KB a instalar"
                placeholder="KB opcionales (ej. KB5034441, KB5035845)"
                value={kbText}
                onChange={(e) => setKbText(e.target.value)}
              />
            </div>
            <fieldset className="rounded-lg border border-slate-200 p-3">
              <legend className="px-1 text-xs font-semibold uppercase text-slate-500">Clasificaciones</legend>
              <div className="flex flex-wrap gap-3 text-sm">
                {CLASSIFICATIONS.map((c) => (
                  <label key={c.value} className="flex items-center gap-1">
                    <input
                      type="checkbox"
                      checked={classes.includes(c.value)}
                      onChange={() => setClasses(toggle(classes, c.value))}
                    />
                    {c.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset className="rounded-lg border border-slate-200 p-3">
              <legend className="px-1 text-xs font-semibold uppercase text-slate-500">Destino</legend>
              <div className="mb-2 flex gap-4 text-sm">
                <label className="flex items-center gap-1">
                  <input type="radio" checked={targetMode === "site"} onChange={() => setTargetMode("site")} />
                  Sucursal completa
                </label>
                <label className="flex items-center gap-1">
                  <input type="radio" checked={targetMode === "devices"} onChange={() => setTargetMode("devices")} />
                  Equipos concretos
                </label>
              </div>
              {targetMode === "site" ? (
                <select
                  aria-label="Sucursal"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={siteId}
                  onChange={(e) => setSiteId(e.target.value)}
                >
                  <option value="">Seleccionar sucursal...</option>
                  {sites.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.code})
                    </option>
                  ))}
                </select>
              ) : windowsDevices.length === 0 ? (
                <p className="text-sm text-slate-500">No hay equipos Windows enrolados en esta empresa.</p>
              ) : (
                <div className="grid gap-1 sm:grid-cols-3">
                  {windowsDevices.map((d) => (
                    <label key={d.id} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={targets.includes(d.id)} onChange={() => setTargets(toggle(targets, d.id))} />
                      {d.hostname}
                    </label>
                  ))}
                </div>
              )}
            </fieldset>
            <div className="grid gap-3 sm:grid-cols-2">
              <select
                aria-label="Ventana de mantenimiento"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={windowId}
                onChange={(e) => setWindowId(e.target.value)}
              >
                <option value="">Sin ventana: instalar en cuanto se apruebe (sin reinicio)</option>
                {windows.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name} — {describeWindow(w)}
                  </option>
                ))}
              </select>
              <select
                aria-label="Reinicio"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm disabled:bg-slate-50"
                value={windowId ? reboot : "never"}
                onChange={(e) => setReboot(e.target.value as RebootPolicy)}
                disabled={!windowId}
              >
                <option value="never">No reiniciar</option>
                <option value="if_required">Reiniciar si hace falta (con aviso, dentro de la ventana)</option>
              </select>
            </div>
            {deployError && (
              <p role="alert" className="text-sm text-red-700">
                {deployError}
              </p>
            )}
            <Button type="submit" disabled={createDeployment.isPending || !canSubmit}>
              Solicitar despliegue de parches
            </Button>
          </form>
        </Card>
      )}

      <Card title="Despliegues de parches" description="Estado por equipo según el resultado del agente.">
        {actionError && (
          <p role="alert" className="mb-3 text-sm text-red-700">
            {actionError}
          </p>
        )}
        <AsyncState
          loading={deploymentsQuery.isLoading}
          error={deploymentsQuery.error}
          empty={deployments.length === 0}
          emptyLabel="Todavía no hay despliegues de parches."
        >
          <div className="space-y-3">
            {deployments.map((d) => {
              const open = openId === d.id;
              const total = Object.values(d.counts).reduce((a, b) => a + b, 0);
              const selection = [
                ...d.kbs,
                ...d.classifications.map((c) => CLASSIFICATIONS.find((x) => x.value === c)?.label ?? c),
              ].join(", ");
              return (
                <div key={d.id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-medium text-slate-900">{d.name}</p>
                      <p className="text-xs text-slate-500">
                        {selection} · {d.maintenance_window_name ?? "sin ventana"} ·{" "}
                        {d.reboot_policy === "if_required" ? "reinicia si hace falta" : "sin reinicio"}
                      </p>
                      <p className="text-xs text-slate-500">
                        {JOB_STATUS_LABEL[d.job_status] ?? d.job_status} · {total} equipo(s) ·{" "}
                        {d.counts.verified ?? 0} instalados · {d.counts.reboot_pending ?? 0} por reiniciar ·{" "}
                        {d.counts.failed ?? 0} fallidos
                      </p>
                    </div>
                    <div className="flex gap-2">
                      {d.job_status === "awaiting_approval" && canApprove && d.created_by_user_id !== currentUserId && (
                        <Button
                          onClick={() => jobAction.mutate({ jobId: d.job_id, action: "approve" })}
                          disabled={jobAction.isPending}
                        >
                          Aprobar
                        </Button>
                      )}
                      {["awaiting_approval", "queued", "running"].includes(d.job_status) && canWrite && (
                        <Button
                          variant="secondary"
                          onClick={() => jobAction.mutate({ jobId: d.job_id, action: "cancel" })}
                          disabled={jobAction.isPending}
                        >
                          Cancelar
                        </Button>
                      )}
                      <Button variant="ghost" onClick={() => setOpenId(open ? null : d.id)}>
                        {open ? "Ocultar" : "Ver equipos"}
                      </Button>
                    </div>
                  </div>
                  {d.job_status === "awaiting_approval" && d.created_by_user_id === currentUserId && (
                    <p className="mt-2 text-xs text-amber-700">
                      Lo solicitó usted: debe aprobarlo otra persona con permiso de aprobación.
                    </p>
                  )}
                  {open && (
                    <AsyncState
                      loading={detailQuery.isLoading}
                      error={detailQuery.error}
                      empty={(detailQuery.data?.targets.length ?? 0) === 0}
                    >
                      <table className="mt-3 w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Equipo</th>
                            <th className="py-2">Estado</th>
                            <th className="py-2">Actualizaciones</th>
                            <th className="py-2">Pendientes ahora</th>
                            <th className="py-2">Detalle</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(detailQuery.data?.targets ?? []).map((t) => (
                            <tr key={t.run_id}>
                              <td className="py-2">{t.hostname || t.device_id}</td>
                              <td className="py-2">
                                <StateBadge state={t.state} />
                              </td>
                              <td className="py-2 text-xs">
                                {t.updates.length === 0
                                  ? "—"
                                  : t.updates.map((u) => `${u.kb ?? u.title}: ${u.result}`).join(" · ")}
                              </td>
                              <td className="py-2 text-xs">{t.pending_count ?? "—"}</td>
                              <td className="py-2 text-xs text-slate-600">{t.detail || "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </AsyncState>
                  )}
                </div>
              );
            })}
          </div>
        </AsyncState>
      </Card>
    </div>
  );
}
