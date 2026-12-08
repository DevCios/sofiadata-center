"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest, apiRequestAll } from "@/lib/api-client";
import type {
  AnsiblePlaybookItem,
  AnsibleVariableSpec,
  AutomationJobItem,
  AutomationJobRunItem,
  DeviceItem,
  PaginatedResponse,
} from "@/lib/types";
import { AsyncState, Button, Card, Input } from "@/components/ui/primitives";

// Linux automation with Ansible (ADR-0012): a playbook library, runs that always
// need a second person's approval, and the play recap reported by each agent.

const EXAMPLE_PLAYBOOK = `- name: Mensaje del día
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Escribir /etc/motd
      ansible.builtin.copy:
        dest: /etc/motd
        content: "{{ mensaje }}\\n"
`;

const JOB_STATUS_LABEL: Record<string, string> = {
  awaiting_approval: "Pendiente de aprobación",
  scheduled: "Programado",
  queued: "En cola",
  running: "En curso",
  completed: "Completado",
  completed_with_errors: "Completado con errores",
  canceled: "Cancelado",
};

const RUN_STATUS: Record<string, { label: string; tone: string }> = {
  pending: { label: "Pendiente", tone: "bg-slate-100 text-slate-700" },
  dispatched: { label: "Enviado", tone: "bg-sky-50 text-sky-700" },
  running: { label: "En curso", tone: "bg-sky-50 text-sky-700" },
  succeeded: { label: "Correcto", tone: "bg-emerald-50 text-emerald-700" },
  failed: { label: "Falló", tone: "bg-red-50 text-red-700" },
  timed_out: { label: "Tiempo agotado", tone: "bg-red-50 text-red-700" },
  canceled: { label: "Cancelado", tone: "bg-slate-100 text-slate-500" },
};

const OUTCOME_LABEL: Record<string, string> = {
  ok: "Correcto",
  failed: "Tareas fallidas",
  unreachable: "Equipo inalcanzable",
  ansible_unavailable: "Ansible no está instalado en el equipo",
  unsupported_os: "Sistema operativo no compatible",
  invalid_action: "Playbook no verificado",
  timed_out: "Tiempo agotado",
};

type VariableValue = string | boolean;

function toPayload(schema: Record<string, AnsibleVariableSpec>, values: Record<string, VariableValue>) {
  const out: Record<string, string | number | boolean> = {};
  for (const [name, spec] of Object.entries(schema)) {
    const raw = values[name];
    const type = spec.type ?? "string";
    if (type === "boolean") {
      out[name] = Boolean(raw);
    } else if (typeof raw === "string" && raw !== "") {
      out[name] = type === "integer" || type === "number" ? Number(raw) : raw;
    }
  }
  return out;
}

export function AnsiblePanel({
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

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [body, setBody] = useState("");
  const [schemaText, setSchemaText] = useState("");
  const [timeoutMinutes, setTimeoutMinutes] = useState("15");
  const [libraryError, setLibraryError] = useState<string | null>(null);

  const [playbookId, setPlaybookId] = useState("");
  const [targets, setTargets] = useState<string[]>([]);
  const [values, setValues] = useState<Record<string, VariableValue>>({});
  const [checkMode, setCheckMode] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [openJobId, setOpenJobId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const playbooksQuery = useQuery({
    queryKey: ["ansible-playbooks", accessToken, tenantId],
    queryFn: () => apiRequestAll<AnsiblePlaybookItem>("/automation/playbooks", opts),
    enabled: Boolean(accessToken),
  });
  const devicesQuery = useQuery({
    queryKey: ["devices-all", accessToken, tenantId],
    queryFn: () => apiRequestAll<DeviceItem>("/devices", opts),
    enabled: Boolean(accessToken),
  });
  const jobsQuery = useQuery({
    queryKey: ["ansible-jobs", accessToken, tenantId],
    queryFn: () =>
      apiRequest<PaginatedResponse<AutomationJobItem>>("/automation/jobs?kind=ansible&page_size=50", opts),
    enabled: Boolean(accessToken),
    refetchInterval: 15000,
  });
  const runsQuery = useQuery({
    queryKey: ["ansible-job-runs", accessToken, tenantId, openJobId],
    queryFn: () => apiRequest<AutomationJobRunItem[]>(`/automation/jobs/${openJobId}/runs`, opts),
    enabled: Boolean(accessToken) && Boolean(openJobId),
    refetchInterval: 15000,
  });

  const playbooks = playbooksQuery.data?.items ?? [];
  const devices = useMemo(() => devicesQuery.data?.items ?? [], [devicesQuery.data]);
  const linuxDevices = devices.filter((d) => d.os_family === "linux" && d.status !== "revoked");
  const hostnames = useMemo(() => new Map(devices.map((d) => [d.id, d.hostname])), [devices]);
  const jobs = jobsQuery.data?.items ?? [];
  const selected = playbooks.find((p) => p.id === playbookId);
  const schema = selected?.variables_schema ?? {};

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["ansible-jobs"] });
    queryClient.invalidateQueries({ queryKey: ["ansible-job-runs"] });
    queryClient.invalidateQueries({ queryKey: ["automation-jobs"] });
  };

  const createPlaybook = useMutation({
    mutationFn: () => {
      let variablesSchema: Record<string, AnsibleVariableSpec> = {};
      if (schemaText.trim()) {
        try {
          variablesSchema = JSON.parse(schemaText) as Record<string, AnsibleVariableSpec>;
        } catch {
          throw new Error("Las variables deben ser un objeto JSON válido.");
        }
      }
      return apiRequest<AnsiblePlaybookItem>("/automation/playbooks", {
        ...opts,
        method: "POST",
        body: {
          name: name.trim(),
          description: description.trim(),
          body,
          variables_schema: variablesSchema,
          timeout_seconds: Math.round(Number(timeoutMinutes) * 60),
        },
      });
    },
    onSuccess: (pb) => {
      setName("");
      setDescription("");
      setBody("");
      setSchemaText("");
      setLibraryError(null);
      setPlaybookId(pb.id);
      setValues({});
      queryClient.invalidateQueries({ queryKey: ["ansible-playbooks"] });
    },
    onError: (err: Error) => setLibraryError(err.message),
  });

  const createRun = useMutation({
    mutationFn: () =>
      apiRequest<AutomationJobItem>("/automation/ansible-jobs", {
        ...opts,
        method: "POST",
        body: {
          playbook_id: playbookId,
          device_ids: targets,
          variables: toPayload(schema, values),
          check_mode: checkMode,
        },
      }),
    onSuccess: (job) => {
      setTargets([]);
      setRunError(null);
      setOpenJobId(job.id);
      refresh();
    },
    onError: (err: Error) => setRunError(err.message),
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

  const toggleTarget = (id: string) =>
    setTargets((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));

  return (
    <div className="space-y-6">
      <Card
        title="Playbooks de Ansible (Linux)"
        description="Un único archivo YAML por playbook, que solo actúa sobre el propio equipo (localhost). Se ejecuta con el ansible-core instalado en el equipo."
      >
        {canWrite && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createPlaybook.mutate();
            }}
            className="mb-4 space-y-3"
          >
            <div className="grid gap-3 sm:grid-cols-3">
              <Input
                aria-label="Nombre del playbook"
                placeholder="Nombre (ej. Mensaje del día)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                minLength={2}
                required
              />
              <Input
                aria-label="Descripción del playbook"
                placeholder="Descripción (opcional)"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
              <label className="flex items-center gap-2 text-sm text-slate-700">
                Límite (min)
                <Input
                  aria-label="Límite de tiempo en minutos"
                  type="number"
                  min={1}
                  max={60}
                  value={timeoutMinutes}
                  onChange={(e) => setTimeoutMinutes(e.target.value)}
                  required
                />
              </label>
            </div>
            <textarea
              aria-label="Contenido del playbook (YAML)"
              className="h-48 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs"
              placeholder={EXAMPLE_PLAYBOOK}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              spellCheck={false}
              required
            />
            <textarea
              aria-label="Variables (JSON, opcional)"
              className="h-20 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs"
              placeholder='{"mensaje": {"type": "string", "required": true}}'
              value={schemaText}
              onChange={(e) => setSchemaText(e.target.value)}
              spellCheck={false}
            />
            <p className="text-xs text-slate-500">
              No se admiten roles, <code>include_*</code>, <code>import_*</code>, <code>vars_files</code> ni{" "}
              <code>vars_prompt</code>. Tipos de variable: string, integer, number, boolean.
            </p>
            {libraryError && (
              <p role="alert" className="text-sm text-red-700">
                {libraryError}
              </p>
            )}
            <Button type="submit" disabled={createPlaybook.isPending}>
              Guardar playbook
            </Button>
          </form>
        )}
        <AsyncState
          loading={playbooksQuery.isLoading}
          error={playbooksQuery.error}
          empty={playbooks.length === 0}
          emptyLabel="Todavía no hay playbooks."
        >
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2">Nombre</th>
                <th className="py-2">Variables</th>
                <th className="py-2">Límite</th>
                <th className="py-2">SHA-256</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {playbooks.map((p) => (
                <tr key={p.id}>
                  <td className="py-2">
                    <p className="font-medium text-slate-900">{p.name}</p>
                    {p.description && <p className="text-xs text-slate-500">{p.description}</p>}
                  </td>
                  <td className="py-2 font-mono text-xs">{Object.keys(p.variables_schema).join(", ") || "—"}</td>
                  <td className="py-2">{Math.round(p.timeout_seconds / 60)} min</td>
                  <td className="py-2 font-mono text-xs" title={p.sha256_hash}>
                    {p.sha256_hash.slice(0, 12)}…
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </AsyncState>
      </Card>

      {canWrite && (
        <Card
          title="Ejecutar playbook"
          description="Toda ejecución, también la simulación, requiere la aprobación de otra persona."
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createRun.mutate();
            }}
            className="space-y-3"
          >
            <select
              aria-label="Playbook a ejecutar"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={playbookId}
              onChange={(e) => {
                setPlaybookId(e.target.value);
                setValues({});
              }}
              required
            >
              <option value="">Seleccionar playbook...</option>
              {playbooks.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {Object.keys(schema).length > 0 && (
              <fieldset className="grid gap-3 rounded-lg border border-slate-200 p-3 sm:grid-cols-2">
                <legend className="px-1 text-xs font-semibold uppercase text-slate-500">Variables</legend>
                {Object.entries(schema).map(([varName, spec]) => {
                  const type = spec.type ?? "string";
                  const label = `${varName}${spec.required ? " *" : ""}`;
                  return type === "boolean" ? (
                    <label key={varName} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={Boolean(values[varName])}
                        onChange={(e) => setValues((v) => ({ ...v, [varName]: e.target.checked }))}
                      />
                      {label}
                    </label>
                  ) : (
                    <label key={varName} className="space-y-1 text-sm text-slate-700">
                      <span className="font-mono text-xs">{label}</span>
                      <Input
                        aria-label={`Variable ${varName}`}
                        type={type === "string" ? "text" : "number"}
                        step={type === "number" ? "any" : "1"}
                        maxLength={type === "string" ? 1024 : undefined}
                        value={typeof values[varName] === "string" ? (values[varName] as string) : ""}
                        onChange={(e) => setValues((v) => ({ ...v, [varName]: e.target.value }))}
                        required={Boolean(spec.required)}
                      />
                    </label>
                  );
                })}
              </fieldset>
            )}
            <fieldset className="rounded-lg border border-slate-200 p-3">
              <legend className="px-1 text-xs font-semibold uppercase text-slate-500">
                Equipos Linux ({targets.length} seleccionados)
              </legend>
              {linuxDevices.length === 0 ? (
                <p className="text-sm text-slate-500">No hay equipos Linux enrolados en esta empresa.</p>
              ) : (
                <div className="grid gap-1 sm:grid-cols-3">
                  {linuxDevices.map((d) => (
                    <label key={d.id} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={targets.includes(d.id)} onChange={() => toggleTarget(d.id)} />
                      {d.hostname}
                      <span className="text-xs text-slate-400">({d.status})</span>
                    </label>
                  ))}
                </div>
              )}
            </fieldset>
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" checked={checkMode} onChange={(e) => setCheckMode(e.target.checked)} />
              Solo simular (--check --diff, sin cambios)
            </label>
            {runError && (
              <p role="alert" className="text-sm text-red-700">
                {runError}
              </p>
            )}
            <Button type="submit" disabled={createRun.isPending || !playbookId || targets.length === 0}>
              Solicitar ejecución
            </Button>
          </form>
        </Card>
      )}

      <Card title="Ejecuciones de Ansible" description="Resumen de cada equipo según el informe de Ansible (play recap).">
        {actionError && (
          <p role="alert" className="mb-3 text-sm text-red-700">
            {actionError}
          </p>
        )}
        <AsyncState
          loading={jobsQuery.isLoading}
          error={jobsQuery.error}
          empty={jobs.length === 0}
          emptyLabel="Todavía no hay ejecuciones."
        >
          <div className="space-y-3">
            {jobs.map((j) => {
              const open = openJobId === j.id;
              return (
                <div key={j.id} data-testid="ansible-job" className="rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-medium text-slate-900">{j.name}</p>
                      <p className="text-xs text-slate-500">
                        {JOB_STATUS_LABEL[j.status] ?? j.status} · {new Date(j.created_at).toLocaleString()}
                      </p>
                    </div>
                    <div className="flex gap-2">
                      {j.status === "awaiting_approval" && canApprove && j.created_by_user_id !== currentUserId && (
                        <Button
                          onClick={() => jobAction.mutate({ jobId: j.id, action: "approve" })}
                          disabled={jobAction.isPending}
                        >
                          Aprobar
                        </Button>
                      )}
                      {["awaiting_approval", "scheduled", "queued", "running"].includes(j.status) && canWrite && (
                        <Button
                          variant="secondary"
                          onClick={() => jobAction.mutate({ jobId: j.id, action: "cancel" })}
                          disabled={jobAction.isPending}
                        >
                          Cancelar
                        </Button>
                      )}
                      <Button variant="ghost" onClick={() => setOpenJobId(open ? null : j.id)}>
                        {open ? "Ocultar" : "Ver resultados"}
                      </Button>
                    </div>
                  </div>
                  {j.status === "awaiting_approval" && j.created_by_user_id === currentUserId && (
                    <p className="mt-2 text-xs text-amber-700">
                      Lo solicitó usted: debe aprobarlo otra persona con permiso de aprobación.
                    </p>
                  )}
                  {open && (
                    <AsyncState
                      loading={runsQuery.isLoading}
                      error={runsQuery.error}
                      empty={(runsQuery.data?.length ?? 0) === 0}
                    >
                      <table className="mt-3 w-full text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                          <tr>
                            <th className="py-2">Equipo</th>
                            <th className="py-2">Estado</th>
                            <th className="py-2">Resumen</th>
                            <th className="py-2">Detalle</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {(runsQuery.data ?? []).map((r) => {
                            const status = RUN_STATUS[r.status] ?? { label: r.status, tone: "bg-slate-100 text-slate-700" };
                            const a = r.result?.ansible;
                            return (
                              <tr key={r.id} className="align-top">
                                <td className="py-2">{hostnames.get(r.device_id) ?? r.device_id}</td>
                                <td className="py-2">
                                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${status.tone}`}>
                                    {status.label}
                                  </span>
                                </td>
                                <td className="py-2 text-xs">
                                  {a ? (
                                    <>
                                      <p>
                                        ok={a.stats.ok} changed={a.stats.changed} failed={a.stats.failed}{" "}
                                        unreachable={a.stats.unreachable} skipped={a.stats.skipped}
                                      </p>
                                      <p className="text-slate-500">
                                        {a.check_mode ? "Simulación · " : ""}
                                        {a.ansible_version ? `ansible-core ${a.ansible_version}` : ""}
                                      </p>
                                    </>
                                  ) : (
                                    "—"
                                  )}
                                </td>
                                <td className="py-2 text-xs text-slate-600">
                                  {a && <p>{OUTCOME_LABEL[a.code] ?? a.code}</p>}
                                  {a?.failed_tasks.map((t, i) => (
                                    <p key={i} className="text-red-700">
                                      {t.task}: {t.message}
                                    </p>
                                  ))}
                                  {a?.error && <p className="text-red-700">{a.error}</p>}
                                  {!a && r.stderr && <p className="whitespace-pre-wrap text-red-700">{r.stderr}</p>}
                                </td>
                              </tr>
                            );
                          })}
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
