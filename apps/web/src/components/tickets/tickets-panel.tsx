"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  DeviceItem,
  PaginatedResponse,
  ServiceDeskSettings,
  Site,
  SlaTarget,
  TicketAssignee,
  TicketDetail,
  TicketEventItem,
  TicketItem,
  TicketPriority,
  TicketStatus,
  TicketSummary,
} from "@/lib/types";
import { AsyncState, Button, Card, Field, FormError, Input, selectClass } from "@/components/ui/primitives";

type Opts = { token: string | null; tenantId: string };

const PRIORITIES: Record<TicketPriority, { label: string; tone: string }> = {
  critical: { label: "Crítica", tone: "bg-red-50 text-red-700" },
  high: { label: "Alta", tone: "bg-orange-50 text-orange-700" },
  medium: { label: "Media", tone: "bg-blue-50 text-blue-700" },
  low: { label: "Baja", tone: "bg-slate-100 text-slate-700" },
};
const PRIORITY_ORDER: TicketPriority[] = ["critical", "high", "medium", "low"];

const STATUSES: Record<TicketStatus, string> = {
  new: "Nuevo",
  in_progress: "En curso",
  on_hold: "En espera",
  resolved: "Resuelto",
  closed: "Cerrado",
};

// Same rules as the API (tickets/service.py TRANSITIONS).
const TRANSITIONS: Record<TicketStatus, TicketStatus[]> = {
  new: ["in_progress", "on_hold", "resolved"],
  in_progress: ["on_hold", "resolved"],
  on_hold: ["in_progress", "resolved"],
  resolved: ["in_progress", "closed"],
  closed: [],
};

const WEEKDAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];

const textareaClass =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600";

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function Pill({ tone, children }: { tone: string; children: React.ReactNode }) {
  return <span className={clsx("whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium", tone)}>{children}</span>;
}

function PriorityBadge({ priority }: { priority: TicketPriority }) {
  const p = PRIORITIES[priority];
  return <Pill tone={p.tone}>{p.label}</Pill>;
}

/** SLA state of a ticket as one badge: met, missed, paused or time left. */
export function SlaBadge({ ticket, now }: { ticket: TicketItem; now: number }) {
  const breached = ticket.response_breached || ticket.resolution_breached;
  if (ticket.status === "resolved" || ticket.status === "closed") {
    return breached ? <Pill tone="bg-red-50 text-red-700">SLA incumplido</Pill> : <Pill tone="bg-emerald-50 text-emerald-700">SLA cumplido</Pill>;
  }
  if (breached) return <Pill tone="bg-red-100 text-red-800">SLA vencido</Pill>;
  if (ticket.sla_paused) return <Pill tone="bg-slate-100 text-slate-600">SLA en pausa</Pill>;
  const due = ticket.first_responded_at ? ticket.resolution_due_at : ticket.response_due_at;
  const minutes = Math.round((new Date(due).getTime() - now) / 60000);
  const what = ticket.first_responded_at ? "Resolución" : "Respuesta";
  if (minutes <= 0) return <Pill tone="bg-red-100 text-red-800">{what} vencida</Pill>;
  const left = minutes < 60 ? `${minutes} min` : minutes < 2880 ? `${Math.floor(minutes / 60)} h` : `${Math.floor(minutes / 1440)} d`;
  return <Pill tone={minutes < 60 ? "bg-amber-50 text-amber-800" : "bg-slate-100 text-slate-700"}>{what} en {left}</Pill>;
}

function eventText(e: TicketEventItem): string {
  const d = e.data as Record<string, string | number | null | undefined>;
  switch (e.kind) {
    case "created":
      return d.source === "alert" ? "Ticket creado desde una alerta" : "Ticket creado";
    case "status_changed":
      return `Estado: ${STATUSES[d.from as TicketStatus] ?? d.from} → ${STATUSES[d.to as TicketStatus] ?? d.to}`;
    case "priority_changed":
      return `Prioridad: ${PRIORITIES[d.from as TicketPriority]?.label ?? d.from} → ${PRIORITIES[d.to as TicketPriority]?.label ?? d.to}`;
    case "assigned":
      return d.to ? "Asignación actualizada" : "Ticket sin asignar";
    case "updated":
      return "Datos del ticket actualizados";
    case "sla_breached":
      return `SLA de ${d.target === "response" ? "respuesta" : "resolución"} incumplido (nivel ${d.level})`;
    case "escalated":
      return "Escalado al responsable de la mesa de ayuda";
    default:
      return e.body;
  }
}

// --- Summary and list -------------------------------------------------------------

function SummaryTiles({ opts }: { opts: Opts }) {
  const summary = useQuery({
    queryKey: ["ticket-summary", opts.token, opts.tenantId],
    queryFn: () => apiRequest<TicketSummary>("/tickets/summary", opts),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const s = summary.data;
  const tiles = [
    { label: "Abiertos", value: s?.open, tone: "text-slate-900" },
    { label: "Sin asignar", value: s?.unassigned, tone: "text-amber-700" },
    { label: "SLA vencido", value: s?.breached, tone: "text-red-700" },
    { label: "Críticos", value: s?.by_priority.critical, tone: "text-red-700" },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
      {tiles.map((t) => (
        <div key={t.label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p className="text-xs text-slate-500">{t.label}</p>
          <p className={clsx("text-2xl font-semibold", t.tone)}>{t.value ?? "—"}</p>
        </div>
      ))}
    </div>
  );
}

type Filters = { status: string; priority: string; assignee: string; breached: boolean; q: string; page: number };

function TicketList({
  opts,
  selectedId,
  onSelect,
}: {
  opts: Opts;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [filters, setFilters] = useState<Filters>({ status: "open", priority: "", assignee: "", breached: false, q: "", page: 1 });
  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  const params = new URLSearchParams({ page: String(filters.page), page_size: "25" });
  if (filters.status) params.set("status", filters.status);
  if (filters.priority) params.set("priority", filters.priority);
  if (filters.assignee) params.set("assignee", filters.assignee);
  if (filters.breached) params.set("breached", "true");
  if (filters.q.trim()) params.set("q", filters.q.trim());
  const list = useQuery({
    queryKey: ["tickets", opts.token, opts.tenantId, params.toString()],
    queryFn: () => apiRequest<PaginatedResponse<TicketItem>>(`/tickets?${params.toString()}`, opts),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const now = list.dataUpdatedAt || 0;
  const meta = list.data?.meta;

  return (
    <Card title="Tickets" description="Ordenados por estado y vencimiento del SLA.">
      <div className="mb-4 grid gap-3 md:grid-cols-5">
        <Field label="Estado">
          <select className={selectClass} value={filters.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="open">Abiertos</option>
            <option value="">Todos</option>
            {Object.entries(STATUSES).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Prioridad">
          <select className={selectClass} value={filters.priority} onChange={(e) => set({ priority: e.target.value })}>
            <option value="">Todas</option>
            {PRIORITY_ORDER.map((p) => (
              <option key={p} value={p}>
                {PRIORITIES[p].label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Asignado">
          <select className={selectClass} value={filters.assignee} onChange={(e) => set({ assignee: e.target.value })}>
            <option value="">Todos</option>
            <option value="me">Asignados a mí</option>
            <option value="none">Sin asignar</option>
          </select>
        </Field>
        <Field label="Buscar">
          <Input placeholder="Número o título" value={filters.q} onChange={(e) => set({ q: e.target.value })} />
        </Field>
        <label className="flex items-end gap-2 pb-2 text-sm text-slate-700">
          <input type="checkbox" checked={filters.breached} onChange={(e) => set({ breached: e.target.checked })} />
          Solo SLA vencido
        </label>
      </div>
      <AsyncState
        loading={list.isLoading}
        error={list.error}
        empty={(list.data?.items.length ?? 0) === 0}
        emptyLabel="No hay tickets con estos filtros."
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2">#</th>
                <th className="py-2">Ticket</th>
                <th className="py-2">Prioridad</th>
                <th className="py-2">Estado</th>
                <th className="py-2">SLA</th>
                <th className="py-2">Asignado</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(list.data?.items ?? []).map((t) => (
                <tr
                  key={t.id}
                  className={clsx("cursor-pointer hover:bg-slate-50", selectedId === t.id && "bg-blue-50")}
                  onClick={() => onSelect(t.id)}
                >
                  <td className="py-2.5 font-mono text-xs text-slate-500">#{t.number}</td>
                  <td className="py-2.5">
                    <button type="button" className="text-left font-medium text-slate-900 hover:underline" onClick={() => onSelect(t.id)}>
                      {t.title}
                    </button>
                    <p className="text-xs text-slate-500">
                      {[t.site_name, t.device_name ?? t.network_device_name, t.source === "alert" ? "Desde alerta" : null]
                        .filter(Boolean)
                        .join(" · ") || "—"}
                    </p>
                  </td>
                  <td className="py-2.5">
                    <PriorityBadge priority={t.priority} />
                  </td>
                  <td className="py-2.5">{STATUSES[t.status]}</td>
                  <td className="py-2.5">
                    <SlaBadge ticket={t} now={now} />
                  </td>
                  <td className="py-2.5 text-slate-700">{t.assignee_name ?? "Sin asignar"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {meta && meta.total_pages > 1 && (
          <div className="mt-3 flex items-center justify-end gap-2 text-sm text-slate-600">
            <Button variant="secondary" disabled={filters.page <= 1} onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}>
              Anterior
            </Button>
            <span>
              Página {meta.page} de {meta.total_pages}
            </span>
            <Button
              variant="secondary"
              disabled={filters.page >= meta.total_pages}
              onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}
            >
              Siguiente
            </Button>
          </div>
        )}
      </AsyncState>
    </Card>
  );
}

// --- Create -----------------------------------------------------------------------

function CreateTicketCard({
  opts,
  assignees,
  onCreated,
  onCancel,
}: {
  opts: Opts;
  assignees: TicketAssignee[];
  onCreated: (t: TicketDetail) => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    title: "",
    description: "",
    priority: "medium" as TicketPriority,
    requester: "",
    site_id: "",
    device_id: "",
    assignee_user_id: "",
  });
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const sites = useQuery({
    queryKey: ["sites-all", opts.token, opts.tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(opts.token),
  });
  const devices = useQuery({
    queryKey: ["devices-all", opts.token, opts.tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", opts),
    enabled: Boolean(opts.token),
  });
  const deviceOptions = (devices.data?.items ?? []).filter(
    (d) => d.status !== "revoked" && (!form.site_id || d.site_id === form.site_id)
  );

  const create = useMutation({
    mutationFn: () =>
      apiRequest<TicketDetail>("/tickets", {
        ...opts,
        method: "POST",
        body: {
          title: form.title,
          description: form.description,
          priority: form.priority,
          requester: form.requester,
          site_id: form.site_id || null,
          device_id: form.device_id || null,
          assignee_user_id: form.assignee_user_id || null,
        },
      }),
    onSuccess: (t) => {
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["ticket-summary"] });
      onCreated(t);
    },
  });

  return (
    <Card title="Nuevo ticket" description="Los vencimientos del SLA se calculan según la prioridad y el calendario laboral.">
      <form
        className="grid gap-3 md:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (form.title.trim()) create.mutate();
        }}
      >
        <div className="md:col-span-2">
          <Field label="Título">
            <Input required maxLength={200} value={form.title} onChange={(e) => set({ title: e.target.value })} />
          </Field>
        </div>
        <div className="md:col-span-2">
          <Field label="Descripción">
            <textarea className={textareaClass} rows={3} value={form.description} onChange={(e) => set({ description: e.target.value })} />
          </Field>
        </div>
        <Field label="Prioridad">
          <select className={selectClass} value={form.priority} onChange={(e) => set({ priority: e.target.value as TicketPriority })}>
            {PRIORITY_ORDER.map((p) => (
              <option key={p} value={p}>
                {PRIORITIES[p].label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Solicitante">
          <Input maxLength={120} value={form.requester} onChange={(e) => set({ requester: e.target.value })} />
        </Field>
        <Field label="Sucursal">
          <select className={selectClass} value={form.site_id} onChange={(e) => set({ site_id: e.target.value, device_id: "" })}>
            <option value="">Sin sucursal</option>
            {(sites.data?.items ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Equipo afectado">
          <select className={selectClass} value={form.device_id} onChange={(e) => set({ device_id: e.target.value })}>
            <option value="">Ninguno</option>
            {deviceOptions.map((d) => (
              <option key={d.id} value={d.id}>
                {d.hostname}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Asignar a">
          <select className={selectClass} value={form.assignee_user_id} onChange={(e) => set({ assignee_user_id: e.target.value })}>
            <option value="">Sin asignar</option>
            {assignees.map((a) => (
              <option key={a.user_id} value={a.user_id}>
                {a.name}
              </option>
            ))}
          </select>
        </Field>
        <div className="flex items-end justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onCancel}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending || !form.title.trim()}>
            Crear ticket
          </Button>
        </div>
        <div className="md:col-span-2">
          <FormError error={create.error} />
        </div>
      </form>
    </Card>
  );
}

// --- Detail -----------------------------------------------------------------------

function TicketDetailCard({
  opts,
  ticketId,
  canWrite,
  assignees,
  onClose,
}: {
  opts: Opts;
  ticketId: string;
  canWrite: boolean;
  assignees: TicketAssignee[];
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [internal, setInternal] = useState(false);
  const detail = useQuery({
    queryKey: ["ticket", opts.token, opts.tenantId, ticketId],
    queryFn: () => apiRequest<TicketDetail>(`/tickets/${ticketId}`, opts),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const refresh = (t: TicketDetail) => {
    qc.setQueryData(["ticket", opts.token, opts.tenantId, ticketId], t);
    qc.invalidateQueries({ queryKey: ["tickets"] });
    qc.invalidateQueries({ queryKey: ["ticket-summary"] });
  };
  const update = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiRequest<TicketDetail>(`/tickets/${ticketId}`, { ...opts, method: "PATCH", body }),
    onSuccess: refresh,
  });
  const addComment = useMutation({
    mutationFn: () =>
      apiRequest<TicketDetail>(`/tickets/${ticketId}/comments`, {
        ...opts,
        method: "POST",
        body: { body: comment, internal },
      }),
    onSuccess: (t) => {
      setComment("");
      setInternal(false);
      refresh(t);
    },
  });

  const t = detail.data;
  const editable = canWrite && t !== undefined && t.status !== "closed";
  const assigneeOptions = [...assignees];
  if (t?.assignee_user_id && !assignees.some((a) => a.user_id === t.assignee_user_id)) {
    assigneeOptions.push({ user_id: t.assignee_user_id, name: t.assignee_name ?? "Usuario", email: "", role_code: "" });
  }

  return (
    <Card
      title={t ? `#${t.number} · ${t.title}` : "Ticket"}
      actions={
        <Button variant="ghost" onClick={onClose}>
          Cerrar detalle
        </Button>
      }
    >
      <AsyncState loading={detail.isLoading} error={detail.error} empty={!t}>
        {t && (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-2">
              <PriorityBadge priority={t.priority} />
              <Pill tone="bg-slate-100 text-slate-700">{STATUSES[t.status]}</Pill>
              <SlaBadge ticket={t} now={detail.dataUpdatedAt || 0} />
              {t.escalation_level > 0 && <Pill tone="bg-red-50 text-red-700">Escalado · nivel {t.escalation_level}</Pill>}
              {t.source === "alert" && (
                <Pill tone="bg-violet-50 text-violet-700">Alerta {t.alert_status ? `(${t.alert_status})` : "eliminada"}</Pill>
              )}
            </div>
            {t.description && <p className="whitespace-pre-wrap text-sm text-slate-700">{t.description}</p>}
            <dl className="grid gap-x-6 gap-y-2 text-sm md:grid-cols-3">
              {[
                ["Solicitante", t.requester || "—"],
                ["Sucursal", t.site_name ?? "—"],
                ["Equipo", t.device_name ?? t.network_device_name ?? "—"],
                ["Respuesta vence", formatDate(t.response_due_at)],
                ["Resolución vence", formatDate(t.resolution_due_at)],
                ["Primera respuesta", formatDate(t.first_responded_at)],
                ["Creado", formatDate(t.created_at)],
                ["Resuelto", formatDate(t.resolved_at)],
                ["Cerrado", formatDate(t.closed_at)],
              ].map(([k, v]) => (
                <div key={k}>
                  <dt className="text-xs text-slate-500">{k}</dt>
                  <dd className="text-slate-900">{v}</dd>
                </div>
              ))}
            </dl>

            {canWrite && (
              <div className="grid gap-3 md:grid-cols-3">
                <Field label="Cambiar estado">
                  <select
                    className={selectClass}
                    disabled={!editable || update.isPending}
                    value={t.status}
                    onChange={(e) => update.mutate({ status: e.target.value })}
                  >
                    <option value={t.status}>{STATUSES[t.status]}</option>
                    {TRANSITIONS[t.status].map((s) => (
                      <option key={s} value={s}>
                        {STATUSES[s]}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Cambiar prioridad">
                  <select
                    className={selectClass}
                    disabled={!editable || update.isPending}
                    value={t.priority}
                    onChange={(e) => update.mutate({ priority: e.target.value })}
                  >
                    {PRIORITY_ORDER.map((p) => (
                      <option key={p} value={p}>
                        {PRIORITIES[p].label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Asignado a">
                  <select
                    className={selectClass}
                    disabled={!editable || update.isPending}
                    value={t.assignee_user_id ?? ""}
                    onChange={(e) => update.mutate({ assignee_user_id: e.target.value || null })}
                  >
                    <option value="">Sin asignar</option>
                    {assigneeOptions.map((a) => (
                      <option key={a.user_id} value={a.user_id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            )}
            <FormError error={update.error} />

            <div>
              <h3 className="mb-2 text-sm font-semibold text-slate-900">Historial</h3>
              <ol className="space-y-2">
                {t.events.map((e) => (
                  <li
                    key={e.id}
                    className={clsx(
                      "rounded-lg border p-3 text-sm",
                      e.kind === "internal_note"
                        ? "border-amber-200 bg-amber-50"
                        : e.kind === "comment"
                          ? "border-slate-200 bg-white"
                          : "border-transparent bg-slate-50 text-slate-600"
                    )}
                  >
                    <p className="text-xs text-slate-500">
                      {formatDate(e.created_at)} · {e.author_name ?? "Sistema"}
                      {e.kind === "internal_note" && " · Nota interna"}
                    </p>
                    <p className="whitespace-pre-wrap">{eventText(e)}</p>
                  </li>
                ))}
              </ol>
            </div>

            {editable && (
              <form
                className="space-y-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (comment.trim()) addComment.mutate();
                }}
              >
                <Field label="Comentario">
                  <textarea className={textareaClass} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
                </Field>
                <div className="flex items-center justify-between gap-2">
                  <label className="flex items-center gap-2 text-sm text-slate-700">
                    <input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} />
                    Nota interna (no cuenta como respuesta al solicitante)
                  </label>
                  <Button type="submit" disabled={addComment.isPending || !comment.trim()}>
                    Agregar comentario
                  </Button>
                </div>
                <FormError error={addComment.error} />
              </form>
            )}
          </div>
        )}
      </AsyncState>
    </Card>
  );
}

// --- Settings ---------------------------------------------------------------------

function SettingsForm({
  opts,
  initial,
  assignees,
}: {
  opts: Opts;
  initial: ServiceDeskSettings;
  assignees: TicketAssignee[];
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ ...initial, holidaysText: initial.holidays.join("\n") });
  const set = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const setTarget = (p: TicketPriority, patch: Partial<SlaTarget>) =>
    setForm((f) => ({ ...f, targets: { ...f.targets, [p]: { ...f.targets[p], ...patch } } }));

  const save = useMutation({
    mutationFn: () =>
      apiRequest<ServiceDeskSettings>("/service-desk/settings", {
        ...opts,
        method: "PUT",
        body: {
          timezone: form.timezone,
          workdays: form.workdays,
          business_start: form.business_start,
          business_end: form.business_end,
          holidays: form.holidaysText
            .split(/[\s,]+/)
            .map((d) => d.trim())
            .filter(Boolean),
          targets: form.targets,
          auto_ticket_critical_alerts: form.auto_ticket_critical_alerts,
          escalation_user_id: form.escalation_user_id || null,
        },
      }),
    onSuccess: (s) => qc.setQueryData(["service-desk-settings", opts.token, opts.tenantId], s),
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Zona horaria (IANA)">
          <Input value={form.timezone} onChange={(e) => set({ timezone: e.target.value })} placeholder="America/Lima" />
        </Field>
        <Field label="Inicio de jornada">
          <Input type="time" value={form.business_start} onChange={(e) => set({ business_start: e.target.value })} />
        </Field>
        <Field label="Fin de jornada">
          <Input type="time" value={form.business_end} onChange={(e) => set({ business_end: e.target.value })} />
        </Field>
      </div>
      <fieldset>
        <legend className="mb-1 text-xs font-medium text-slate-600">Días laborables</legend>
        <div className="flex flex-wrap gap-3">
          {WEEKDAYS.map((label, day) => (
            <label key={label} className="flex items-center gap-1 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.workdays.includes(day)}
                onChange={(e) =>
                  set({
                    workdays: e.target.checked
                      ? [...form.workdays, day].sort((a, b) => a - b)
                      : form.workdays.filter((d) => d !== day),
                  })
                }
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <Field label="Feriados (AAAA-MM-DD, uno por línea)">
        <textarea
          className={textareaClass}
          rows={3}
          value={form.holidaysText}
          onChange={(e) => set({ holidaysText: e.target.value })}
        />
      </Field>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
            <tr>
              <th className="py-2">Prioridad</th>
              <th className="py-2">Respuesta (min)</th>
              <th className="py-2">Resolución (min)</th>
              <th className="py-2">Calendario</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {PRIORITY_ORDER.map((p) => (
              <tr key={p}>
                <td className="py-2">
                  <PriorityBadge priority={p} />
                </td>
                <td className="py-2 pr-2">
                  <Input
                    type="number"
                    min={1}
                    aria-label={`Respuesta ${PRIORITIES[p].label}`}
                    value={form.targets[p].response_minutes}
                    onChange={(e) => setTarget(p, { response_minutes: Number(e.target.value) })}
                  />
                </td>
                <td className="py-2 pr-2">
                  <Input
                    type="number"
                    min={1}
                    aria-label={`Resolución ${PRIORITIES[p].label}`}
                    value={form.targets[p].resolution_minutes}
                    onChange={(e) => setTarget(p, { resolution_minutes: Number(e.target.value) })}
                  />
                </td>
                <td className="py-2">
                  <select
                    className={selectClass}
                    aria-label={`Calendario ${PRIORITIES[p].label}`}
                    value={form.targets[p].calendar}
                    onChange={(e) => setTarget(p, { calendar: e.target.value as SlaTarget["calendar"] })}
                  >
                    <option value="business">Horario laboral</option>
                    <option value="24x7">24x7</option>
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Escalar SLA vencidos a">
          <select
            className={selectClass}
            value={form.escalation_user_id ?? ""}
            onChange={(e) => set({ escalation_user_id: e.target.value || null })}
          >
            <option value="">Nadie (solo marcar)</option>
            {assignees.map((a) => (
              <option key={a.user_id} value={a.user_id}>
                {a.name}
              </option>
            ))}
          </select>
        </Field>
        <label className="flex items-end gap-2 pb-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={form.auto_ticket_critical_alerts}
            onChange={(e) => set({ auto_ticket_critical_alerts: e.target.checked })}
          />
          Abrir tickets automáticamente para alertas críticas nuevas
        </label>
      </div>
      <FormError error={save.error} />
      <div className="flex items-center justify-end gap-3">
        {save.isSuccess && <span className="text-sm text-emerald-700">Configuración guardada.</span>}
        <Button type="submit" disabled={save.isPending}>
          Guardar configuración
        </Button>
      </div>
    </form>
  );
}

function SettingsCard({ opts, assignees }: { opts: Opts; assignees: TicketAssignee[] }) {
  const [open, setOpen] = useState(false);
  const settings = useQuery({
    queryKey: ["service-desk-settings", opts.token, opts.tenantId],
    queryFn: () => apiRequest<ServiceDeskSettings>("/service-desk/settings", opts),
    enabled: Boolean(opts.token) && open,
  });
  return (
    <Card
      title="Configuración de la mesa de ayuda"
      description="Calendario laboral, feriados, objetivos de SLA por prioridad, escalamiento y tickets automáticos."
      actions={
        <Button variant="secondary" onClick={() => setOpen((o) => !o)}>
          {open ? "Ocultar" : "Configurar SLA"}
        </Button>
      }
    >
      {open ? (
        <AsyncState loading={settings.isLoading} error={settings.error} empty={!settings.data}>
          {settings.data && (
            <SettingsForm opts={opts} initial={settings.data} assignees={assignees} />
          )}
        </AsyncState>
      ) : (
        <p className="text-sm text-slate-600">
          Los plazos en horario laboral solo corren en días y horas hábiles de la zona horaria configurada; los
          tickets en espera detienen el reloj del SLA.
        </p>
      )}
    </Card>
  );
}

// --- Panel ------------------------------------------------------------------------

export function TicketsPanel({
  accessToken,
  tenantId,
  canWrite,
  canManage,
  focusTicketId = null,
}: {
  accessToken: string | null;
  tenantId: string;
  canWrite: boolean;
  canManage: boolean;
  focusTicketId?: string | null;
}) {
  const opts: Opts = { token: accessToken, tenantId };
  const [selected, setSelected] = useState<string | null>(focusTicketId);
  const [creating, setCreating] = useState(false);
  const assignees = useQuery({
    queryKey: ["ticket-assignees", accessToken, tenantId],
    queryFn: () => apiRequest<TicketAssignee[]>("/tickets/assignees", opts),
    enabled: Boolean(accessToken),
  });
  const people = assignees.data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Mesa de ayuda</h1>
          <p className="text-sm text-slate-500">Tickets con SLA, escalamiento y vínculo con alertas y equipos.</p>
        </div>
        {canWrite && !creating && <Button onClick={() => setCreating(true)}>Nuevo ticket</Button>}
      </div>
      <SummaryTiles opts={opts} />
      {creating && (
        <CreateTicketCard
          opts={opts}
          assignees={people}
          onCancel={() => setCreating(false)}
          onCreated={(t) => {
            setCreating(false);
            setSelected(t.id);
          }}
        />
      )}
      {selected && (
        <TicketDetailCard
          key={selected}
          opts={opts}
          ticketId={selected}
          canWrite={canWrite}
          assignees={people}
          onClose={() => setSelected(null)}
        />
      )}
      <TicketList opts={opts} selectedId={selected} onSelect={setSelected} />
      {canManage && <SettingsCard opts={opts} assignees={people} />}
    </div>
  );
}
