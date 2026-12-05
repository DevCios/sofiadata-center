"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type { ComplianceDevice, ComplianceReport, ComplianceStatus, Site } from "@/lib/types";
import { AsyncState, Button, Card } from "@/components/ui/primitives";

const STATUS: Record<ComplianceStatus, { label: string; tone: string }> = {
  compliant: { label: "Cumple", tone: "bg-emerald-50 text-emerald-700" },
  non_compliant: { label: "No cumple", tone: "bg-red-50 text-red-700" },
  stale: { label: "Escaneo antiguo", tone: "bg-amber-50 text-amber-800" },
  unknown: { label: "Sin datos", tone: "bg-slate-100 text-slate-700" },
};

const ORDER: ComplianceStatus[] = ["non_compliant", "stale", "unknown", "compliant"];

function StatusBadge({ status }: { status: ComplianceStatus }) {
  const s = STATUS[status];
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${s.tone}`}>{s.label}</span>;
}

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function csvCell(value: string | number | boolean | null): string {
  const text = value === null ? "" : String(value);
  // Neutralise spreadsheet formulas and quote every cell.
  const safe = /^[=+\-@]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

function downloadCsv(devices: ComplianceDevice[]) {
  const header = ["Equipo", "Sucursal", "Estado", "Pendientes", "Seguridad/críticas", "Reinicio", "Último escaneo", "Motivo"];
  const rows = devices.map((d) => [
    d.hostname,
    d.site_name ?? "",
    STATUS[d.status].label,
    d.pending_count,
    d.blocking_count,
    d.reboot_required ? "Sí" : "No",
    d.scanned_at ?? "",
    d.reasons.join(" "),
  ]);
  const csv = [header, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `cumplimiento-parches-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export function PatchCompliancePanel({ accessToken, tenantId }: { accessToken: string | null; tenantId: string }) {
  const opts = { token: accessToken, tenantId };
  const [siteId, setSiteId] = useState("");
  const [filter, setFilter] = useState<ComplianceStatus | "all">("all");

  const sitesQuery = useQuery({
    queryKey: ["sites-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(accessToken),
  });
  const reportQuery = useQuery({
    queryKey: ["patch-compliance", accessToken, tenantId, siteId],
    queryFn: () =>
      apiRequest<ComplianceReport>(
        siteId ? `/software/compliance?site_id=${encodeURIComponent(siteId)}` : "/software/compliance",
        opts
      ),
    enabled: Boolean(accessToken),
    refetchInterval: 60000,
  });

  const report = reportQuery.data;
  const devices = useMemo(() => {
    const list = report?.devices ?? [];
    const shown = filter === "all" ? list : list.filter((d) => d.status === filter);
    return [...shown].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  }, [report, filter]);

  return (
    <Card
      title="Cumplimiento de parches"
      description="Equipos Windows sin actualizaciones de seguridad o críticas pendientes, sin reinicio pendiente y con un escaneo de menos de 7 días."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Sucursal del informe"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            value={siteId}
            onChange={(e) => setSiteId(e.target.value)}
          >
            <option value="">Todas las sucursales</option>
            {(sitesQuery.data?.items ?? []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <Button variant="secondary" disabled={!report?.devices.length} onClick={() => report && downloadCsv(report.devices)}>
            Exportar CSV
          </Button>
        </div>
      }
    >
      <AsyncState
        loading={reportQuery.isLoading}
        error={reportQuery.error as Error | null}
        empty={report?.total === 0}
        emptyLabel="No hay equipos Windows activos en este alcance."
      >
        {report && (
          <div className="space-y-5">
            <div className="grid gap-3 sm:grid-cols-5">
              <div className="rounded-xl border border-slate-200 p-3" data-testid="compliance-percent">
                <p className="text-xs uppercase tracking-wide text-slate-500">Cumplimiento</p>
                <p className="text-2xl font-semibold text-slate-900">
                  {report.compliance_percent === null ? "—" : `${report.compliance_percent}%`}
                </p>
                <p className="text-xs text-slate-500">{report.total} equipos</p>
              </div>
              {(["compliant", "non_compliant", "stale", "unknown"] as ComplianceStatus[]).map((status) => (
                <button
                  key={status}
                  type="button"
                  aria-pressed={filter === status}
                  onClick={() => setFilter(filter === status ? "all" : status)}
                  className={`rounded-xl border p-3 text-left transition ${
                    filter === status ? "border-slate-900 ring-1 ring-slate-900" : "border-slate-200 hover:border-slate-400"
                  }`}
                >
                  <p className="text-xs uppercase tracking-wide text-slate-500">{STATUS[status].label}</p>
                  <p className="text-2xl font-semibold text-slate-900">{report.counts[status]}</p>
                </button>
              ))}
            </div>

            {report.sites.length > 1 && (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Sucursal</th>
                      <th className="py-2 pr-4">Equipos</th>
                      <th className="py-2 pr-4">Cumplen</th>
                      <th className="py-2 pr-4">No cumplen</th>
                      <th className="py-2 pr-4">Escaneo antiguo</th>
                      <th className="py-2 pr-4">Sin datos</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {report.sites.map((s) => (
                      <tr key={s.site_id ?? "none"}>
                        <td className="py-2 pr-4 font-medium text-slate-900">{s.site_name ?? "Sin sucursal"}</td>
                        <td className="py-2 pr-4">{s.total}</td>
                        <td className="py-2 pr-4">{s.counts.compliant}</td>
                        <td className="py-2 pr-4">{s.counts.non_compliant}</td>
                        <td className="py-2 pr-4">{s.counts.stale}</td>
                        <td className="py-2 pr-4">{s.counts.unknown}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="min-w-full text-sm" aria-label="Cumplimiento por equipo">
                <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                  <tr>
                    <th className="py-2 pr-4">Equipo</th>
                    <th className="py-2 pr-4">Sucursal</th>
                    <th className="py-2 pr-4">Estado</th>
                    <th className="py-2 pr-4">Pendientes</th>
                    <th className="py-2 pr-4">Último escaneo</th>
                    <th className="py-2 pr-4">Motivo</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {devices.map((d) => (
                    <tr key={d.device_id}>
                      <td className="py-2 pr-4 font-medium text-slate-900">{d.hostname}</td>
                      <td className="py-2 pr-4 text-slate-600">{d.site_name ?? "—"}</td>
                      <td className="py-2 pr-4">
                        <StatusBadge status={d.status} />
                      </td>
                      <td className="py-2 pr-4 text-slate-600">
                        {d.pending_count}
                        {d.blocking_count > 0 && <span className="text-red-700"> ({d.blocking_count} seg./crít.)</span>}
                      </td>
                      <td className="py-2 pr-4 text-slate-600">{formatDate(d.scanned_at)}</td>
                      <td className="py-2 pr-4 text-slate-600">{d.reasons.join(" ") || "—"}</td>
                    </tr>
                  ))}
                  {devices.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-4 text-center text-slate-500">
                        Ningún equipo con ese estado.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-slate-500">Generado: {formatDate(report.generated_at)}</p>
          </div>
        )}
      </AsyncState>
    </Card>
  );
}
