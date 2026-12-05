"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  DeviceItem,
  NetworkCredential,
  NetworkDevice,
  NetworkDeviceDetail,
  NetworkEffectiveStatus,
  NetworkKind,
  NetworkProbe,
  NetworkSample,
  Site,
} from "@/lib/types";
import { AsyncState, Button, Card, Input } from "@/components/ui/primitives";

type Opts = { token: string | null; tenantId: string };

const KINDS: Record<NetworkKind, string> = {
  router: "Router",
  switch: "Switch",
  firewall: "Firewall",
  access_point: "Punto de acceso",
  printer: "Impresora",
  ups: "UPS",
  other: "Otro",
};

const STATUS: Record<NetworkEffectiveStatus, { label: string; tone: string }> = {
  up: { label: "En línea", tone: "bg-emerald-50 text-emerald-700" },
  down: { label: "Caído", tone: "bg-red-50 text-red-700" },
  unknown: { label: "Sin datos", tone: "bg-slate-100 text-slate-700" },
  no_probe: { label: "Sin sonda", tone: "bg-amber-50 text-amber-800" },
  disabled: { label: "Desactivado", tone: "bg-slate-100 text-slate-500" },
};

const selectClass =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-1 focus:ring-blue-600";

function Badge({ status }: { status: NetworkEffectiveStatus }) {
  const s = STATUS[status] ?? STATUS.unknown;
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${s.tone}`}>{s.label}</span>;
}

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

function formatUptime(seconds: number | null): string {
  if (seconds === null) return "—";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return d > 0 ? `${d} d ${h} h` : `${h} h ${m} min`;
}

function formatSpeed(bps: number): string {
  if (!bps) return "—";
  if (bps >= 1e9) return `${(bps / 1e9).toFixed(bps % 1e9 ? 1 : 0)} Gb/s`;
  if (bps >= 1e6) return `${Math.round(bps / 1e6)} Mb/s`;
  return `${Math.round(bps / 1e3)} kb/s`;
}

function errorText(error: unknown): string | null {
  return error instanceof Error ? error.message : null;
}

function FormError({ error }: { error: unknown }) {
  const text = errorText(error);
  return text ? (
    <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2 text-sm text-red-700">
      {text}
    </p>
  ) : null;
}

/** Label tied to its control by id, so the accessible name is the label only
 * (a wrapping label would also include a select's option texts). */
function Field({ label, children }: { label: string; children: React.ReactElement<{ id?: string }> }) {
  const id = React.useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-xs font-medium text-slate-600">
        {label}
      </label>
      {React.cloneElement(children, { id })}
    </div>
  );
}

// --- Probes -------------------------------------------------------------------

function ProbesCard({ opts, canWrite, sites }: { opts: Opts; canWrite: boolean; sites: Site[] }) {
  const qc = useQueryClient();
  const [deviceId, setDeviceId] = useState("");
  const probes = useQuery({
    queryKey: ["network-probes", opts.token, opts.tenantId],
    queryFn: () => apiRequest<NetworkProbe[]>("/network/probes", opts),
    enabled: Boolean(opts.token),
  });
  const devices = useQuery({
    queryKey: ["devices-all", opts.token, opts.tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", opts),
    enabled: Boolean(opts.token) && canWrite,
  });
  const probeDeviceIds = new Set((probes.data ?? []).map((p) => p.device_id));
  const candidates = (devices.data?.items ?? []).filter(
    (d) => d.status !== "revoked" && d.site_id && !probeDeviceIds.has(d.id)
  );
  const siteName = (id: string | null) => sites.find((s) => s.id === id)?.name ?? "—";

  const create = useMutation({
    mutationFn: () => apiRequest<NetworkProbe>("/network/probes", { ...opts, method: "POST", body: { device_id: deviceId } }),
    onSuccess: () => {
      setDeviceId("");
      qc.invalidateQueries({ queryKey: ["network-probes"] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiRequest<void>(`/network/probes/${id}`, { ...opts, method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["network-probes"] }),
  });

  return (
    <Card
      title="Sondas de red"
      description="Agentes Windows (0.7.0 o superior) que sondean por ICMP y SNMP los equipos de red de su sucursal."
    >
      {canWrite && (
        <form
          className="mb-4 flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (deviceId) create.mutate();
          }}
        >
          <div className="min-w-64 flex-1">
            <Field label="Equipo que actuará como sonda">
              <select className={selectClass} value={deviceId} onChange={(e) => setDeviceId(e.target.value)}>
                <option value="">Selecciona un equipo…</option>
                {candidates.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.hostname} — {siteName(d.site_id)} (agente {d.agent_version || "?"})
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <Button type="submit" disabled={!deviceId || create.isPending}>
            Designar sonda
          </Button>
          <div className="w-full">
            <FormError error={create.error} />
          </div>
        </form>
      )}
      <AsyncState
        loading={probes.isLoading}
        error={probes.error}
        empty={(probes.data?.length ?? 0) === 0}
        emptyLabel="Aún no hay sondas. Designa un agente de cada sucursal a monitorear."
      >
        <table className="w-full text-left text-sm" aria-label="Sondas de red">
          <thead className="text-xs uppercase text-slate-500">
            <tr>
              <th className="py-2">Equipo</th>
              <th className="py-2">Sucursal</th>
              <th className="py-2">Agente</th>
              <th className="py-2">Objetivos</th>
              <th className="py-2">Último contacto</th>
              {canWrite && <th className="py-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(probes.data ?? []).map((p) => (
              <tr key={p.id}>
                <td className="py-2.5 font-medium">{p.hostname}</td>
                <td className="py-2.5">{p.site_name ?? "—"}</td>
                <td className="py-2.5">
                  {p.agent_version || "?"}
                  {!p.supported && (
                    <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-800">
                      requiere 0.7.0
                    </span>
                  )}
                </td>
                <td className="py-2.5">{p.target_count}</td>
                <td className="py-2.5">{formatDate(p.last_seen_at)}</td>
                {canWrite && (
                  <td className="py-2.5 text-right">
                    <Button
                      variant="ghost"
                      disabled={remove.isPending}
                      onClick={() => {
                        if (window.confirm(`¿Quitar la sonda ${p.hostname}?`)) remove.mutate(p.id);
                      }}
                    >
                      Quitar
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <FormError error={remove.error} />
      </AsyncState>
    </Card>
  );
}

// --- Credentials --------------------------------------------------------------

const EMPTY_CRED = {
  name: "",
  snmp_version: "v2c" as "v2c" | "v3",
  community: "",
  username: "",
  security_level: "authPriv",
  auth_protocol: "SHA256",
  auth_password: "",
  priv_protocol: "AES",
  priv_password: "",
};

function CredentialsCard({ opts, canWrite }: { opts: Opts; canWrite: boolean }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(EMPTY_CRED);
  const set = (patch: Partial<typeof EMPTY_CRED>) => setForm((f) => ({ ...f, ...patch }));
  const creds = useQuery({
    queryKey: ["network-credentials", opts.token, opts.tenantId],
    queryFn: () => apiRequest<NetworkCredential[]>("/network/credentials", opts),
    enabled: Boolean(opts.token),
  });
  const create = useMutation({
    mutationFn: () => {
      const body =
        form.snmp_version === "v2c"
          ? { name: form.name, snmp_version: "v2c", community: form.community }
          : {
              name: form.name,
              snmp_version: "v3",
              username: form.username,
              security_level: form.security_level,
              auth_protocol: form.auth_protocol,
              auth_password: form.auth_password,
              ...(form.security_level === "authPriv"
                ? { priv_protocol: form.priv_protocol, priv_password: form.priv_password }
                : {}),
            };
      return apiRequest<NetworkCredential>("/network/credentials", { ...opts, method: "POST", body });
    },
    onSuccess: () => {
      setForm(EMPTY_CRED); // secrets never stay in memory after saving
      qc.invalidateQueries({ queryKey: ["network-credentials"] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiRequest<void>(`/network/credentials/${id}`, { ...opts, method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["network-credentials"] }),
  });

  return (
    <Card
      title="Credenciales SNMP"
      description="Solo lectura. Las claves se cifran en el servidor y nunca se vuelven a mostrar."
    >
      {canWrite && (
        <form
          className="mb-4 grid gap-3 md:grid-cols-4"
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <Field label="Nombre">
            <Input value={form.name} onChange={(e) => set({ name: e.target.value })} maxLength={120} required />
          </Field>
          <Field label="Versión">
            <select
              className={selectClass}
              value={form.snmp_version}
              onChange={(e) => set({ snmp_version: e.target.value as "v2c" | "v3" })}
            >
              <option value="v2c">SNMP v2c</option>
              <option value="v3">SNMP v3</option>
            </select>
          </Field>
          {form.snmp_version === "v2c" ? (
            <Field label="Comunidad">
              <Input
                type="password"
                autoComplete="new-password"
                value={form.community}
                onChange={(e) => set({ community: e.target.value })}
                maxLength={128}
                required
              />
            </Field>
          ) : (
            <>
              <Field label="Usuario">
                <Input value={form.username} onChange={(e) => set({ username: e.target.value })} maxLength={64} required />
              </Field>
              <Field label="Nivel de seguridad">
                <select
                  className={selectClass}
                  value={form.security_level}
                  onChange={(e) => set({ security_level: e.target.value })}
                >
                  <option value="authPriv">Autenticación y cifrado (authPriv)</option>
                  <option value="authNoPriv">Solo autenticación (authNoPriv)</option>
                </select>
              </Field>
              <Field label="Autenticación">
                <select
                  className={selectClass}
                  value={form.auth_protocol}
                  onChange={(e) => set({ auth_protocol: e.target.value })}
                >
                  <option value="SHA">SHA</option>
                  <option value="SHA256">SHA-256</option>
                  <option value="SHA512">SHA-512</option>
                </select>
              </Field>
              <Field label="Clave de autenticación (mín. 8)">
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={form.auth_password}
                  onChange={(e) => set({ auth_password: e.target.value })}
                  minLength={8}
                  maxLength={128}
                  required
                />
              </Field>
              {form.security_level === "authPriv" && (
                <>
                  <Field label="Cifrado">
                    <select
                      className={selectClass}
                      value={form.priv_protocol}
                      onChange={(e) => set({ priv_protocol: e.target.value })}
                    >
                      <option value="AES">AES-128</option>
                      <option value="AES256">AES-256</option>
                    </select>
                  </Field>
                  <Field label="Clave de cifrado (mín. 8)">
                    <Input
                      type="password"
                      autoComplete="new-password"
                      value={form.priv_password}
                      onChange={(e) => set({ priv_password: e.target.value })}
                      minLength={8}
                      maxLength={128}
                      required
                    />
                  </Field>
                </>
              )}
            </>
          )}
          <div className="flex items-end">
            <Button type="submit" disabled={create.isPending}>
              Guardar credencial
            </Button>
          </div>
          <div className="md:col-span-4">
            <FormError error={create.error} />
          </div>
        </form>
      )}
      <AsyncState
        loading={creds.isLoading}
        error={creds.error}
        empty={(creds.data?.length ?? 0) === 0}
        emptyLabel="No hay credenciales SNMP. Sin credencial, los equipos solo se sondean por ICMP."
      >
        <table className="w-full text-left text-sm" aria-label="Credenciales SNMP">
          <thead className="text-xs uppercase text-slate-500">
            <tr>
              <th className="py-2">Nombre</th>
              <th className="py-2">Versión</th>
              <th className="py-2">Detalle</th>
              <th className="py-2">Equipos</th>
              {canWrite && <th className="py-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(creds.data ?? []).map((c) => (
              <tr key={c.id}>
                <td className="py-2.5 font-medium">{c.name}</td>
                <td className="py-2.5">{c.snmp_version}</td>
                <td className="py-2.5 text-xs text-slate-600">
                  {c.snmp_version === "v3"
                    ? `${c.username} · ${c.security_level} · ${c.auth_protocol}${c.priv_protocol ? ` / ${c.priv_protocol}` : ""}`
                    : "Comunidad (oculta)"}
                </td>
                <td className="py-2.5">{c.device_count}</td>
                {canWrite && (
                  <td className="py-2.5 text-right">
                    <Button
                      variant="ghost"
                      disabled={remove.isPending || c.device_count > 0}
                      title={c.device_count > 0 ? "En uso por equipos de red" : undefined}
                      onClick={() => {
                        if (window.confirm(`¿Eliminar la credencial ${c.name}?`)) remove.mutate(c.id);
                      }}
                    >
                      Eliminar
                    </Button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <FormError error={remove.error} />
      </AsyncState>
    </Card>
  );
}

// --- Network devices ----------------------------------------------------------

const EMPTY_DEVICE = {
  site_id: "",
  name: "",
  address: "",
  kind: "switch" as NetworkKind,
  credential_id: "",
  probe_id: "",
  poll_interval_seconds: 60,
};

function NetworkDevicesCard({
  opts,
  canWrite,
  sites,
  selectedId,
  onSelect,
}: {
  opts: Opts;
  canWrite: boolean;
  sites: Site[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState(EMPTY_DEVICE);
  const [siteFilter, setSiteFilter] = useState("");
  const set = (patch: Partial<typeof EMPTY_DEVICE>) => setForm((f) => ({ ...f, ...patch }));

  const devices = useQuery({
    queryKey: ["network-devices", opts.token, opts.tenantId, siteFilter],
    queryFn: () =>
      apiRequest<NetworkDevice[]>(
        siteFilter ? `/network/devices?site_id=${encodeURIComponent(siteFilter)}` : "/network/devices",
        opts
      ),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const probes = useQuery({
    queryKey: ["network-probes", opts.token, opts.tenantId],
    queryFn: () => apiRequest<NetworkProbe[]>("/network/probes", opts),
    enabled: Boolean(opts.token) && canWrite,
  });
  const creds = useQuery({
    queryKey: ["network-credentials", opts.token, opts.tenantId],
    queryFn: () => apiRequest<NetworkCredential[]>("/network/credentials", opts),
    enabled: Boolean(opts.token) && canWrite,
  });
  const siteProbes = (probes.data ?? []).filter((p) => p.site_id === form.site_id);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["network-devices"] });
    qc.invalidateQueries({ queryKey: ["network-device"] });
    qc.invalidateQueries({ queryKey: ["network-probes"] });
    qc.invalidateQueries({ queryKey: ["network-credentials"] });
  };
  const create = useMutation({
    mutationFn: () =>
      apiRequest<NetworkDevice>("/network/devices", {
        ...opts,
        method: "POST",
        body: {
          site_id: form.site_id,
          name: form.name,
          address: form.address,
          kind: form.kind,
          credential_id: form.credential_id || null,
          probe_id: form.probe_id || null,
          poll_interval_seconds: form.poll_interval_seconds,
        },
      }),
    onSuccess: (created) => {
      setForm((f) => ({ ...EMPTY_DEVICE, site_id: f.site_id, probe_id: f.probe_id, credential_id: f.credential_id }));
      invalidate();
      onSelect(created.id);
    },
  });
  const toggle = useMutation({
    mutationFn: (d: NetworkDevice) =>
      apiRequest<NetworkDevice>(`/network/devices/${d.id}`, { ...opts, method: "PATCH", body: { enabled: !d.enabled } }),
    onSuccess: invalidate,
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiRequest<void>(`/network/devices/${id}`, { ...opts, method: "DELETE" }),
    onSuccess: (_, id) => {
      if (selectedId === id) onSelect(null);
      invalidate();
    },
  });

  const list = useMemo(() => devices.data ?? [], [devices.data]);
  const counts = useMemo(() => {
    const c: Partial<Record<NetworkEffectiveStatus, number>> = {};
    for (const d of list) c[d.effective_status] = (c[d.effective_status] ?? 0) + 1;
    return c;
  }, [list]);

  return (
    <Card
      title="Equipos de red"
      description="Routers, switches, firewalls, puntos de acceso, impresoras y UPS de cada sucursal."
      actions={
        <select
          aria-label="Filtrar por sucursal"
          className={`${selectClass} w-56`}
          value={siteFilter}
          onChange={(e) => setSiteFilter(e.target.value)}
        >
          <option value="">Todas las sucursales</option>
          {sites.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      }
    >
      {canWrite && (
        <form
          className="mb-4 grid gap-3 md:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <Field label="Sucursal">
            <select
              className={selectClass}
              value={form.site_id}
              onChange={(e) => set({ site_id: e.target.value, probe_id: "" })}
              required
            >
              <option value="">Selecciona…</option>
              {sites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Nombre">
            <Input value={form.name} onChange={(e) => set({ name: e.target.value })} maxLength={120} required />
          </Field>
          <Field label="Dirección IP o nombre DNS">
            <Input
              value={form.address}
              onChange={(e) => set({ address: e.target.value })}
              placeholder="192.168.1.1"
              maxLength={255}
              required
            />
          </Field>
          <Field label="Tipo">
            <select className={selectClass} value={form.kind} onChange={(e) => set({ kind: e.target.value as NetworkKind })}>
              {Object.entries(KINDS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Sonda">
            <select
              className={selectClass}
              value={form.probe_id}
              onChange={(e) => set({ probe_id: e.target.value })}
              disabled={!form.site_id}
            >
              <option value="">{siteProbes.length ? "Sin sonda" : "La sucursal no tiene sondas"}</option>
              {siteProbes.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.hostname}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Credencial SNMP">
            <select
              className={selectClass}
              value={form.credential_id}
              onChange={(e) => set({ credential_id: e.target.value })}
            >
              <option value="">Solo ICMP</option>
              {(creds.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.snmp_version})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Intervalo (segundos)">
            <Input
              type="number"
              min={30}
              max={3600}
              value={form.poll_interval_seconds}
              onChange={(e) => set({ poll_interval_seconds: Number(e.target.value) })}
              required
            />
          </Field>
          <div className="flex items-end">
            <Button type="submit" disabled={create.isPending}>
              Agregar equipo
            </Button>
          </div>
          <div className="md:col-span-4">
            <FormError error={create.error} />
          </div>
        </form>
      )}

      {list.length > 0 && (
        <div className="mb-3 flex flex-wrap gap-2 text-xs" data-testid="network-status-summary">
          {(Object.keys(STATUS) as NetworkEffectiveStatus[])
            .filter((s) => counts[s])
            .map((s) => (
              <span key={s} className={`rounded-full px-2 py-0.5 font-medium ${STATUS[s].tone}`}>
                {STATUS[s].label}: {counts[s]}
              </span>
            ))}
        </div>
      )}
      <AsyncState
        loading={devices.isLoading}
        error={devices.error}
        empty={list.length === 0}
        emptyLabel="No hay equipos de red registrados."
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm" aria-label="Equipos de red">
            <thead className="text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2">Equipo</th>
                <th className="py-2">Tipo</th>
                <th className="py-2">Sucursal</th>
                <th className="py-2">Estado</th>
                <th className="py-2">Latencia</th>
                <th className="py-2">Último sondeo</th>
                <th className="py-2">Alertas</th>
                {canWrite && <th className="py-2" />}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {list.map((d) => (
                <tr key={d.id} className={selectedId === d.id ? "bg-blue-50/60" : undefined}>
                  <td className="py-2.5">
                    <button
                      type="button"
                      className="text-left font-medium text-blue-700 hover:underline"
                      onClick={() => onSelect(d.id)}
                    >
                      {d.name}
                    </button>
                    <p className="text-xs text-slate-500">
                      {d.address}
                      {d.sys_name ? ` · ${d.sys_name}` : ""}
                    </p>
                  </td>
                  <td className="py-2.5">{KINDS[d.kind] ?? d.kind}</td>
                  <td className="py-2.5">{d.site_name ?? "—"}</td>
                  <td className="py-2.5">
                    <Badge status={d.effective_status} />
                  </td>
                  <td className="py-2.5">{d.latency_ms !== null ? `${d.latency_ms.toFixed(0)} ms` : "—"}</td>
                  <td className="py-2.5 text-xs">{formatDate(d.last_polled_at)}</td>
                  <td className={`py-2.5 ${d.open_alerts ? "font-semibold text-rose-600" : ""}`}>{d.open_alerts}</td>
                  {canWrite && (
                    <td className="space-x-1 whitespace-nowrap py-2.5 text-right">
                      <Button variant="ghost" disabled={toggle.isPending} onClick={() => toggle.mutate(d)}>
                        {d.enabled ? "Desactivar" : "Activar"}
                      </Button>
                      <Button
                        variant="ghost"
                        disabled={remove.isPending}
                        onClick={() => {
                          if (window.confirm(`¿Eliminar ${d.name} y su historial?`)) remove.mutate(d.id);
                        }}
                      >
                        Eliminar
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <FormError error={toggle.error ?? remove.error} />
      </AsyncState>
    </Card>
  );
}

// --- Detail -------------------------------------------------------------------

function NetworkDeviceDetailCard({ opts, id, onClose }: { opts: Opts; id: string; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ["network-device", opts.token, opts.tenantId, id],
    queryFn: () => apiRequest<NetworkDeviceDetail>(`/network/devices/${id}`, opts),
    enabled: Boolean(opts.token),
    refetchInterval: 30000,
  });
  const samples = useQuery({
    queryKey: ["network-device", "samples", opts.token, opts.tenantId, id],
    queryFn: () => apiRequest<NetworkSample[]>(`/network/devices/${id}/samples?hours=24`, opts),
    enabled: Boolean(opts.token),
    refetchInterval: 60000,
  });
  const d = detail.data;
  const chart = useMemo(
    () =>
      [...(samples.data ?? [])]
        .sort((a, b) => a.collected_at.localeCompare(b.collected_at))
        .map((s) => ({
          time: new Date(s.collected_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          latency: s.reachable ? s.latency_ms : null,
        })),
    [samples.data]
  );

  return (
    <Card
      title={d ? `Detalle: ${d.name}` : "Detalle del equipo"}
      actions={
        <Button variant="secondary" onClick={onClose}>
          Cerrar
        </Button>
      }
    >
      <AsyncState loading={detail.isLoading} error={detail.error} empty={!d}>
        {d && (
          <div className="space-y-5">
            <dl className="grid gap-3 text-sm md:grid-cols-4">
              <div>
                <dt className="text-xs text-slate-500">Estado</dt>
                <dd>
                  <Badge status={d.effective_status} />
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Disponibilidad 24 h</dt>
                <dd className="font-semibold" data-testid="availability-24h">
                  {d.availability_24h !== null ? `${d.availability_24h.toFixed(1)} %` : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Tiempo encendido</dt>
                <dd>{formatUptime(d.uptime_seconds)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Sonda · credencial</dt>
                <dd>
                  {d.probe_hostname ?? "Sin sonda"} · {d.credential_name ?? "Solo ICMP"}
                </dd>
              </div>
              <div className="md:col-span-4">
                <dt className="text-xs text-slate-500">Descripción SNMP</dt>
                <dd className="break-words text-slate-700">{d.sys_descr || "—"}</dd>
              </div>
              {d.last_error && (
                <div className="md:col-span-4">
                  <dt className="text-xs text-slate-500">Último error</dt>
                  <dd className="text-red-700">{d.last_error}</dd>
                </div>
              )}
            </dl>

            {chart.length > 1 && (
              <div className="h-48" aria-label="Latencia últimas 24 horas">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chart} margin={{ top: 5, right: 10, bottom: 0, left: -10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="time" tick={{ fontSize: 11 }} minTickGap={30} />
                    <YAxis tick={{ fontSize: 11 }} unit=" ms" />
                    <Tooltip formatter={(v) => [`${v} ms`, "Latencia"]} />
                    <Line type="monotone" dataKey="latency" stroke="#2563eb" dot={false} connectNulls={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}

            {d.ups && (d.ups.on_battery !== undefined || d.ups.charge_percent !== undefined) && (
              <div className="rounded-lg border border-slate-200 p-3 text-sm">
                <p className="mb-1 font-medium">UPS</p>
                <p>
                  {d.ups.on_battery ? (
                    <span className="font-semibold text-red-700">En batería</span>
                  ) : (
                    "Alimentación normal"
                  )}
                  {" · "}Carga {d.ups.charge_percent ?? "—"} % · Autonomía {d.ups.runtime_minutes ?? "—"} min
                  {d.ups.battery_status ? ` · Batería ${d.ups.battery_status}` : ""}
                </p>
              </div>
            )}

            {d.supplies.length > 0 && (
              <div>
                <p className="mb-2 text-sm font-medium">Consumibles</p>
                <ul className="space-y-2">
                  {d.supplies.map((s, i) => (
                    <li key={`${s.description}-${i}`} className="text-sm">
                      <div className="flex justify-between">
                        <span>{s.description || "Consumible"}</span>
                        <span>{s.level_percent !== null ? `${s.level_percent.toFixed(0)} %` : "Nivel desconocido"}</span>
                      </div>
                      {s.level_percent !== null && (
                        <div className="h-2 rounded bg-slate-100" role="presentation">
                          <div
                            className={`h-2 rounded ${s.level_percent <= 5 ? "bg-red-500" : s.level_percent <= 15 ? "bg-amber-500" : "bg-emerald-500"}`}
                            style={{ width: `${Math.max(2, s.level_percent)}%` }}
                          />
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {d.interfaces.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm" aria-label="Interfaces">
                  <thead className="text-xs uppercase text-slate-500">
                    <tr>
                      <th className="py-2">#</th>
                      <th className="py-2">Interfaz</th>
                      <th className="py-2">Operativo</th>
                      <th className="py-2">Admin.</th>
                      <th className="py-2">Velocidad</th>
                      <th className="py-2">Errores entrada/salida</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {d.interfaces.map((i) => (
                      <tr key={i.index}>
                        <td className="py-1.5">{i.index}</td>
                        <td className="py-1.5">{i.name || "—"}</td>
                        <td className={`py-1.5 ${i.oper_status === "down" && i.admin_status === "up" ? "font-semibold text-red-700" : ""}`}>
                          {i.oper_status}
                        </td>
                        <td className="py-1.5">{i.admin_status}</td>
                        <td className="py-1.5">{formatSpeed(i.speed_bps)}</td>
                        <td className="py-1.5">
                          {i.in_errors} / {i.out_errors}
                        </td>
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
  );
}

// --- Section ------------------------------------------------------------------

export function NetworkPanel({
  accessToken,
  tenantId,
  canWrite,
}: {
  accessToken: string | null;
  tenantId: string;
  canWrite: boolean;
}) {
  const opts: Opts = { token: accessToken, tenantId };
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const sites = useQuery({
    queryKey: ["sites-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<Site>("/sites", opts),
    enabled: Boolean(accessToken),
  });
  const siteList = sites.data?.items ?? [];

  return (
    <div className="space-y-6">
      <NetworkDevicesCard
        opts={opts}
        canWrite={canWrite}
        sites={siteList}
        selectedId={selectedId}
        onSelect={setSelectedId}
      />
      {selectedId && <NetworkDeviceDetailCard opts={opts} id={selectedId} onClose={() => setSelectedId(null)} />}
      <ProbesCard opts={opts} canWrite={canWrite} sites={siteList} />
      <CredentialsCard opts={opts} canWrite={canWrite} />
    </div>
  );
}
