"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { clsx } from "clsx";
import { Download, Trash2 } from "lucide-react";
import { apiDownload, apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  PaginatedResponse,
  ReportFormat,
  ReportFrequency,
  ReportRun,
  ReportSchedule,
  ReportType,
  Site,
} from "@/lib/types";
import { AsyncState, Button, Card, Field, FormError, Input, selectClass } from "@/components/ui/primitives";

type Opts = { token: string | null; tenantId: string };

// Same mapping as the API (reporting/scope.py SOURCE_PERMISSION).
const REPORT_TYPES: Record<ReportType, { label: string; source: string }> = {
  availability: { label: "Disponibilidad", source: "devices:read" },
  patch_compliance: { label: "Cumplimiento de parches", source: "monitoring:read" },
  inventory: { label: "Inventario", source: "monitoring:read" },
  tickets_sla: { label: "Tickets y SLA", source: "tickets:read" },
};
const TYPES_WITH_PERIOD: ReportType[] = ["availability", "tickets_sla"];
const FREQUENCIES: Record<ReportFrequency, string> = { daily: "Diaria", weekly: "Semanal", monthly: "Mensual" };
const WEEKDAYS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Lima";
  } catch {
    return "America/Lima";
  }
}

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function useSites(opts: Opts) {
  return useQuery({
    queryKey: ["sites-all", opts.token, opts.tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(opts.token),
  });
}

// --- On-demand generation -----------------------------------------------------------

function GenerateForm({ opts, types, sites }: { opts: Opts; types: ReportType[]; sites: Site[] }) {
  const queryClient = useQueryClient();
  const [reportType, setReportType] = useState<ReportType>(types[0] ?? "inventory");
  const [format, setFormat] = useState<ReportFormat>("html");
  const [siteId, setSiteId] = useState("");
  const [periodDays, setPeriodDays] = useState(30);
  const [result, setResult] = useState<ReportRun | null>(null);
  const generate = useMutation({
    mutationFn: () =>
      apiRequest<ReportRun>("/reports/runs", {
        ...opts,
        method: "POST",
        body: {
          report_type: reportType,
          format,
          site_id: siteId || null,
          period_days: periodDays,
          timezone: browserTimezone(),
        },
      }),
    onSuccess: (run) => {
      setResult(run);
      queryClient.invalidateQueries({ queryKey: ["report-runs"] });
    },
  });

  return (
    <Card title="Generar reporte" description="El archivo queda guardado 90 días para descargarlo.">
      <form
        className="grid gap-3 md:grid-cols-5"
        onSubmit={(e) => {
          e.preventDefault();
          setResult(null);
          generate.mutate();
        }}
      >
        <Field label="Tipo de reporte">
          <select className={selectClass} value={reportType} onChange={(e) => setReportType(e.target.value as ReportType)}>
            {types.map((t) => (
              <option key={t} value={t}>
                {REPORT_TYPES[t].label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Formato">
          <select className={selectClass} value={format} onChange={(e) => setFormat(e.target.value as ReportFormat)}>
            <option value="html">HTML imprimible</option>
            <option value="csv">CSV</option>
          </select>
        </Field>
        <Field label="Sucursal">
          <select className={selectClass} value={siteId} onChange={(e) => setSiteId(e.target.value)}>
            <option value="">Todas mis sucursales</option>
            {sites.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Periodo (días)">
          <Input
            type="number"
            min={1}
            max={90}
            value={periodDays}
            disabled={!TYPES_WITH_PERIOD.includes(reportType)}
            onChange={(e) => setPeriodDays(Number(e.target.value))}
          />
        </Field>
        <div className="flex items-end">
          <Button type="submit" className="w-full" disabled={generate.isPending}>
            {generate.isPending ? "Generando…" : "Generar"}
          </Button>
        </div>
      </form>
      <div className="mt-3 space-y-2">
        <FormError error={generate.error} />
        {result && (
          <p
            role="status"
            className={clsx(
              "rounded-lg border p-2 text-sm",
              result.status === "completed"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-red-200 bg-red-50 text-red-700"
            )}
          >
            {result.status === "completed"
              ? `Reporte generado: ${result.title} (${result.row_count} filas).`
              : `No se pudo generar el reporte: ${result.error ?? "error desconocido"}`}
          </p>
        )}
      </div>
    </Card>
  );
}

// --- Generated runs -------------------------------------------------------------------

function RunsList({ opts, canManage }: { opts: Opts; canManage: boolean }) {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [downloadError, setDownloadError] = useState<unknown>(null);
  const runs = useQuery({
    queryKey: ["report-runs", opts.token, opts.tenantId, page],
    queryFn: () => apiRequest<PaginatedResponse<ReportRun>>(`/reports/runs?page=${page}&page_size=20`, opts),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiRequest<void>(`/reports/runs/${id}`, { ...opts, method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["report-runs"] }),
  });
  const download = async (run: ReportRun) => {
    setDownloadError(null);
    try {
      await apiDownload(`/reports/runs/${run.id}/download`, run.file_name, opts);
    } catch (err) {
      setDownloadError(err);
    }
  };
  const items = runs.data?.items ?? [];
  const totalPages = runs.data?.meta.total_pages ?? 1;

  return (
    <Card title="Reportes generados">
      <div className="space-y-2">
        <FormError error={downloadError ?? remove.error} />
        <AsyncState loading={runs.isLoading} error={runs.error} empty={items.length === 0} emptyLabel="Todavía no hay reportes generados.">
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Reporte</th>
                  <th className="py-2 pr-3">Alcance</th>
                  <th className="py-2 pr-3">Origen</th>
                  <th className="py-2 pr-3">Generado</th>
                  <th className="py-2 pr-3">Resultado</th>
                  <th className="py-2 pr-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((run) => (
                  <tr key={run.id}>
                    <td className="py-2 pr-3">
                      <p className="font-medium text-slate-900">{run.title}</p>
                      <p className="text-xs text-slate-500">
                        {run.format.toUpperCase()}
                        {run.period_days ? ` · últimos ${run.period_days} días` : ""}
                      </p>
                    </td>
                    <td className="py-2 pr-3 text-slate-700">{run.site_name ?? "Todas"}</td>
                    <td className="py-2 pr-3 text-slate-700">
                      {run.schedule_name ? `Programado: ${run.schedule_name}` : (run.requested_by_name ?? "A pedido")}
                    </td>
                    <td className="py-2 pr-3 text-slate-700">{formatDate(run.created_at)}</td>
                    <td className="py-2 pr-3">
                      {run.status === "completed" ? (
                        <span className="text-slate-700">
                          {run.row_count} filas · {formatSize(run.size_bytes)}
                        </span>
                      ) : (
                        <span className="text-red-700">Falló: {run.error}</span>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      <div className="flex justify-end gap-1">
                        {run.status === "completed" && (
                          <Button variant="secondary" className="px-2 py-1" onClick={() => download(run)} aria-label={`Descargar ${run.title}`}>
                            <Download className="h-4 w-4" /> Descargar
                          </Button>
                        )}
                        {canManage && (
                          <Button
                            variant="ghost"
                            className="px-2 py-1"
                            aria-label={`Eliminar ${run.title}`}
                            disabled={remove.isPending}
                            onClick={() => {
                              if (window.confirm("¿Eliminar este reporte generado?")) remove.mutate(run.id);
                            }}
                          >
                            <Trash2 className="h-4 w-4" />
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {totalPages > 1 && (
            <div className="flex items-center justify-end gap-2 pt-2 text-sm">
              <Button variant="secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                Anterior
              </Button>
              <span className="text-slate-600">
                Página {page} de {totalPages}
              </span>
              <Button variant="secondary" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                Siguiente
              </Button>
            </div>
          )}
        </AsyncState>
      </div>
    </Card>
  );
}

// --- Schedules ------------------------------------------------------------------------

type ScheduleDraft = {
  name: string;
  report_type: ReportType;
  format: ReportFormat;
  site_id: string;
  frequency: ReportFrequency;
  hour: number;
  weekday: number;
  day_of_month: number;
  timezone: string;
  enabled: boolean;
};

function scheduleText(s: ReportSchedule): string {
  const hour = `${String(s.hour).padStart(2, "0")}:00`;
  if (s.frequency === "daily") return `Cada día a las ${hour}`;
  if (s.frequency === "weekly") return `Cada ${(WEEKDAYS[s.weekday] ?? "").toLowerCase()} a las ${hour}`;
  return `El día ${s.day_of_month} de cada mes a las ${hour}`;
}

function ScheduleForm({
  opts,
  types,
  sites,
  initial,
  onDone,
}: {
  opts: Opts;
  types: ReportType[];
  sites: Site[];
  initial: ReportSchedule | null;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<ScheduleDraft>(() =>
    initial
      ? { ...initial, site_id: initial.site_id ?? "" }
      : {
          name: "",
          report_type: types[0] ?? "inventory",
          format: "html",
          site_id: "",
          frequency: "weekly",
          hour: 7,
          weekday: 0,
          day_of_month: 1,
          timezone: browserTimezone(),
          enabled: true,
        }
  );
  const set = <K extends keyof ScheduleDraft>(key: K, value: ScheduleDraft[K]) => setDraft((d) => ({ ...d, [key]: value }));
  const save = useMutation({
    mutationFn: () =>
      apiRequest<ReportSchedule>(initial ? `/reports/schedules/${initial.id}` : "/reports/schedules", {
        ...opts,
        method: initial ? "PUT" : "POST",
        body: { ...draft, site_id: draft.site_id || null },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["report-schedules"] });
      onDone();
    },
  });

  return (
    <form
      className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="grid gap-3 md:grid-cols-3">
        <Field label="Nombre">
          <Input value={draft.name} required minLength={2} maxLength={120} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <Field label="Tipo de reporte">
          <select className={selectClass} value={draft.report_type} onChange={(e) => set("report_type", e.target.value as ReportType)}>
            {types.map((t) => (
              <option key={t} value={t}>
                {REPORT_TYPES[t].label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Formato">
          <select className={selectClass} value={draft.format} onChange={(e) => set("format", e.target.value as ReportFormat)}>
            <option value="html">HTML imprimible</option>
            <option value="csv">CSV</option>
          </select>
        </Field>
        <Field label="Sucursal">
          <select className={selectClass} value={draft.site_id} onChange={(e) => set("site_id", e.target.value)}>
            <option value="">Todas</option>
            {sites.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Frecuencia">
          <select className={selectClass} value={draft.frequency} onChange={(e) => set("frequency", e.target.value as ReportFrequency)}>
            {(Object.keys(FREQUENCIES) as ReportFrequency[]).map((f) => (
              <option key={f} value={f}>
                {FREQUENCIES[f]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Hora local">
          <select className={selectClass} value={draft.hour} onChange={(e) => set("hour", Number(e.target.value))}>
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {String(h).padStart(2, "0")}:00
              </option>
            ))}
          </select>
        </Field>
        {draft.frequency === "weekly" && (
          <Field label="Día de la semana">
            <select className={selectClass} value={draft.weekday} onChange={(e) => set("weekday", Number(e.target.value))}>
              {WEEKDAYS.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </select>
          </Field>
        )}
        {draft.frequency === "monthly" && (
          <Field label="Día del mes">
            <Input type="number" min={1} max={28} value={draft.day_of_month} onChange={(e) => set("day_of_month", Number(e.target.value))} />
          </Field>
        )}
        <Field label="Zona horaria">
          <Input value={draft.timezone} required maxLength={64} onChange={(e) => set("timezone", e.target.value)} />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={draft.enabled} onChange={(e) => set("enabled", e.target.checked)} />
        Programación activa
      </label>
      <p className="text-xs text-slate-500">
        El reporte se genera con tus permisos y sucursales actuales; al guardar quedas como responsable de la programación.
      </p>
      <FormError error={save.error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {initial ? "Guardar cambios" : "Crear programación"}
        </Button>
        <Button type="button" variant="secondary" onClick={onDone}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}

function Schedules({
  opts,
  types,
  sites,
}: {
  opts: Opts;
  types: ReportType[];
  sites: Site[];
}) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<ReportSchedule | "new" | null>(null);
  const schedules = useQuery({
    queryKey: ["report-schedules", opts.token, opts.tenantId],
    queryFn: () => apiRequest<ReportSchedule[]>("/reports/schedules", opts),
    enabled: Boolean(opts.token),
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiRequest<void>(`/reports/schedules/${id}`, { ...opts, method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["report-schedules"] }),
  });
  const items = schedules.data ?? [];

  return (
    <Card
      title="Reportes programados"
      description="Celery Beat genera cada reporte una vez por periodo."
      actions={
        editing === null ? (
          <Button variant="secondary" onClick={() => setEditing("new")}>
            Nueva programación
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-3">
        {editing !== null && (
          <ScheduleForm
            key={editing === "new" ? "new" : editing.id}
            opts={opts}
            types={types}
            sites={sites}
           
            initial={editing === "new" ? null : editing}
            onDone={() => setEditing(null)}
          />
        )}
        <FormError error={remove.error} />
        <AsyncState loading={schedules.isLoading} error={schedules.error} empty={items.length === 0} emptyLabel="No hay reportes programados.">
          <ul className="divide-y divide-slate-100">
            {items.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="font-medium text-slate-900">
                    {s.name}{" "}
                    {!s.enabled && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">Inactiva</span>}
                  </p>
                  <p className="text-xs text-slate-500">
                    {REPORT_TYPES[s.report_type].label} · {s.format.toUpperCase()} · {s.site_name ?? "Todas las sucursales"} ·{" "}
                    {scheduleText(s)} ({s.timezone})
                  </p>
                  <p className="text-xs text-slate-500">
                    Próxima: {s.enabled ? formatDate(s.next_run_at) : "—"} · Responsable: {s.owner_name ?? "sin responsable"}
                    {s.last_run_at && ` · Última: ${formatDate(s.last_run_at)}`}
                  </p>
                  {s.last_error && <p className="text-xs text-red-700">Último error: {s.last_error}</p>}
                </div>
                <div className="flex gap-1">
                  <Button variant="secondary" className="px-2 py-1" onClick={() => setEditing(s)}>
                    Editar
                  </Button>
                  <Button
                    variant="ghost"
                    className="px-2 py-1"
                    aria-label={`Eliminar programación ${s.name}`}
                    disabled={remove.isPending}
                    onClick={() => {
                      if (window.confirm("¿Eliminar esta programación? Los reportes ya generados se conservan.")) remove.mutate(s.id);
                    }}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </AsyncState>
      </div>
    </Card>
  );
}

// --- Panel ----------------------------------------------------------------------------

export function ReportsPanel({
  accessToken,
  tenantId,
  hasPermission,
}: {
  accessToken: string | null;
  tenantId: string;
  hasPermission: (permission: string) => boolean;
}) {
  const opts: Opts = { token: accessToken, tenantId };
  const sites = useSites(opts);
  const types = (Object.keys(REPORT_TYPES) as ReportType[]).filter((t) => hasPermission(REPORT_TYPES[t].source));
  const siteList = sites.data?.items ?? [];

  if (types.length === 0) {
    return (
      <Card title="Reportes">
        <p className="text-sm text-slate-600">Tu rol no tiene acceso a ninguna fuente de datos de reportes.</p>
      </Card>
    );
  }
  return (
    <div className="space-y-6">
      <GenerateForm opts={opts} types={types} sites={siteList} />
      <RunsList opts={opts} canManage={hasPermission("reports:manage")} />
      {hasPermission("reports:manage") && <Schedules opts={opts} types={types} sites={siteList} />}
    </div>
  );
}
