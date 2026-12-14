export interface ThemeData {
  name: string;
  mode: string;
  generation: string;
  colors: Record<string, string>;
}

export interface DeviceInfo {
  connected: boolean;
  state: string;
  serial: string | null;
  model: string | null;
  reverse_active: boolean;
  battery_pct: number | null;
  battery_temp_c: number | null;
  charging: boolean | null;
  notification_sound?: string | null;
  error: string | null;
}

export interface GpuProcess {
  pid: number;
  name: string;
  label: string;
  used_mb: number;
}

export interface GpuItem {
  index: number;
  uuid: string;
  name: string;
  short_name: string;
  util_gpu: number;
  util_mem: number;
  mem_used_mb: number;
  mem_total_mb: number;
  mem_pct: number;
  temp_c: number;
  power_w: number | null;
  power_limit_w: number | null;
  power_pct: number;
  fan_pct: number | null;
  clock_gr_mhz: number | null;
  clock_mem_mhz: number | null;
  pstate: string;
  processes: GpuProcess[];
}

export interface GpuHistoryPoint {
  t: number;
  util: number;
  mem_pct: number;
  mem_used_mb: number;
  temp_c: number;
  power_w: number;
}

export interface GpuData {
  available: boolean;
  backend?: string;
  error: string | null;
  gpus: GpuItem[];
  totals: {
    mem_used_mb: number;
    mem_total_mb: number;
    mem_pct: number;
    power_w: number;
    power_limit_w: number;
    max_temp_c: number;
  };
  history?: Record<string, GpuHistoryPoint[]>;
}

export interface StrataSlot {
  slot: number | null;
  state: string | null;
  prompt_tokens: number | null;
  generated: number | null;
  held_tokens: number | null;
  elapsed_s: number | null;
  tok_s: number | null;
}

export interface StrataHistoryPoint {
  t: number;
  tok_s: number;
  prefill_tok_s: number;
  active: number;
}

export interface StrataData {
  online: boolean;
  auth_required?: boolean;
  url: string | null;
  state: string;
  boot_time: number | null;
  model: string | null;
  shape_title: string | null;
  loaded: boolean;
  context: number | null;
  rates: {
    answer_tok_s: number | null;
    prefill_tok_s: number | null;
  };
  work: {
    active: number;
    queued: number;
    waiting: number;
    occupied_slots: number | null;
    slots_effective: number | null;
    slots: StrataSlot[];
  };
  topology: {
    mode: string | null;
    configured_split: string | null;
    selected_devices: number[];
    gpu_roles: Record<string, string>;
    stages: Array<{ stage: number; layer_start: number; layer_end: number; device_index: number | null }>;
  };
  totals: {
    since: number | null;
    requests: number;
    prompt_tokens: number;
    output_tokens: number;
  };
  recent: Array<{
    id: string | null;
    time: number | null;
    duration_s: number | null;
    finish: string | null;
    prompt_tokens: number | null;
    reused: number | null;
    output_tokens: number | null;
    first_engine_token_s: number | null;
  }>;
  history?: StrataHistoryPoint[];
}

export interface SystemHistoryPoint {
  t: number;
  cpu_pct: number;
  ram_pct: number;
  net_rx_mbs: number;
  net_tx_mbs: number;
}

export interface SystemData {
  available: boolean;
  cpu: {
    percent: number;
    cores: number;
    temp_c: number | null;
    load_1m: number;
    load_5m: number;
    load_15m: number;
  };
  ram: {
    used_gb: number;
    total_gb: number;
    percent: number;
    swap_used_gb: number;
    swap_total_gb: number;
  };
  net: {
    iface: string;
    rx_mbs: number;
    tx_mbs: number;
  };
  disks: Array<{
    mount: string;
    label: string;
    used_gb: number;
    total_gb: number;
    percent: number;
  }>;
  nvme_temps: Array<{ name: string; temp_c: number }>;
  top_processes: Array<{ pid: number; name: string; ram_mb: number }>;
  history?: SystemHistoryPoint[];
}

export interface WeatherData {
  available: boolean;
  location: string;
  temp_c: number | null;
  feels_like_c: number | null;
  humidity_pct: number | null;
  wind_kmh: number | null;
  condition: string;
  icon: string;
  today_min_c: number | null;
  today_max_c: number | null;
  precip_prob_pct: number | null;
  sunrise?: string | null;
  sunset?: string | null;
  uv_max?: number | null;
  hourly: Array<{
    hour: string;
    temp_c: number | null;
    precip_prob: number;
    icon: string;
  }>;
  daily?: Array<{
    day: string;
    min_c: number | null;
    max_c: number | null;
    precip_prob: number;
    icon: string;
  }>;
  updated_at: number | null;
  error: string | null;
}

export interface CalendarEvent {
  uid: string;
  title: string;
  location: string | null;
  calendar?: string | null;
  calendar_idx?: number;
  all_day: boolean;
  start_ts: number;
  end_ts: number;
  start_label: string;
  end_label: string;
  date: string;
  is_today: boolean;
  ongoing: boolean;
  passed: boolean;
  minutes_until: number;
}

export interface CalendarData {
  configured: boolean;
  available: boolean;
  calendar_count?: number;
  events_today: CalendarEvent[];
  events_tomorrow: CalendarEvent[];
  next_event: CalendarEvent | null;
  updated_at: number | null;
  error: string | null;
}

export interface HnStory {
  id: number;
  title: string;
  url: string;
  hn_url: string;
  domain: string;
  score: number;
  comments: number;
  by: string;
  time: number;
}

export interface HackerNewsData {
  available: boolean;
  feeds: {
    top: HnStory[];
    best: HnStory[];
    show: HnStory[];
  };
  updated_at: number | null;
  error: string | null;
}

export interface TokenBreakdown {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  reasoning: number;
  total: number;
}

export interface AiSession {
  id: string;
  raw_id: string;
  provider: "antigravity" | "hermes";
  title: string;
  preview?: string | null;
  status: "attention" | "running" | "idle" | "completed";
  attention_reason?: string | null;
  phase: string | null;
  tool: string | null;
  source: string;
  model: string | null;
  project: string | null;
  git_branch?: string | null;
  step_count?: number;
  message_count?: number;
  tool_call_count?: number;
  api_call_count?: number;
  started_at?: number | null;
  ended_at?: number | null;
  updated_at: number | null;
  last_activity?: string | null;
  tokens: TokenBreakdown | null;
  cost_usd: number | null;
  error?: string | null;
}

export interface UsageTotals {
  sessions: number;
  api_calls: number;
  tool_calls?: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
}

export interface ModelUsageRow {
  model: string;
  sessions: number;
  api_calls?: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
}

export interface HermesData {
  available: boolean;
  gateway: {
    state: string;
    active_agents: number;
    active_work: unknown;
    needs_attention: boolean;
    attention_reason?: string | null;
    platforms: Record<string, { state: string | null; needs_attention: boolean; error_message: string | null }>;
  };
  sessions: AiSession[];
  usage_today: UsageTotals;
  usage_7d: UsageTotals;
  models_today: ModelUsageRow[];
  models_7d: ModelUsageRow[];
}

export interface QuotaLimitItem {
  title: string;
  label: string;
  percent: number;
  resets_at: number | null;
}

export interface AntigravityQuota {
  available: boolean;
  stale: boolean;
  refreshing?: boolean;
  updated_at?: number | null;
  limits: QuotaLimitItem[];
  today_prompts: number;
  today_sessions?: number;
  today_total_tokens: number;
  recent_days: Array<{ date: string; tokens: number }>;
}

export interface AntigravityData {
  available: boolean;
  sessions: AiSession[];
  summary: {
    running: number;
    attention: number;
    sessions_today: number;
    steps_today: number;
  };
  quota?: AntigravityQuota;
  usage_today: UsageTotals;
  usage_7d: UsageTotals;
  models_today: ModelUsageRow[];
  models_7d: ModelUsageRow[];
}

export interface AlertItem {
  id: string;
  kind: "attention" | "done" | "warning" | "info";
  source: "antigravity" | "hermes" | "strata" | "gpu" | "calendar" | "device" | "system";
  title: string;
  detail: string;
  session_id: string | null;
  created_at: number;
  dismissed: boolean;
}

export interface AlertsState {
  active_count: number;
  active: AlertItem[];
  recent: AlertItem[];
}

export interface AutoSwitchState {
  enabled: boolean;
  paused_s: number;
  reason: string | null;
}

export interface TelemetrySnapshot {
  current_view?: ViewTab;
  auto_switch?: AutoSwitchState;
  server_time: number;
  theme: ThemeData;
  device: DeviceInfo;
  gpu: GpuData;
  strata: StrataData;
  system: SystemData;
  hermes: HermesData;
  antigravity: AntigravityData;
  weather: WeatherData;
  calendar: CalendarData;
  hn: HackerNewsData;
  alerts: AlertsState;
}

export type ViewTab = "desk" | "gpus" | "strata" | "system" | "sessions" | "usage" | "hn";
export type HistoryWindow = "10m" | "1h" | "24h";
