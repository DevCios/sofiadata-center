"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  DeviceItem,
  PaginatedResponse,
  SoftwareCatalogItem,
  SoftwareDeploymentDetail,
  SoftwareDeploymentItem,
  SoftwareOperation,
} from "@/lib/types";
import { AsyncState, Button, Card, Input } from "@/components/ui/primitives";

// Same rules as the API and the agent (ADR-0008).
const PACKAGE_ID_PATTERN = "[A-Za-z0-9][A-Za-z0-9.+_\\-]{0,127}";
const VERSION_PATTERN = "[A-Za-z0-9][A-Za-z0-9.+_\\-]{0,63}";

const OPERATION_LABEL: Record<SoftwareOperation, string> = {
  install: "Instalar",
  upgrade: "Actualizar",
  uninstall: "Desinstalar",
};

const JOB_STATUS_LABEL: Record<string, string> = {
  awaiting_approval: "Pendiente de aprobación",
  scheduled: "Programado",
  queued: "En cola",
  running: "En curso",
  completed: "Completado",
  completed_with_errors: "Completado con errores",
  canceled: "Cancelado",
};

const TARGET_STATE: Record<string, { label: string; tone: string }> = {
  pending: { label: "Pendiente", tone: "bg-slate-100 text-slate-700" },
  running: { label: "En curso", tone: "bg-sky-50 text-sky-700" },
  succeeded: { label: "Sin verificar", tone: "bg-amber-50 text-amber-800" },
  verified: { label: "Verificado", tone: "bg-emerald-50 text-emerald-700" },
  not_applicable: { label: "No aplicaba", tone: "bg-slate-100 text-slate-700" },
  failed: { label: "Falló", tone: "bg-red-50 text-red-700" },
  canceled: { label: "Cancelado", tone: "bg-slate-100 text-slate-500" },
};

function StateBadge({ state }: { state: string }) {
  const s = TARGET_STATE[state] ?? { label: state, tone: "bg-slate-100 text-slate-700" };
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${s.tone}`}>{s.label}</span>;
}

export function SoftwareDeploymentsPanel({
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

  const [packageId, setPackageId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [pinnedVersion, setPinnedVersion] = useState("");
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [itemId, setItemId] = useState("");
  const [operation, setOperation] = useState<SoftwareOperation>("install");
  const [targets, setTargets] = useState<string[]>([]);
  const [deployError, setDeployError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const catalogQuery = useQuery({
    queryKey: ["software-catalog", accessToken, tenantId],
    queryFn: () => apiRequestAll<SoftwareCatalogItem>("/software/catalog", opts),
    enabled: Boolean(accessToken),
  });
  const devicesQuery = useQuery({
    queryKey: ["devices-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", opts),
    enabled: Boolean(accessToken),
  });
  const deploymentsQuery = useQuery({
    queryKey: ["software-deployments", accessToken, tenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<SoftwareDeploymentItem>>("/software/deployments?page_size=50", opts),
    enabled: Boolean(accessToken),
    // Agents report every ~30 s; keep progress fresh while a deployment runs.
    refetchInterval: 15000,
  });
  const detailQuery = useQuery({
    queryKey: ["software-deployment", accessToken, tenantId, openId],
    queryFn: () => apiRequest<SoftwareDeploymentDetail>(`/software/deployments/${openId}`, opts),
    enabled: Boolean(accessToken) && Boolean(openId),
    refetchInterval: 15000,
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["software-deployments"] });
    queryClient.invalidateQueries({ queryKey: ["software-deployment"] });
    queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
  };

  const createItem = useMutation({
    mutationFn: () =>
      apiRequest<SoftwareCatalogItem>("/software/catalog", {
        ...opts,
        method: "POST",
        body: {
          package_id: packageId.trim(),
          display_name: displayName.trim(),
          pinned_version: pinnedVersion.trim() || null,
        },
      }),
    onSuccess: () => {
      setPackageId("");
      setDisplayName("");
      setPinnedVersion("");
      setCatalogError(null);
      queryClient.invalidateQueries({ queryKey: ["software-catalog"] });
    },
    onError: (err: Error) => setCatalogError(err.message),
  });

  const createDeployment = useMutation({
    mutationFn: () =>
      apiRequest<SoftwareDeploymentItem>("/software/deployments", {
        ...opts,
        method: "POST",
        body: { catalog_item_id: itemId, operation, device_ids: targets },
      }),
    onSuccess: (dep) => {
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

  const catalog = catalogQuery.data?.items ?? [];
  const windowsDevices = (devicesQuery.data?.items ?? []).filter(
    (d) => d.os_family === "windows" && d.status !== "revoked"
  );
  const deployments = deploymentsQuery.data?.items ?? [];

  const toggleTarget = (id: string) =>
    setTargets((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));

  return (
    <div className="space-y-6">
      <Card
        title="Catálogo de aplicaciones (WinGet)"
        description="Paquetes autorizados para esta empresa. Solo se despliega lo que está en el catálogo."
      >
        {canWrite && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createItem.mutate();
            }}
            className="mb-4 space-y-2"
          >
            <div className="grid gap-3 sm:grid-cols-4">
              <Input
                aria-label="ID del paquete WinGet"
                placeholder="ID WinGet (ej. 7zip.7zip)"
                value={packageId}
                onChange={(e) => setPackageId(e.target.value)}
                pattern={PACKAGE_ID_PATTERN}
                title="ID exacto de WinGet: letras, números, punto, guion, guion bajo o +"
                required
              />
              <Input
                aria-label="Nombre visible"
                placeholder="Nombre (ej. 7-Zip)"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                minLength={2}
                required
              />
              <Input
                aria-label="Versión fijada (opcional)"
                placeholder="Versión fija (opcional)"
                value={pinnedVersion}
                onChange={(e) => setPinnedVersion(e.target.value)}
                pattern={VERSION_PATTERN}
              />
              <Button type="submit" disabled={createItem.isPending}>
                Añadir al catálogo
              </Button>
            </div>
            <p className="text-xs text-slate-500">
              Busque el ID exacto con <code>winget search nombre</code> en un equipo Windows.
            </p>
            {catalogError && (
              <p role="alert" className="text-sm text-red-700">
                {catalogError}
              </p>
            )}
          </form>
        )}
        <AsyncState
          loading={catalogQuery.isLoading}
          error={catalogQuery.error}
          empty={catalog.length === 0}
          emptyLabel="El catálogo está vacío."
        >
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2">Nombre</th>
                <th className="py-2">ID WinGet</th>
                <th className="py-2">Versión fijada</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {catalog.map((c) => (
                <tr key={c.id}>
                  <td className="py-2 font-medium text-slate-900">{c.display_name}</td>
                  <td className="py-2 font-mono text-xs">{c.package_id}</td>
                  <td className="py-2">{c.pinned_version ?? "Última"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </AsyncState>
      </Card>

      {canWrite && (
        <Card
          title="Nuevo despliegue"
          description="Todo despliegue requiere la aprobación de otra persona antes de llegar a los equipos."
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createDeployment.mutate();
            }}
            className="space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <select
                aria-label="Paquete del catálogo"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={itemId}
                onChange={(e) => setItemId(e.target.value)}
                required
              >
                <option value="">Seleccionar paquete...</option>
                {catalog.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name} ({c.package_id})
                  </option>
                ))}
              </select>
              <select
                aria-label="Operación"
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={operation}
                onChange={(e) => setOperation(e.target.value as SoftwareOperation)}
              >
                {(Object.keys(OPERATION_LABEL) as SoftwareOperation[]).map((op) => (
                  <option key={op} value={op}>
                    {OPERATION_LABEL[op]}
                  </option>
                ))}
              </select>
            </div>
            <fieldset className="rounded-lg border border-slate-200 p-3">
              <legend className="px-1 text-xs font-semibold uppercase text-slate-500">
                Equipos Windows ({targets.length} seleccionados)
              </legend>
              {windowsDevices.length === 0 ? (
                <p className="text-sm text-slate-500">No hay equipos Windows enrolados en esta empresa.</p>
              ) : (
                <div className="grid gap-1 sm:grid-cols-3">
                  {windowsDevices.map((d) => (
                    <label key={d.id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={targets.includes(d.id)}
                        onChange={() => toggleTarget(d.id)}
                      />
                      {d.hostname}
                      <span className="text-xs text-slate-400">({d.status})</span>
                    </label>
                  ))}
                </div>
              )}
            </fieldset>
            {deployError && (
              <p role="alert" className="text-sm text-red-700">
                {deployError}
              </p>
            )}
            <Button
              type="submit"
              disabled={createDeployment.isPending || !itemId || targets.length === 0}
            >
              Solicitar despliegue
            </Button>
          </form>
        </Card>
      )}

      <Card title="Despliegues" description="Estado por equipo tras la verificación posterior del agente.">
        {actionError && (
          <p role="alert" className="mb-3 text-sm text-red-700">
            {actionError}
          </p>
        )}
        <AsyncState
          loading={deploymentsQuery.isLoading}
          error={deploymentsQuery.error}
          empty={deployments.length === 0}
          emptyLabel="Todavía no hay despliegues."
        >
          <div className="space-y-3">
            {deployments.map((d) => {
              const open = openId === d.id;
              const total = Object.values(d.counts).reduce((a, b) => a + b, 0);
              return (
                <div key={d.id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-medium text-slate-900">
                        {OPERATION_LABEL[d.operation]} {d.display_name}
                        {d.version && <span className="text-slate-500"> {d.version}</span>}
                      </p>
                      <p className="text-xs text-slate-500">
                        {JOB_STATUS_LABEL[d.job_status] ?? d.job_status} · {total} equipo(s) ·{" "}
                        {d.counts.verified ?? 0} verificados · {d.counts.failed ?? 0} fallidos ·{" "}
                        {new Date(d.created_at).toLocaleString()}
                      </p>
                    </div>
                    <div className="flex gap-2">
                      {d.job_status === "awaiting_approval" &&
                        canApprove &&
                        d.created_by_user_id !== currentUserId && (
                          <Button
                            onClick={() => jobAction.mutate({ jobId: d.job_id, action: "approve" })}
                            disabled={jobAction.isPending}
                          >
                            Aprobar
                          </Button>
                        )}
                      {["awaiting_approval", "scheduled", "queued", "running"].includes(d.job_status) &&
                        canWrite && (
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
                            <th className="py-2">Versión</th>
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
                              <td className="py-2 font-mono text-xs">{t.installed_version || "—"}</td>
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
