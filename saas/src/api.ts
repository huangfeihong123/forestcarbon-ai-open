// FastAPI 后端客户端。生产（同源部署）base 为空；开发（vite dev，任意端口）默认后端 8000（CORS 已开）。
// 用 import.meta.env.DEV 判定，避免硬编码 dev 端口（web=5173/saas=5174 都成立）。可用 VITE_API_BASE 覆盖。
export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ??
  (import.meta.env.DEV ? "http://127.0.0.1:8000" : "");

// demo 端点用固定项目号（隔离注册表，可复现）；真实项目上传另走 upload。
export const DEMO_PID = "demo";

// ————— 令牌（localStorage）—————
const TOKEN_KEY = "fc_token";
export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

export class AuthError extends Error {}
// 抛 401：清令牌 + 派发全局事件（App 监听后回登录页）
function authExpired(msg: string): never {
  clearToken();
  window.dispatchEvent(new Event("fc-auth-expired"));
  throw new AuthError(msg);
}

function authHeaders(): Record<string, string> {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
}
// SSE：EventSource 无法设 header → 令牌走 query（后端 guard 同时认 access_token）
export function withToken(url: string): string {
  const t = getToken();
  return t ? url + (url.includes("?") ? "&" : "?") + "access_token=" + encodeURIComponent(t) : url;
}

async function jget<T>(path: string): Promise<T> {
  const r = await fetch(API_BASE + path, { headers: authHeaders() });
  if (r.status === 401) authExpired("会话已过期，请重新登录");
  if (!r.ok) throw new Error(`${r.status} ${await r.text().catch(() => "")}`.slice(0, 200));
  return r.json() as Promise<T>;
}

// ————— 类型（对齐后端响应）—————
export interface Metric { name: string; value: number | string; }
export interface CarbonEyeSummary {
  project_name: string; template_version: string; plot_count: number;
  forest_types: string[]; metrics: Metric[]; notes: string[];
  eco_region?: string | null; model_status?: string | null; model_status_label?: string | null;
  r2?: number | null; rmse?: number | null; pool_samples?: number | null;
  carbon_model?: string | null; quantity_label?: string | null; domain?: string | null;
  methodology_name?: string | null; methodology_code?: string | null;
  methodology_status?: string | null; domain_disclaimer?: string | null;
  carbon_pools?: string[]; legal_basis?: string[];
}
export interface CarbonEyeRun { summary: CarbonEyeSummary; report_path?: string | null; }

export interface Anomaly {
  anomaly_id: string; risk_level: "high" | "medium" | "low"; type: string;
  ndvi_change: number; drop_frac?: number; lat: number; lon: number;
  confidence?: string; sar_dvh?: number; confidence_note?: string;
}
export interface RsEvidence {
  ok: boolean; reason?: string; name: string; meta?: Record<string, unknown>;
  baseline_png?: string; monitoring_png?: string; annotated_png?: string;
  anomalies: Anomaly[]; stats: Record<string, any>; boundary_rings?: number[][][];
  cache_key: string; cached?: boolean;
}
export interface ViewData {
  project: { name: string; id: string; owner: string; doe_name: string; methodology: string; time_range: string; ecological_zone: string };
  report: { id: string; date: string };
  boundary: { points: number | string; declared_area: string; measured_area: number | string; deviation: string; deviation_pct: string };
  anomalies: { id: string; location: string; risk: string; area: number | string; lat: number | string; lon: number | string; action: string }[];
  compliance: { land_history: string; wetland: string; carbon_layer: string; disturbance: string };
  compliance_stats: { remote_verified: number; remote_support: number; manual_required: number };
  compliance_verdict?: { legal?: boolean; classified?: boolean; warnings?: string[]; banned_hit?: string };
  data_sources: { type: string; satellite: string; date: string; resolution: string; cloud_cover: string; license: string }[];
  missing_items: string[];
  annotated_png?: string;
}
export interface AuditEvent { [k: string]: unknown; }
export interface DomainCatalogItem {
  domain: string; label: string; tier: string; maturity?: string;
  methodology_status?: string; demo_available?: boolean; carbon_pools?: string[];
  [k: string]: unknown;
}

export interface AuthUser { sub: string; name: string; tenant_id: string; role: string; anonymous?: boolean; }
export interface LoginResult { token: string; user: AuthUser; auth_enforced: boolean; expires_in: number; }

export const api = {
  async login(username: string, password: string): Promise<LoginResult> {
    const r = await fetch(`${API_BASE}/auth/login`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (r.status === 401) throw new AuthError("用户名或口令错误");
    if (!r.ok) throw new Error(`${r.status} ${await r.text().catch(() => "")}`.slice(0, 200));
    const data = (await r.json()) as LoginResult;
    setToken(data.token);
    return data;
  },
  me: () => jget<{ user: AuthUser; auth_enforced: boolean }>("/auth/me"),

  health: () => jget<{ status?: string; [k: string]: unknown }>("/health"),
  domains: () => jget<{ domains?: DomainCatalogItem[]; catalog?: DomainCatalogItem[]; [k: string]: unknown }>("/domains/catalog"),
  dataSourceStatus: () => jget<{ adapters: unknown; gee: any }>(`/projects/${DEMO_PID}/data-sources/status`),

  carbonEyeDemo: (dataset: string, domain?: string) =>
    jget<CarbonEyeRun>(`/projects/${DEMO_PID}/carbon-eye/demo?dataset=${dataset}${domain ? `&domain=${domain}` : ""}`),
  carbonEyeStreamUrl: (dataset: string, domain?: string) =>
    withToken(`${API_BASE}/projects/${DEMO_PID}/carbon-eye/demo-stream?dataset=${dataset}${domain ? `&domain=${domain}` : ""}`),
  flywheel: () => jget<any>(`/projects/${DEMO_PID}/carbon-eye/flywheel-demo`),

  rsDemo: (dataset: string, refresh = false) =>
    jget<RsEvidence>(`/projects/${DEMO_PID}/rs-evidence/demo?dataset=${dataset}${refresh ? "&refresh=true" : ""}`),
  // 客户自定义：预置地理位置 + 自选时间范围/领域跑变化检测（只读安全）→ 返回 cache_key(报告 token)
  rsRun: (opts: { dataset: string; baselineStart: string; baselineEnd: string; monitoringStart: string; monitoringEnd: string; domain?: string; refresh?: boolean }) => {
    const q = new URLSearchParams({
      dataset: opts.dataset, baseline_start: opts.baselineStart, baseline_end: opts.baselineEnd,
      monitoring_start: opts.monitoringStart, monitoring_end: opts.monitoringEnd,
    });
    if (opts.domain) q.set("domain", opts.domain);
    if (opts.refresh) q.set("refresh", "true");
    return jget<RsEvidence>(`/projects/${DEMO_PID}/rs-evidence/run?${q.toString()}`);
  },
  // 同 run，但 SSE 实时进度（首次自定义窗真拉 ~1-2 分钟）；EventSource 走 access_token query。
  rsRunStreamUrl: (opts: { dataset: string; baselineStart: string; baselineEnd: string; monitoringStart: string; monitoringEnd: string; domain?: string }) => {
    const q = new URLSearchParams({
      dataset: opts.dataset, baseline_start: opts.baselineStart, baseline_end: opts.baselineEnd,
      monitoring_start: opts.monitoringStart, monitoring_end: opts.monitoringEnd,
    });
    if (opts.domain) q.set("domain", opts.domain);
    return withToken(`${API_BASE}/projects/${DEMO_PID}/rs-evidence/run-stream?${q.toString()}`);
  },
  // 生成 DOE 报告（HTML→PDF，落 artifacts/reports/）→ 返回可查看文件名
  genReport: (token: string) =>
    jget<{ ok: boolean; filename: string; format: string }>(
      `/projects/${DEMO_PID}/rs-evidence/report?token=${encodeURIComponent(token)}`),
  // 角色工作台体检数据（与报告同源 build_view_data）：风险/合规/方法学自检/待补清单。
  multiviewData: (opts: { token?: string; dataset?: string }) => {
    const q = new URLSearchParams();
    if (opts.token) q.set("token", opts.token);
    else if (opts.dataset) q.set("dataset", opts.dataset);
    return jget<ViewData>(`/projects/${DEMO_PID}/reports/multiview/data?${q.toString()}`);
  },
  // 客户分层报告（doe/dev/owner 三视角 × filing/doe_full 双模式）→ 真 .docx / html。
  // token 优先（上传/加载证据后的缓存键）；否则用 demo dataset。
  genMultiviewReport: (opts: { view: string; mode: string; fmt?: string; token?: string; dataset?: string }) => {
    const q = new URLSearchParams({ view: opts.view, mode: opts.mode, fmt: opts.fmt ?? "docx" });
    if (opts.token) q.set("token", opts.token);
    else if (opts.dataset) q.set("dataset", opts.dataset);
    return jget<{ ok: boolean; filename: string; format: string; view: string; mode: string }>(
      `/projects/${DEMO_PID}/reports/multiview?${q.toString()}`);
  },
  // window.open 无法设 Authorization 头 → 鉴权开启时令牌走 access_token query
  reportViewUrl: (filename: string) => withToken(`${API_BASE}/reports/view/${encodeURIComponent(filename)}`),
  // 下载报告：fetch 成 blob + <a download> 触发（避开 await 后 window.open 被浏览器弹窗拦截 → 下载失败）
  async downloadReport(filename: string): Promise<void> {
    const r = await fetch(withToken(`${API_BASE}/reports/view/${encodeURIComponent(filename)}`), { headers: authHeaders() });
    if (r.status === 401) authExpired("会话已过期，请重新登录");
    if (!r.ok) throw new Error(`下载失败 ${r.status}`);
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },

  pilot: (dataset: string) => jget<any>(`/projects/${DEMO_PID}/pilot/metrics?dataset=${dataset}`),
  audit: (limit = 50) => jget<{ events: AuditEvent[] }>(`/projects/${DEMO_PID}/audit/events?limit=${limit}`),
  validateSource: (name: string, resolution?: number) =>
    jget<any>(`/projects/compliance/data-source/validate?name=${encodeURIComponent(name)}${resolution ? `&resolution=${resolution}` : ""}`),

  async rsUpload(form: FormData): Promise<RsEvidence> {
    const r = await fetch(`${API_BASE}/projects/${DEMO_PID}/rs-evidence/upload`,
      { method: "POST", body: form, headers: authHeaders() });
    if (r.status === 401) authExpired("会话已过期，请重新登录");
    if (!r.ok) throw new Error(`${r.status} ${await r.text().catch(() => "")}`.slice(0, 200));
    return r.json();
  },
};
