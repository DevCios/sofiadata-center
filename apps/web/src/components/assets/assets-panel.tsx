"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  AssetCategory,
  AssetDetail,
  AssetEventItem,
  AssetItem,
  AssetLinkCandidate,
  AssetStatus,
  AssetSummary,
  Department,
  PaginatedResponse,
  Site,
} from "@/lib/types";
import { AsyncState, Button, Card, Field, FormError, Input, selectClass } from "@/components/ui/primitives";

type Opts = { token: string | null; tenantId: string };

const CATEGORIES: Record<AssetCategory, string> = {
  laptop: "Portátil",
  desktop: "Equipo de escritorio",
  server: "Servidor",
  network: "Equipo de red",
  printer: "Impresora",
  monitor: "Monitor",
  phone: "Teléfono",
  peripheral: "Periférico",
  other: "Otro",
};

const STATUSES: Record<AssetStatus, { label: string; tone: string }> = {
  in_stock: { label: "En stock", tone: "bg-slate-100 text-slate-700" },
  assigned: { label: "Asignado", tone: "bg-emerald-50 text-emerald-700" },
  in_repair: { label: "En reparación", tone: "bg-amber-50 text-amber-800" },
  retired: { label: "Retirado", tone: "bg-slate-200 text-slate-500" },
};

// Same rules as the API (assets/service.py TRANSITIONS).
const TRANSITIONS: Record<AssetStatus, AssetStatus[]> = {
  in_stock: ["assigned", "in_repair", "retired"],
  assigned: ["assigned", "in_stock", "in_repair", "retired"],
  in_repair: ["in_stock", "assigned", "retired"],
  retired: [],
};

const textareaClass =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600";

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function Pill({ tone, children }: { tone: string; children: React.ReactNode }) {
  return <span className={clsx("whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium", tone)}>{children}</span>;
}

export function WarrantyBadge({ asset }: { asset: AssetItem }) {
  if (!asset.warranty_expires_on || asset.status === "retired") return <span className="text-slate-400">—</span>;
  const days = asset.warranty_days_left ?? 0;
  if (days < 0) return <Pill tone="bg-red-50 text-red-700">Garantía vencida</Pill>;
  if (asset.warranty_state === "expiring" || days <= 30)
    return <Pill tone="bg-amber-50 text-amber-800">Vence en {days} d</Pill>;
  return <span className="text-xs text-slate-600">{asset.warranty_expires_on}</span>;
}

function eventText(e: AssetEventItem): string {
  const d = e.data as Record<string, string | string[] | undefined>;
  switch (e.kind) {
    case "created":
      return "Activo registrado";
    case "updated":
      return `Datos actualizados (${Array.isArray(d.fields) ? d.fields.length : 0} campos)`;
    case "status_changed": {
      const from = STATUSES[d.from as AssetStatus]?.label ?? d.from;
      const to = STATUSES[d.to as AssetStatus]?.label ?? d.to;
      const who = d.assignee_to ? ` · responsable: ${d.assignee_to}` : "";
      const note = d.note ? ` · ${d.note}` : "";
      return `Estado: ${from} → ${to}${who}${note}`;
    }
    case "warranty_expiring":
      return `Aviso: la garantía vence el ${d.expires_on}`;
    case "warranty_expired":
      return `Aviso: la garantía venció el ${d.expires_on}`;
    default:
      return e.kind;
  }
}

// --- Summary and list -------------------------------------------------------------

function SummaryTiles({ opts, onWarranty }: { opts: Opts; onWarranty: (w: "expiring" | "expired") => void }) {
  const summary = useQuery({
    queryKey: ["asset-summary", opts.token, opts.tenantId],
    queryFn: () => apiRequest<AssetSummary>("/assets/summary", opts),
    enabled: Boolean(opts.token),
  });
  const s = summary.data;
  const tiles: Array<{ label: string; value?: number; tone: string; onClick?: () => void }> = [
    { label: "Activos", value: s?.total, tone: "text-slate-900" },
    { label: "Asignados", value: s?.by_status.assigned, tone: "text-emerald-700" },
    { label: "En reparación", value: s?.by_status.in_repair, tone: "text-amber-700" },
    {
      label: `Garantía por vencer (${s?.warranty_notice_days ?? 30} d)`,
      value: s?.warranty_expiring,
      tone: "text-amber-700",
      onClick: () => onWarranty("expiring"),
    },
    { label: "Garantía vencida", value: s?.warranty_expired, tone: "text-red-700", onClick: () => onWarranty("expired") },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
      {tiles.map((t) => {
        const body = (
          <>
            <p className="text-xs text-slate-500">{t.label}</p>
            <p className={clsx("text-2xl font-semibold", t.tone)}>{t.value ?? "—"}</p>
          </>
        );
        return t.onClick ? (
          <button
            key={t.label}
            type="button"
            onClick={t.onClick}
            className="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-slate-400"
          >
            {body}
          </button>
        ) : (
          <div key={t.label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            {body}
          </div>
        );
      })}
    </div>
  );
}

type Filters = { status: string; category: string; site: string; warranty: string; q: string; page: number };

function AssetList({
  opts,
  sites,
  filters,
  setFilters,
  onSelect,
  actions,
}: {
  opts: Opts;
  sites: Site[];
  filters: Filters;
  setFilters: (f: Filters) => void;
  onSelect: (id: string) => void;
  actions?: React.ReactNode;
}) {
  const params = new URLSearchParams({ page: String(filters.page), page_size: "25" });
  if (filters.status) params.set("status", filters.status);
  if (filters.category) params.set("category", filters.category);
  if (filters.site) params.set("site_id", filters.site);
  if (filters.warranty) params.set("warranty", filters.warranty);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  const list = useQuery({
    queryKey: ["assets", opts.token, opts.tenantId, params.toString()],
    queryFn: () => apiRequest<PaginatedResponse<AssetItem>>(`/assets?${params.toString()}`, opts),
    enabled: Boolean(opts.token),
  });
  const set = (patch: Partial<Filters>) => setFilters({ ...filters, ...patch, page: 1 });
  const items = list.data?.items ?? [];
  const totalPages = list.data?.meta.total_pages ?? 1;

  return (
    <Card title="Activos" actions={actions}>
      <div className="space-y-3">
        <div className="grid gap-2 md:grid-cols-5">
          <Field label="Buscar">
            <Input value={filters.q} placeholder="Etiqueta, nombre, serie o responsable" onChange={(e) => set({ q: e.target.value })} />
          </Field>
          <Field label="Estado">
            <select className={selectClass} value={filters.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">Todos</option>
              {(Object.keys(STATUSES) as AssetStatus[]).map((s) => (
                <option key={s} value={s}>
                  {STATUSES[s].label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Categoría">
            <select className={selectClass} value={filters.category} onChange={(e) => set({ category: e.target.value })}>
              <option value="">Todas</option>
              {(Object.keys(CATEGORIES) as AssetCategory[]).map((c) => (
                <option key={c} value={c}>
                  {CATEGORIES[c]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Filtrar por sucursal">
            <select className={selectClass} value={filters.site} onChange={(e) => set({ site: e.target.value })}>
              <option value="">Todas</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Garantía">
            <select className={selectClass} value={filters.warranty} onChange={(e) => set({ warranty: e.target.value })}>
              <option value="">Cualquiera</option>
              <option value="expiring">Por vencer</option>
              <option value="expired">Vencida</option>
            </select>
          </Field>
        </div>
        <AsyncState loading={list.isLoading} error={list.error} empty={items.length === 0} emptyLabel="No hay activos con esos filtros.">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Etiqueta</th>
                  <th className="py-2 pr-3">Activo</th>
                  <th className="py-2 pr-3">Estado</th>
                  <th className="py-2 pr-3">Responsable</th>
                  <th className="py-2 pr-3">Sucursal</th>
                  <th className="py-2 pr-3">Garantía</th>
                  <th className="py-2 pr-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((a) => (
                  <tr key={a.id}>
                    <td className="py-2 pr-3 font-mono text-xs text-slate-700">{a.asset_tag}</td>
                    <td className="py-2 pr-3">
                      <p className="font-medium text-slate-900">{a.name}</p>
                      <p className="text-xs text-slate-500">
                        {CATEGORIES[a.category]}
                        {a.device_hostname ? ` · agente: ${a.device_hostname}` : ""}
                        {a.network_device_name ? ` · red: ${a.network_device_name}` : ""}
                      </p>
                    </td>
                    <td className="py-2 pr-3">
                      <Pill tone={STATUSES[a.status].tone}>{STATUSES[a.status].label}</Pill>
                    </td>
                    <td className="py-2 pr-3 text-slate-700">{a.assignee_name || "—"}</td>
                    <td className="py-2 pr-3 text-slate-700">{a.site_name ?? "Sin sucursal"}</td>
                    <td className="py-2 pr-3">
                      <WarrantyBadge asset={a} />
                    </td>
                    <td className="py-2 pr-3 text-right">
                      <Button variant="secondary" className="px-2 py-1" onClick={() => onSelect(a.id)} aria-label={`Ver ${a.asset_tag}`}>
                        Ver
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {totalPages > 1 && (
            <div className="flex items-center justify-end gap-2 pt-2 text-sm">
              <Button variant="secondary" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>
                Anterior
              </Button>
              <span className="text-slate-600">
                Página {filters.page} de {totalPages}
              </span>
              <Button
                variant="secondary"
                disabled={filters.page >= totalPages}
                onClick={() => setFilters({ ...filters, page: filters.page + 1 })}
              >
                Siguiente
              </Button>
            </div>
          )}
        </AsyncState>
      </div>
    </Card>
  );
}

// --- Create / edit ----------------------------------------------------------------

type Draft = {
  asset_tag: string;
  name: string;
  category: AssetCategory;
  manufacturer: string;
  model: string;
  serial_number: string;
  site_id: string;
  department_id: string;
  link: string; // "", "device:<id>" or "network_device:<id>"
  supplier: string;
  purchase_date: string;
  purchase_cost: string;
  warranty_expires_on: string;
  notes: string;
  assignee_name: string;
  assignee_email: string;
};

function draftFrom(asset: AssetDetail | null): Draft {
  return {
    asset_tag: asset?.asset_tag ?? "",
    name: asset?.name ?? "",
    category: asset?.category ?? "laptop",
    manufacturer: asset?.manufacturer ?? "",
    model: asset?.model ?? "",
    serial_number: asset?.serial_number ?? "",
    site_id: asset?.site_id ?? "",
    department_id: asset?.department_id ?? "",
    link: asset?.device_id ? `device:${asset.device_id}` : asset?.network_device_id ? `network_device:${asset.network_device_id}` : "",
    supplier: asset?.supplier ?? "",
    purchase_date: asset?.purchase_date ?? "",
    purchase_cost: asset?.purchase_cost ?? "",
    warranty_expires_on: asset?.warranty_expires_on ?? "",
    notes: asset?.notes ?? "",
    assignee_name: "",
    assignee_email: "",
  };
}

function AssetForm({
  opts,
  sites,
  initial,
  onDone,
}: {
  opts: Opts;
  sites: Site[];
  initial: AssetDetail | null;
  onDone: (id: string | null) => void;
}) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => draftFrom(initial));
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((d) => ({ ...d, [key]: value }));
  const candidates = useQuery({
    queryKey: ["asset-link-candidates", opts.token, opts.tenantId],
    queryFn: () => apiRequest<AssetLinkCandidate[]>("/assets/link-candidates", opts),
    enabled: Boolean(opts.token),
  });
  const departments = useQuery({
    queryKey: ["departments", opts.token, opts.tenantId, draft.site_id],
    queryFn: () => apiRequestAll<Department>(`/sites/${draft.site_id}/departments`, opts),
    enabled: Boolean(opts.token) && Boolean(draft.site_id),
  });
  const save = useMutation({
    mutationFn: () => {
      const [kind, linkId] = draft.link ? draft.link.split(":") : ["", ""];
      const body: Record<string, unknown> = {
        asset_tag: draft.asset_tag,
        name: draft.name,
        category: draft.category,
        manufacturer: draft.manufacturer,
        model: draft.model,
        serial_number: draft.serial_number,
        site_id: draft.site_id || null,
        department_id: draft.department_id || null,
        device_id: kind === "device" ? linkId : null,
        network_device_id: kind === "network_device" ? linkId : null,
        supplier: draft.supplier,
        purchase_date: draft.purchase_date || null,
        purchase_cost: draft.purchase_cost || null,
        warranty_expires_on: draft.warranty_expires_on || null,
        notes: draft.notes,
      };
      if (!initial && draft.assignee_name.trim()) {
        Object.assign(body, { status: "assigned", assignee_name: draft.assignee_name, assignee_email: draft.assignee_email });
      }
      return apiRequest<AssetDetail>(initial ? `/assets/${initial.id}` : "/assets", {
        ...opts,
        method: initial ? "PUT" : "POST",
        body,
      });
    },
    onSuccess: (asset) => {
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      queryClient.invalidateQueries({ queryKey: ["asset-summary"] });
      queryClient.invalidateQueries({ queryKey: ["asset-link-candidates"] });
      queryClient.setQueryData(["asset", opts.token, opts.tenantId, asset.id], asset);
      onDone(asset.id);
    },
  });
  // The current link is not a candidate any more: keep it selectable while editing.
  const linkOptions = [...(candidates.data ?? [])];
  if (initial?.device_id && initial.device_hostname)
    linkOptions.unshift({ kind: "device", id: initial.device_id, name: initial.device_hostname, site_id: initial.site_id, site_name: initial.site_name });
  if (initial?.network_device_id && initial.network_device_name)
    linkOptions.unshift({
      kind: "network_device",
      id: initial.network_device_id,
      name: initial.network_device_name,
      site_id: initial.site_id,
      site_name: initial.site_name,
    });

  return (
    <Card title={initial ? `Editar ${initial.asset_tag}` : "Nuevo activo"}>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Etiqueta">
            <Input value={draft.asset_tag} required maxLength={64} placeholder="LAP-0001" onChange={(e) => set("asset_tag", e.target.value)} />
          </Field>
          <Field label="Nombre">
            <Input value={draft.name} required maxLength={160} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Categoría">
            <select className={selectClass} value={draft.category} onChange={(e) => set("category", e.target.value as AssetCategory)}>
              {(Object.keys(CATEGORIES) as AssetCategory[]).map((c) => (
                <option key={c} value={c}>
                  {CATEGORIES[c]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Fabricante">
            <Input value={draft.manufacturer} maxLength={120} onChange={(e) => set("manufacturer", e.target.value)} />
          </Field>
          <Field label="Modelo">
            <Input value={draft.model} maxLength={120} onChange={(e) => set("model", e.target.value)} />
          </Field>
          <Field label="Número de serie">
            <Input value={draft.serial_number} maxLength={120} onChange={(e) => set("serial_number", e.target.value)} />
          </Field>
          <Field label="Equipo enlazado">
            <select className={selectClass} value={draft.link} onChange={(e) => set("link", e.target.value)}>
              <option value="">Sin agente ni equipo de red</option>
              {linkOptions.map((c) => (
                <option key={`${c.kind}:${c.id}`} value={`${c.kind}:${c.id}`}>
                  {c.kind === "device" ? "Agente" : "Red"}: {c.name}
                  {c.site_name ? ` (${c.site_name})` : ""}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Sucursal">
            <select
              className={selectClass}
              value={draft.site_id}
              onChange={(e) => setDraft((d) => ({ ...d, site_id: e.target.value, department_id: "" }))}
            >
              <option value="">{draft.link ? "La del equipo enlazado" : "Sin sucursal (almacén central)"}</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Departamento">
            <select
              className={selectClass}
              value={draft.department_id}
              disabled={!draft.site_id}
              onChange={(e) => set("department_id", e.target.value)}
            >
              <option value="">Ninguno</option>
              {(departments.data?.items ?? []).map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Proveedor">
            <Input value={draft.supplier} maxLength={120} onChange={(e) => set("supplier", e.target.value)} />
          </Field>
          <Field label="Fecha de compra">
            <Input type="date" value={draft.purchase_date} onChange={(e) => set("purchase_date", e.target.value)} />
          </Field>
          <Field label="Coste de compra">
            <Input type="number" min={0} step="0.01" value={draft.purchase_cost} onChange={(e) => set("purchase_cost", e.target.value)} />
          </Field>
          <Field label="Garantía hasta">
            <Input type="date" value={draft.warranty_expires_on} onChange={(e) => set("warranty_expires_on", e.target.value)} />
          </Field>
          {!initial && (
            <>
              <Field label="Responsable (opcional)">
                <Input value={draft.assignee_name} maxLength={120} placeholder="Deja vacío para dejarlo en stock" onChange={(e) => set("assignee_name", e.target.value)} />
              </Field>
              <Field label="Correo del responsable">
                <Input type="email" value={draft.assignee_email} maxLength={254} onChange={(e) => set("assignee_email", e.target.value)} />
              </Field>
            </>
          )}
        </div>
        <Field label="Notas">
          <textarea className={textareaClass} rows={2} maxLength={4000} value={draft.notes} onChange={(e) => set("notes", e.target.value)} />
        </Field>
        <FormError error={save.error} />
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending}>
            {initial ? "Guardar cambios" : "Registrar activo"}
          </Button>
          <Button type="button" variant="secondary" onClick={() => onDone(initial?.id ?? null)}>
            Cancelar
          </Button>
        </div>
      </form>
    </Card>
  );
}

// --- Detail -----------------------------------------------------------------------

function StatusForm({ opts, asset }: { opts: Opts; asset: AssetDetail }) {
  const queryClient = useQueryClient();
  const options = TRANSITIONS[asset.status];
  const [status, setStatus] = useState<AssetStatus>(options[0] ?? asset.status);
  const [assignee, setAssignee] = useState("");
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const change = useMutation({
    mutationFn: () =>
      apiRequest<AssetDetail>(`/assets/${asset.id}/status`, {
        ...opts,
        method: "POST",
        body: { status, assignee_name: assignee, assignee_email: email, note },
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["asset", opts.token, opts.tenantId, asset.id], updated);
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      queryClient.invalidateQueries({ queryKey: ["asset-summary"] });
      setAssignee("");
      setEmail("");
      setNote("");
    },
  });
  if (options.length === 0) return <p className="text-sm text-slate-500">Un activo retirado ya no cambia de estado.</p>;
  return (
    <form
      className="grid gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3 md:grid-cols-5"
      onSubmit={(e) => {
        e.preventDefault();
        change.mutate();
      }}
    >
      <Field label="Nuevo estado">
        <select className={selectClass} value={status} onChange={(e) => setStatus(e.target.value as AssetStatus)}>
          {options.map((s) => (
            <option key={s} value={s}>
              {s === asset.status ? "Reasignar" : STATUSES[s].label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Nuevo responsable">
        <Input value={assignee} disabled={status !== "assigned"} maxLength={120} onChange={(e) => setAssignee(e.target.value)} />
      </Field>
      <Field label="Correo">
        <Input type="email" value={email} disabled={status !== "assigned"} maxLength={254} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      <Field label="Nota">
        <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
      </Field>
      <div className="flex items-end">
        <Button type="submit" className="w-full" disabled={change.isPending}>
          Cambiar estado
        </Button>
      </div>
      <div className="md:col-span-5">
        <FormError error={change.error} />
      </div>
    </form>
  );
}

function AssetDetailCard({
  opts,
  assetId,
  canWrite,
  canManage,
  onEdit,
  onClose,
}: {
  opts: Opts;
  assetId: string;
  canWrite: boolean;
  canManage: boolean;
  onEdit: (asset: AssetDetail) => void;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ["asset", opts.token, opts.tenantId, assetId],
    queryFn: () => apiRequest<AssetDetail>(`/assets/${assetId}`, opts),
    enabled: Boolean(opts.token),
  });
  const remove = useMutation({
    mutationFn: () => apiRequest<void>(`/assets/${assetId}`, { ...opts, method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["assets"] });
      queryClient.invalidateQueries({ queryKey: ["asset-summary"] });
      queryClient.invalidateQueries({ queryKey: ["asset-link-candidates"] });
      onClose();
    },
  });
  const a = detail.data;
  const facts: Array<[string, React.ReactNode]> = a
    ? [
        ["Categoría", CATEGORIES[a.category]],
        ["Estado", <Pill key="s" tone={STATUSES[a.status].tone}>{STATUSES[a.status].label}</Pill>],
        ["Responsable", a.assignee_name ? `${a.assignee_name}${a.assignee_email ? ` <${a.assignee_email}>` : ""}` : "—"],
        ["Sucursal", a.site_name ?? "Sin sucursal"],
        ["Departamento", a.department_name ?? "—"],
        ["Equipo enlazado", a.device_hostname ? `Agente: ${a.device_hostname}` : a.network_device_name ? `Red: ${a.network_device_name}` : "—"],
        ["Fabricante / modelo", [a.manufacturer, a.model].filter(Boolean).join(" ") || "—"],
        ["Número de serie", a.serial_number || "—"],
        ["Proveedor", a.supplier || "—"],
        ["Compra", `${a.purchase_date ?? "—"}${a.purchase_cost ? ` · ${a.purchase_cost}` : ""}`],
        ["Garantía", <WarrantyBadge key="w" asset={a} />],
      ]
    : [];

  return (
    <Card
      title={a ? `${a.asset_tag} · ${a.name}` : "Activo"}
      actions={
        <div className="flex gap-1">
          {a && canWrite && (
            <Button variant="secondary" onClick={() => onEdit(a)}>
              Editar
            </Button>
          )}
          {a && canManage && (
            <Button
              variant="ghost"
              disabled={remove.isPending}
              onClick={() => {
                if (window.confirm("¿Borrar este activo y su historial? Para conservarlo como registro, retíralo.")) remove.mutate();
              }}
            >
              Borrar
            </Button>
          )}
          <Button variant="ghost" onClick={onClose} aria-label="Cerrar detalle">
            Cerrar
          </Button>
        </div>
      }
    >
      <AsyncState loading={detail.isLoading} error={detail.error} empty={!a}>
        {a && (
          <div className="space-y-4">
            <dl className="grid gap-x-6 gap-y-2 text-sm md:grid-cols-3">
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-slate-500">{label}</dt>
                  <dd className="text-slate-900">{value}</dd>
                </div>
              ))}
            </dl>
            {a.notes && <p className="whitespace-pre-wrap rounded-lg bg-slate-50 p-2 text-sm text-slate-700">{a.notes}</p>}
            <FormError error={remove.error} />
            {canWrite && <StatusForm key={`${a.status}-${a.events.length}`} opts={opts} asset={a} />}
            <div>
              <h3 className="mb-2 text-sm font-semibold text-slate-900">Historial</h3>
              <ul className="space-y-1 text-sm">
                {a.events.map((e) => (
                  <li key={e.id} className="flex flex-wrap gap-x-2 text-slate-700">
                    <span className="text-xs text-slate-500">{formatDate(e.created_at)}</span>
                    <span>{eventText(e)}</span>
                    <span className="text-xs text-slate-500">{e.author_name ?? "Sistema"}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </AsyncState>
    </Card>
  );
}

// --- Panel ------------------------------------------------------------------------

export function AssetsPanel({
  accessToken,
  tenantId,
  canWrite,
  canManage,
}: {
  accessToken: string | null;
  tenantId: string;
  canWrite: boolean;
  canManage: boolean;
}) {
  const opts: Opts = { token: accessToken, tenantId };
  const [filters, setFilters] = useState<Filters>({ status: "", category: "", site: "", warranty: "", q: "", page: 1 });
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<AssetDetail | "new" | null>(null);
  const sites = useQuery({
    queryKey: ["sites-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(accessToken),
  });
  const siteList = sites.data?.items ?? [];

  return (
    <div className="space-y-6">
      <SummaryTiles opts={opts} onWarranty={(w) => setFilters({ ...filters, warranty: w, status: "", page: 1 })} />
      {editing !== null && (
        <AssetForm
          key={editing === "new" ? "new" : editing.id}
          opts={opts}
          sites={siteList}
          initial={editing === "new" ? null : editing}
          onDone={(id) => {
            setEditing(null);
            if (id) setSelected(id);
          }}
        />
      )}
      {selected && editing === null && (
        <AssetDetailCard
          opts={opts}
          assetId={selected}
          canWrite={canWrite}
          canManage={canManage}
          onEdit={(a) => setEditing(a)}
          onClose={() => setSelected(null)}
        />
      )}
      <AssetList
        opts={opts}
        sites={siteList}
        filters={filters}
        setFilters={setFilters}
        onSelect={(id) => {
          setEditing(null);
          setSelected(id);
        }}
        actions={
          canWrite && editing === null ? (
            <Button
              variant="secondary"
              onClick={() => {
                setSelected(null);
                setEditing("new");
              }}
            >
              Nuevo activo
            </Button>
          ) : undefined
        }
      />
    </div>
  );
}
