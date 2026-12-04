"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiClientError, apiRequest, apiRequestAll } from "@/lib/api-client";
import type { DeviceInventoryItem, DeviceItem, DevicePatchStateItem } from "@/lib/types";
import { AsyncState, Card, Input } from "@/components/ui/primitives";

/** Returns null instead of throwing when the device has not reported yet (404). */
async function fetchOrNull<T>(path: string, token: string | null, tenantId: string): Promise<T | null> {
  try {
    return await apiRequest<T>(path, { token, tenantId });
  } catch (err) {
    if (err instanceof ApiClientError && err.status === 404) {
      return null;
    }
    throw err;
  }
}

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function formatSize(bytes: number): string {
  if (bytes <= 0) return "—";
  const mb = bytes / (1024 * 1024);
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`;
}

export function DeviceSoftwarePanel({
  accessToken,
  tenantId,
}: {
  accessToken: string | null;
  tenantId: string;
}) {
  const [deviceId, setDeviceId] = useState("");
  const [filter, setFilter] = useState("");

  // Every device of the tenant, not only the first page.
  const devicesQuery = useQuery({
    queryKey: ["devices-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", { token: accessToken, tenantId }),
    enabled: Boolean(accessToken),
  });
  const devices = devicesQuery.data?.items ?? [];

  const inventoryQuery = useQuery({
    queryKey: ["device-inventory", accessToken, tenantId, deviceId],
    queryFn: () =>
      fetchOrNull<DeviceInventoryItem>(`/devices/${deviceId}/inventory`, accessToken, tenantId),
    enabled: Boolean(accessToken) && Boolean(deviceId),
  });

  const patchesQuery = useQuery({
    queryKey: ["device-patches", accessToken, tenantId, deviceId],
    queryFn: () =>
      fetchOrNull<DevicePatchStateItem>(`/devices/${deviceId}/patches`, accessToken, tenantId),
    enabled: Boolean(accessToken) && Boolean(deviceId),
  });

  const software = useMemo(() => {
    const items = inventoryQuery.data?.software ?? [];
    const needle = filter.trim().toLowerCase();
    if (!needle) return items;
    return items.filter(
      (s) =>
        (s.name ?? "").toLowerCase().includes(needle) ||
        (s.publisher ?? "").toLowerCase().includes(needle)
    );
  }, [inventoryQuery.data, filter]);

  const patches = patchesQuery.data;

  return (
    <div className="space-y-6">
      <Card title="Software y Parches" description="Inventario de aplicaciones y estado de Windows Update por equipo">
        <div className="flex flex-wrap items-center gap-3">
          <label htmlFor="software-device" className="text-xs font-medium text-slate-500">
            Equipo:
          </label>
          <select
            id="software-device"
            value={deviceId}
            onChange={(e) => setDeviceId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900"
          >
            <option value="">
              {devicesQuery.isLoading ? "Cargando equipos..." : "Selecciona un equipo"}
            </option>
            {devices.map((d) => (
              <option key={d.id} value={d.id}>
                {d.hostname} ({d.status})
              </option>
            ))}
          </select>
        </div>
      </Card>

      {deviceId && (
        <>
          <Card
            title="Actualizaciones de Windows"
            description={`Último escaneo: ${formatDate(patches?.scanned_at ?? null)}`}
          >
            <AsyncState
              loading={patchesQuery.isLoading}
              error={patchesQuery.error}
              empty={!patches}
              emptyLabel="El equipo aún no ha reportado su estado de Windows Update."
            >
              {patches && (
                <div className="space-y-4">
                  <div className="flex flex-wrap gap-6 text-sm">
                    <p>
                      <span className="text-slate-500">Pendientes: </span>
                      <span className="font-semibold text-slate-900">{patches.pending_count}</span>
                    </p>
                    <p>
                      <span className="text-slate-500">Instaladas: </span>
                      <span className="font-semibold text-slate-900">{patches.installed.length}</span>
                    </p>
                    <p>
                      <span className="text-slate-500">Reinicio pendiente: </span>
                      <span
                        className={
                          patches.reboot_required ? "font-semibold text-amber-700" : "font-semibold text-slate-900"
                        }
                      >
                        {patches.reboot_required ? "Sí" : "No"}
                      </span>
                    </p>
                  </div>
                  {patches.last_error && (
                    <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                      El último escaneo falló ({formatDate(patches.last_error_at)}): {patches.last_error}
                    </div>
                  )}
                  {patches.pending.length > 0 && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">KB</th>
                            <th className="py-2">Título</th>
                            <th className="py-2">Clasificación</th>
                            <th className="py-2">Severidad</th>
                            <th className="py-2">Tamaño</th>
                            <th className="py-2">Reinicio</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {patches.pending.map((p, i) => (
                            <tr key={`${p.update_id ?? p.kb ?? "upd"}-${i}`}>
                              <td className="py-2.5 font-mono text-xs">{p.kb ?? "—"}</td>
                              <td className="py-2.5">{p.title}</td>
                              <td className="py-2.5 text-xs">{p.classification ?? "—"}</td>
                              <td className="py-2.5 text-xs">{p.severity || "—"}</td>
                              <td className="py-2.5 font-mono text-xs">{formatSize(p.size_bytes)}</td>
                              <td className="py-2.5 text-xs">{p.reboot_required ? "Sí" : "No"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </AsyncState>
          </Card>

          <Card
            title="Software instalado"
            description={`Inventario: ${formatDate(inventoryQuery.data?.collected_at ?? null)}`}
            actions={
              <Input
                aria-label="Filtrar software"
                placeholder="Filtrar por nombre o editor"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                className="max-w-xs"
              />
            }
          >
            <AsyncState
              loading={inventoryQuery.isLoading}
              error={inventoryQuery.error}
              empty={software.length === 0}
              emptyLabel={
                inventoryQuery.data
                  ? "No hay software que coincida."
                  : "El equipo aún no ha reportado su inventario."
              }
            >
              <p className="mb-2 text-xs text-slate-500">
                {software.length} de {inventoryQuery.data?.software.length ?? 0} aplicaciones
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2">Nombre</th>
                      <th className="py-2">Versión</th>
                      <th className="py-2">Editor</th>
                      <th className="py-2">Instalado</th>
                      <th className="py-2">Arq.</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {software.map((s) => (
                      <tr key={`${s.name}-${s.version}-${s.architecture}`}>
                        <td className="py-2.5 font-medium">{s.name}</td>
                        <td className="py-2.5 font-mono text-xs">{s.version || "—"}</td>
                        <td className="py-2.5 text-xs">{s.publisher || "—"}</td>
                        <td className="py-2.5 text-xs">{s.install_date || "—"}</td>
                        <td className="py-2.5 text-xs">{s.architecture || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </AsyncState>
          </Card>
        </>
      )}
    </div>
  );
}
