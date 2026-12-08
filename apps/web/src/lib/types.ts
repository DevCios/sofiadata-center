export interface BrandingConfig {
  product_name: string;
  console_title: string;
  tagline: string;
  company_name: string;
  support_email: string;
  logo_mark: string;
  theme: {
    primary: string;
    accent: string;
    surface: string;
    danger: string;
    success: string;
    warning: string;
  };
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details: Array<{ loc?: string[]; msg?: string; type?: string }>;
    correlation_id: string;
  };
}

export interface PageMeta {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
  correlation_id: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  meta: PageMeta;
}

export interface MembershipSummary {
  tenant_id: string | null;
  tenant_name: string | null;
  role_code: string;
  role_name: string;
  scope: "platform" | "tenant";
  permissions: string[];
}

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  is_mfa_enabled: boolean;
  mfa_required: boolean;
  memberships: MembershipSummary[];
}

export interface TokenResponse {
  access_token: string | null;
  refresh_token: string | null;
  token_type: string;
  expires_in: number;
  mfa_required_challenge: boolean;
  mfa_challenge_token: string | null;
  mfa_setup_required: boolean;
  mfa_recovery_used?: boolean;
  recovery_codes_remaining?: number | null;
  user: AuthUser | null;
}

export interface Tenant {
  id: string;
  slug: string;
  name: string;
  legal_name: string | null;
  tax_id: string | null;
  status: "active" | "suspended" | "archived";
  created_at: string;
}

export interface Site {
  id: string;
  tenant_id: string;
  code: string;
  name: string;
  address: string | null;
  timezone: string;
  status: "active" | "inactive";
  created_at: string;
}

export interface Department {
  id: string;
  tenant_id: string;
  site_id: string;
  code: string;
  name: string;
  status: "active" | "inactive";
}

export interface UserItem {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  is_mfa_enabled: boolean;
  mfa_required: boolean;
  created_at: string;
  memberships: Array<{
    id: string;
    tenant_id: string | null;
    role_code: string;
    role_name: string;
    scope: string;
    status: string;
  }>;
}

export interface AuditLogItem {
  id: string;
  tenant_id: string | null;
  actor_type: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: "success" | "denied" | "failure";
  correlation_id: string;
  ip_address: string | null;
  created_at: string;
}

export interface DeviceItem {
  id: string;
  tenant_id: string;
  site_id: string | null;
  department_id: string | null;
  hostname: string;
  os_family: string;
  os_version: string;
  arch: string;
  agent_version: string;
  status: "online" | "offline" | "revoked";
  key_fingerprint: string;
  last_ip: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface EnrollmentTokenCreatedItem {
  id: string;
  tenant_id: string;
  name: string;
  token_prefix: string;
  raw_token: string;
  max_uses: number;
  uses_count: number;
  expires_at: string;
}

export interface AlertItem {
  id: string;
  tenant_id: string;
  device_id: string | null;
  network_device_id: string | null;
  metric_name: string;
  severity: "warning" | "critical";
  status: "open" | "acknowledged" | "resolved";
  title: string;
  message: string;
  metric_value: number;
  threshold_value: number;
  created_at: string;
}

export interface CriticalDeviceItem {
  device_id: string;
  hostname: string;
  status: string;
  cpu_percent: number;
  ram_percent: number;
  disk_percent: number;
  open_alerts_count: number;
  collected_at: string;
}

export interface DeviceMetricSampleItem {
  id: string;
  device_id: string;
  source: string;
  cpu_percent: number;
  ram_percent: number;
  disk_percent: number;
  net_rx_bytes: number;
  net_tx_bytes: number;
  process_count: number;
  collected_at: string;
}

export interface RemoteAccessPolicyItem {
  id: string;
  tenant_id: string;
  require_user_consent: boolean;
  allow_unattended_access: boolean;
  allowed_modes: string[];
  max_session_minutes: number;
}

export interface RemoteSessionItem {
  id: string;
  tenant_id: string;
  device_id: string;
  technician_user_id: string;
  provider: string;
  mode: "desktop" | "terminal" | "files";
  access_type: "attended" | "unattended";
  status: string;
  reason: string;
  consent_required: boolean;
  external_session_ref: string | null;
  launch_url: string | null;
  provider_configured: boolean;
  created_at: string;
}

export interface AutomationScriptItem {
  id: string;
  tenant_id: string;
  name: string;
  description: string;
  shell: "pwsh" | "sh";
  body: string;
  sha256_hash: string;
  risk_level: "low" | "medium" | "high" | "critical";
  requires_approval: boolean;
  timeout_seconds: number;
  created_at: string;
}

export interface AutomationJobItem {
  id: string;
  tenant_id: string;
  /** "script" runs a library script; "software" is a typed WinGet action (S6.2). */
  kind: string;
  script_id: string | null;
  name: string;
  status: string;
  requires_approval: boolean;
  created_by_user_id: string;
  max_concurrency: number;
  timeout_seconds: number;
  created_at: string;
}

// Etapa 7 / S7.5 — Ansible playbooks for Linux endpoints (ADR-0012)
export type AnsibleVariableType = "string" | "integer" | "number" | "boolean";

export interface AnsibleVariableSpec {
  type?: AnsibleVariableType;
  required?: boolean;
  description?: string;
}

export interface AnsiblePlaybookItem {
  id: string;
  name: string;
  description: string;
  body: string;
  sha256_hash: string;
  variables_schema: Record<string, AnsibleVariableSpec>;
  timeout_seconds: number;
  created_by_user_id: string | null;
  created_at: string;
}

export interface AnsibleOutcome {
  code: string;
  sha256: string;
  check_mode: boolean;
  ansible_version: string;
  stats: { ok: number; changed: number; failed: number; unreachable: number; skipped: number };
  failed_tasks: { task: string; message: string }[];
  error: string;
}

export interface AutomationJobRunItem {
  id: string;
  job_id: string;
  device_id: string;
  status: string;
  exit_code: number | null;
  stdout: string;
  stderr: string;
  result: { ansible?: AnsibleOutcome } & Record<string, unknown>;
  started_at: string | null;
  finished_at: string | null;
}

// Etapa 6 / S6.1 — software inventory and Windows Update state
export interface SoftwareItem {
  name: string;
  version: string;
  publisher: string;
  install_date: string;
  architecture: string;
}

export interface DeviceInventoryItem {
  id: string;
  device_id: string;
  hardware: Record<string, unknown>;
  software: SoftwareItem[];
  collected_at: string;
  updated_at: string;
}

export interface PendingPatchItem {
  kb: string | null;
  title: string;
  classification: string | null;
  severity: string | null;
  update_id: string | null;
  size_bytes: number;
  is_downloaded: boolean;
  reboot_required: boolean;
}

export interface InstalledPatchItem {
  kb: string;
  description: string | null;
  installed_on: string | null;
}

export interface DevicePatchStateItem {
  device_id: string;
  pending: PendingPatchItem[];
  installed: InstalledPatchItem[];
  pending_count: number;
  reboot_required: boolean;
  scanned_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  updated_at: string;
}

// Etapa 6 / S6.2 — WinGet catalog and deployments
export interface SoftwareCatalogItem {
  id: string;
  tenant_id: string;
  package_id: string;
  display_name: string;
  pinned_version: string | null;
  notes: string;
  created_by_user_id: string | null;
  created_at: string;
}

export type SoftwareOperation = "install" | "upgrade" | "uninstall";

export interface SoftwareDeploymentItem {
  id: string;
  tenant_id: string;
  catalog_item_id: string;
  job_id: string;
  display_name: string;
  operation: SoftwareOperation;
  package_id: string;
  version: string | null;
  job_status: string;
  created_by_user_id: string;
  approved_by_user_id: string | null;
  created_at: string;
  counts: Record<string, number>;
}

export interface SoftwareDeploymentTarget {
  run_id: string;
  device_id: string;
  hostname: string;
  state: string;
  run_status: string;
  detail: string;
  installed_version: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface SoftwareDeploymentDetail extends SoftwareDeploymentItem {
  targets: SoftwareDeploymentTarget[];
}

// Etapa 6 / S6.3 — maintenance windows and Windows Update deployments
export interface MaintenanceWindowItem {
  id: string;
  tenant_id: string;
  name: string;
  timezone: string;
  /** ISO weekdays of the local start: 0 = Monday ... 6 = Sunday. */
  days_of_week: number[];
  start_time: string;
  duration_minutes: number;
  created_at: string;
  is_open_now: boolean;
}

export type RebootPolicy = "never" | "if_required";

export interface PatchDeploymentItem {
  id: string;
  tenant_id: string;
  job_id: string;
  name: string;
  kbs: string[];
  classifications: string[];
  reboot_policy: RebootPolicy;
  maintenance_window_id: string | null;
  maintenance_window_name: string | null;
  site_id: string | null;
  job_status: string;
  created_by_user_id: string;
  approved_by_user_id: string | null;
  created_at: string;
  counts: Record<string, number>;
}

export interface PatchTarget {
  run_id: string;
  device_id: string;
  hostname: string;
  state: string;
  run_status: string;
  detail: string;
  reboot_status: string;
  updates: { kb: string | null; title: string; result: string }[];
  pending_count: number | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface PatchDeploymentDetail extends PatchDeploymentItem {
  targets: PatchTarget[];
}

// Etapa 6 / S6.4 — Windows Update compliance
export type ComplianceStatus = "compliant" | "non_compliant" | "stale" | "unknown";

export interface ComplianceDevice {
  device_id: string;
  hostname: string;
  site_id: string | null;
  site_name: string | null;
  status: ComplianceStatus;
  pending_count: number;
  blocking_count: number;
  reboot_required: boolean;
  scanned_at: string | null;
  last_error: string | null;
  reasons: string[];
}

export interface ComplianceSiteSummary {
  site_id: string | null;
  site_name: string | null;
  total: number;
  counts: Record<ComplianceStatus, number>;
}

export interface ComplianceReport {
  generated_at: string;
  total: number;
  compliance_percent: number | null;
  counts: Record<ComplianceStatus, number>;
  sites: ComplianceSiteSummary[];
  devices: ComplianceDevice[];
}

export type NetworkKind = "router" | "switch" | "firewall" | "access_point" | "printer" | "ups" | "other";
export type NetworkEffectiveStatus = "up" | "down" | "unknown" | "no_probe" | "disabled";

export interface NetworkCredential {
  id: string;
  tenant_id: string;
  name: string;
  snmp_version: "v2c" | "v3";
  username: string;
  security_level: string;
  auth_protocol: string;
  priv_protocol: string;
  created_at: string;
  updated_at: string;
  device_count: number;
}

export interface NetworkProbe {
  id: string;
  tenant_id: string;
  device_id: string;
  hostname: string;
  site_id: string;
  site_name: string | null;
  enabled: boolean;
  agent_version: string;
  supported: boolean;
  device_status: string;
  last_seen_at: string | null;
  target_count: number;
  created_at: string;
}

export interface NetworkDevice {
  id: string;
  tenant_id: string;
  site_id: string;
  site_name: string | null;
  name: string;
  address: string;
  kind: NetworkKind;
  credential_id: string | null;
  credential_name: string | null;
  probe_id: string | null;
  probe_hostname: string | null;
  poll_interval_seconds: number;
  enabled: boolean;
  status: string;
  effective_status: NetworkEffectiveStatus;
  last_polled_at: string | null;
  last_up_at: string | null;
  latency_ms: number | null;
  sys_name: string;
  uptime_seconds: number | null;
  open_alerts: number;
  created_at: string;
}

export interface NetworkInterface {
  index: number;
  name: string;
  oper_status: string;
  admin_status: string;
  speed_bps: number;
  in_octets: number;
  out_octets: number;
  in_errors: number;
  out_errors: number;
}

export interface NetworkSupply {
  description: string;
  level_percent: number | null;
}

export interface NetworkUps {
  on_battery?: boolean | null;
  charge_percent?: number | null;
  runtime_minutes?: number | null;
  battery_status?: string;
}

export interface NetworkDeviceDetail extends NetworkDevice {
  sys_descr: string;
  interfaces: NetworkInterface[];
  supplies: NetworkSupply[];
  ups: NetworkUps;
  last_error: string | null;
  availability_24h: number | null;
}

export interface NetworkSample {
  collected_at: string;
  reachable: boolean;
  latency_ms: number | null;
  snmp_ok: boolean;
  interfaces_up: number;
  interfaces_down: number;
  in_errors: number;
  out_errors: number;
}

// --- Service Desk (S7.2) ----------------------------------------------------------

export type TicketPriority = "low" | "medium" | "high" | "critical";
export type TicketStatus = "new" | "in_progress" | "on_hold" | "resolved" | "closed";

export interface TicketItem {
  id: string;
  tenant_id: string;
  number: number;
  title: string;
  priority: TicketPriority;
  status: TicketStatus;
  source: "manual" | "alert";
  requester: string;
  site_id: string | null;
  site_name: string | null;
  device_id: string | null;
  device_name: string | null;
  network_device_id: string | null;
  network_device_name: string | null;
  alert_id: string | null;
  assignee_user_id: string | null;
  assignee_name: string | null;
  escalated_to_user_id: string | null;
  escalation_level: number;
  response_due_at: string;
  resolution_due_at: string;
  first_responded_at: string | null;
  resolved_at: string | null;
  closed_at: string | null;
  sla_paused: boolean;
  response_breached: boolean;
  resolution_breached: boolean;
  created_at: string;
  updated_at: string;
}

export interface TicketEventItem {
  id: string;
  kind: string;
  author_user_id: string | null;
  author_name: string | null;
  body: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface TicketDetail extends TicketItem {
  description: string;
  alert_status: string | null;
  events: TicketEventItem[];
}

export interface TicketSummary {
  open: number;
  unassigned: number;
  breached: number;
  by_priority: Record<TicketPriority, number>;
  by_status: Record<string, number>;
}

export interface TicketAssignee {
  user_id: string;
  name: string;
  email: string;
  role_code: string;
}

export interface SlaTarget {
  response_minutes: number;
  resolution_minutes: number;
  calendar: "business" | "24x7";
}

export interface ServiceDeskSettings {
  timezone: string;
  workdays: number[];
  business_start: string;
  business_end: string;
  holidays: string[];
  targets: Record<TicketPriority, SlaTarget>;
  auto_ticket_critical_alerts: boolean;
  escalation_user_id: string | null;
}

// --- Reports (S7.3) ---------------------------------------------------------------

export type ReportType = "availability" | "patch_compliance" | "inventory" | "tickets_sla";
export type ReportFormat = "csv" | "html";
export type ReportFrequency = "daily" | "weekly" | "monthly";

export interface ReportRun {
  id: string;
  schedule_id: string | null;
  schedule_name: string | null;
  report_type: ReportType;
  format: ReportFormat;
  title: string;
  site_id: string | null;
  site_name: string | null;
  period_days: number | null;
  status: "completed" | "failed";
  error: string | null;
  period_start: string | null;
  period_end: string | null;
  file_name: string;
  size_bytes: number;
  sha256: string;
  row_count: number;
  summary: string;
  requested_by_name: string | null;
  created_at: string;
  expires_at: string;
}

export interface ReportSchedule {
  id: string;
  name: string;
  report_type: ReportType;
  format: ReportFormat;
  site_id: string | null;
  site_name: string | null;
  frequency: ReportFrequency;
  hour: number;
  weekday: number;
  day_of_month: number;
  timezone: string;
  enabled: boolean;
  owner_user_id: string | null;
  owner_name: string | null;
  next_run_at: string;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
}

// --- Assets (S7.4) ----------------------------------------------------------------

export type AssetCategory =
  | "laptop"
  | "desktop"
  | "server"
  | "network"
  | "printer"
  | "monitor"
  | "phone"
  | "peripheral"
  | "other";
export type AssetStatus = "in_stock" | "assigned" | "in_repair" | "retired";
export type WarrantyState = "none" | "ok" | "expiring" | "expired";

export interface AssetItem {
  id: string;
  asset_tag: string;
  name: string;
  category: AssetCategory;
  manufacturer: string;
  model: string;
  serial_number: string;
  status: AssetStatus;
  site_id: string | null;
  site_name: string | null;
  department_id: string | null;
  department_name: string | null;
  device_id: string | null;
  device_hostname: string | null;
  network_device_id: string | null;
  network_device_name: string | null;
  assignee_name: string;
  assignee_email: string;
  supplier: string;
  purchase_date: string | null;
  purchase_cost: string | null;
  warranty_expires_on: string | null;
  warranty_state: WarrantyState;
  warranty_days_left: number | null;
  notes: string;
  retired_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AssetEventItem {
  id: string;
  kind: "created" | "updated" | "status_changed" | "warranty_expiring" | "warranty_expired";
  author_name: string | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface AssetDetail extends AssetItem {
  events: AssetEventItem[];
}

export interface AssetSummary {
  total: number;
  by_status: Record<AssetStatus, number>;
  warranty_expiring: number;
  warranty_expired: number;
  warranty_notice_days: number;
}

export interface AssetLinkCandidate {
  kind: "device" | "network_device";
  id: string;
  name: string;
  site_id: string | null;
  site_name: string | null;
}
