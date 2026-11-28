import { useEffect, useRef, useState, type ChangeEvent } from "react";
import {
  api, API_BASE, DEMO_PID,
  type CarbonEyeSummary, type RsEvidence, type Anomaly,
  type AuditEvent, type DomainCatalogItem, type ViewData,
} from "./api";

const DISCLAIMER =
  "本工作台为 DOE 第三方遥感辅助验证工具，输出为辅助验证/靶向核查参考，不替代法定现场核查与地面实测；生物量绝对精度不作为减排量核算依据。";

function Disclaimer() {
  return <div className="disclaimer-bar">⚠ {DISCLAIMER}</div>;
}

function useAsync<T>() {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<T>) => {
    setLoading(true); setError(null);
    try { setData(await fn()); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setLoading(false); }
  };
  return { data, loading, error, run, setData };
}

// ============ 仪表盘 ============
export function Dashboard({ onNav }: { onNav: (v: string) => void }) {
  const health = useAsync<{ status?: string }>();
  const domains = useAsync<any>();
  useEffect(() => {
    health.run(api.health);
    domains.run(api.domains);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const cat: DomainCatalogItem[] =
    domains.data?.domains ?? domains.data?.catalog ?? (Array.isArray(domains.data) ? domains.data : []);
  const live = cat.filter((d) => (d as any).runnable ?? d.demo_available).length;

  const cards = [
    { k: "后端服务", v: health.error ? "离线" : (health.data ? "在线" : "…"), sub: health.error ? health.error.slice(0, 40) : `${API_BASE || "同源"}`, crit: !!health.error },
    { k: "碳汇领域垂直", v: cat.length || "…", sub: `${live} 个可跑 demo` },
    { k: "拳头能力", v: "变化检测", sub: "光学 + SAR 双源佐证" },
    { k: "报告标准", v: "DOE 专用版", sub: "9 章 · §9.3/9.4/9.8" },
  ];

  const quick = [
    { key: "change", title: "遥感变化检测", desc: "上传/选择项目边界，两期真影像 NDVI 变化 → 疑点标注 + 靶向核查清单。", cta: "开始核查" },
    { key: "carboneye", title: "碳眼引擎", desc: "多源特征融合生物量交叉验证，样地代表性审查 + 飞轮训练。", cta: "运行引擎" },
    { key: "compliance", title: "数据源合规校验", desc: "禁用源硬阻断 + 涉密判定 + CGCS2000 声明。", cta: "校验数据源" },
  ];

  return (
    <>
      <div className="page-head">
        <div className="page-title">仪表盘</div>
        <div className="page-lede">三级验证链核查工作台总览 · 辅助验证 / 靶向核查 / 动态监测</div>
      </div>
      <div style={{ marginBottom: 18 }}><Disclaimer /></div>
      <div className="grid g4" style={{ marginBottom: 22 }}>
        {cards.map((c) => (
          <div className="panel stat-card" key={c.k}>
            <div className="k">{c.k}</div>
            <div className="v" style={c.crit ? { color: "var(--crit)" } : undefined}>{c.v}</div>
            <div className="sub">{c.sub}</div>
          </div>
        ))}
      </div>
      <div className="panel">
        <div className="panel-head"><div><h2>快捷核查</h2><div className="sub">选择一个模块开始</div></div></div>
        <div className="panel-pad grid g3">
          {quick.map((q) => (
            <div key={q.key} className="panel panel-pad" style={{ boxShadow: "none", background: "var(--bg)" }}>
              <div style={{ fontWeight: 700, fontSize: 15.5, marginBottom: 8 }}>{q.title}</div>
              <div style={{ fontSize: 13, color: "var(--ink-500)", minHeight: 54 }}>{q.desc}</div>
              <button className="btn btn-primary btn-sm" style={{ marginTop: 12 }} onClick={() => onNav(q.key)}>{q.cta} →</button>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

// ============ 领域垂直目录 ============
const TIER_CHIP: Record<string, string> = { A: "chip-ok", B: "chip-info", C: "chip-muted" };
const METH_CHIP: Record<string, { cls: string; label: string }> = {
  ccer_methodology: { cls: "chip-ok", label: "CCER 方法学" },
  national_strategy_no_methodology: { cls: "chip-warn", label: "无全国方法学" },
  exploratory: { cls: "chip-muted", label: "预研中" },
};
export function Domains({ onRunChange }: { onRunChange: () => void }) {
  const q = useAsync<any>();
  useEffect(() => { q.run(api.domains); /* eslint-disable-next-line */ }, []);
  const cat: DomainCatalogItem[] =
    q.data?.domains ?? q.data?.catalog ?? (Array.isArray(q.data) ? q.data : []);
  return (
    <>
      <div className="page-head">
        <div className="page-title">碳汇领域垂直目录</div>
        <div className="page-lede">按 A/B/C 复用档分级 · CCER 方法学状态诚实标注 · demo 可用性</div>
      </div>
      <div className="panel">
        <div className="panel-head"><div><h2>领域清单</h2><div className="sub">{cat.length} 个领域</div></div></div>
        {q.loading && <div className="empty">加载中…</div>}
        {q.error && <div className="empty" style={{ color: "var(--crit)" }}>加载失败：{q.error}</div>}
        {!q.loading && !q.error && (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>领域</th><th>复用档</th><th>方法学状态</th><th>碳库</th><th>demo</th><th></th></tr></thead>
              <tbody>
                {cat.map((d) => {
                  const meth = METH_CHIP[d.methodology_status ?? ""] ?? { cls: "chip-muted", label: d.methodology_status ?? "—" };
                  const runnable = (d as any).runnable ?? d.demo_available;
                  return (
                    <tr key={d.domain}>
                      <td style={{ fontWeight: 700 }}>{(d as any).name ?? d.label ?? d.domain}</td>
                      <td><span className={`chip ${TIER_CHIP[d.tier] ?? "chip-muted"}`}>{d.tier} 档</span></td>
                      <td><span className={`chip ${meth.cls}`}>{meth.label}</span></td>
                      <td style={{ fontSize: 12.5, color: "var(--ink-500)" }}>{(d.carbon_pools ?? []).join(" · ") || "—"}</td>
                      <td>{runnable ? <span className="chip chip-ok">可跑</span> : <span className="chip chip-muted">预研</span>}</td>
                      <td>{runnable && <button className="btn btn-outline btn-sm" onClick={onRunChange}>▶ 变化检测</button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

// ============ 变化检测 ============
const RS_DATASETS = [
  { key: "heilongjiang", label: "合成林业演示区 A", domain: "forestry",
    bl: ["2019-06-01", "2019-09-15"], mo: ["2024-06-01", "2024-09-15"] },
  { key: "mangrove", label: "合成蓝碳演示区", domain: "bluecarbon",
    bl: ["2019-01-01", "2019-04-30"], mo: ["2024-01-01", "2024-04-30"] },
];
// 碳汇领域（客户自选）
const RS_DOMAINS = [
  { key: "forestry", label: "林业造林碳汇" },
  { key: "bluecarbon", label: "红树林蓝碳" },
  { key: "soil", label: "土壤有机碳" },
];
function riskChip(level: string) {
  const cls = level === "high" ? "chip-crit" : level === "medium" ? "chip-warn" : "chip-ok";
  return <span className={`chip ${cls}`}>{level}</span>;
}
function confCell(a: Anomaly) {
  if (!a.confidence || a.confidence === "n/a") return "—";
  if (a.confidence === "high") return <span className="chip chip-crit">高 · SAR 佐证（VH {a.sar_dvh}dB）</span>;
  return <span className="chip chip-warn">仅光学 · 需区分潮汐/物候</span>;
}
function ReportButton({ token }: { token: string }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const gen = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.genReport(token);
      window.open(api.reportViewUrl(r.filename), "_blank", "noopener");
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <span>
      <button className="btn btn-outline" onClick={gen} disabled={busy}>
        {busy ? <><span className="spin" style={{ borderTopColor: "var(--forest-500)" }} /> 生成报告…</> : "生成 DOE 专用版报告 ↗"}
      </button>
      {err && <span style={{ color: "var(--crit)", fontSize: 12, marginLeft: 8 }}>{err}</span>}
    </span>
  );
}

const VIEW_OPTS = [
  { key: "doe", label: "DOE 审查机构（深蓝·证据包）" },
  { key: "dev", label: "碳资产开发公司（绿·可提交版）" },
  { key: "owner", label: "项目业主（暖棕·管理摘要）" },
];
const MODE_OPTS = [
  { key: "filing", label: "备案精简版（隐藏技术细节）" },
  { key: "doe_full", label: "核查完整版（全量证据/方法学逐条）" },
];

// 客户分层报告：生成真 .docx（客户设计模板 base_report + 三视角继承）。
// fixedView 设定时锁死视角（角色工作台用），隐藏视角下拉。
function CustomerReports({ token, dataset, fixedView, title, buttonLabel, defaultMode = "filing" }:
  { token?: string; dataset?: string; fixedView?: string; title?: string; buttonLabel?: string; defaultMode?: string }) {
  const [view, setView] = useState(fixedView ?? "doe");
  const [mode, setMode] = useState(defaultMode);
  const [fmt, setFmt] = useState("docx");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const gen = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api.genMultiviewReport({ view: fixedView ?? view, mode, fmt, token, dataset });
      window.open(api.reportViewUrl(r.filename), "_blank", "noopener");
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <div className="panel" style={{ marginTop: 18 }}>
      <div className="panel-head">
        <div><h2>{title ?? "客户分层报告 · 一键出 Word"}</h2>
          <div className="sub">套用客户设计模板，导出真 .docx（可直接 Word 编辑）</div></div>
      </div>
      <div className="panel-pad">
        <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 12 }}>
          {!fixedView && (
          <div className="field" style={{ minWidth: 260 }}>
            <label>报告视角（客户群体）</label>
            <select value={view} onChange={(e) => setView(e.target.value)}>
              {VIEW_OPTS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>)}
          <div className="field" style={{ minWidth: 260 }}>
            <label>严格程度模式</label>
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              {MODE_OPTS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <div className="field" style={{ minWidth: 130 }}>
            <label>格式</label>
            <select value={fmt} onChange={(e) => setFmt(e.target.value)}>
              <option value="docx">Word (.docx)</option>
              <option value="pdf">PDF</option>
              <option value="html">HTML 预览</option>
            </select>
          </div>
          <button className="btn btn-primary" onClick={gen} disabled={busy}>
            {busy ? <><span className="spin" /> 生成中…</> : (buttonLabel ?? "生成报告 ↗")}
          </button>
          {err && <span style={{ color: "var(--crit)", fontSize: 12 }}>{err}</span>}
        </div>
        <div className="sub" style={{ marginTop: 10 }}>
          诚实边界：法定认定项（土地权属/湿地/额外性）标「待确认/非遥感核查项」，仅工具真产出项判「已核实」。
        </div>
      </div>
    </div>
  );
}

export function EvidenceResult({ d, hideReport }: { d: RsEvidence; hideReport?: boolean }) {
  const s = d.stats ?? {};
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 18 }}>
        <div className="panel stat-card"><div className="k">疑点总数</div><div className="v">{s.n_anomaly ?? d.anomalies.length}</div><div className="sub">边界内检出</div></div>
        <div className="panel stat-card"><div className="k">高风险</div><div className="v" style={{ color: "var(--crit)" }}>{d.anomalies.filter((a) => a.risk_level === "high").length}</div><div className="sub">建议优先现场核实</div></div>
        <div className="panel stat-card"><div className="k">边界面积</div><div className="v">{s.boundary_area_ha ?? "—"}</div><div className="sub">ha · {s.boundary_blocks ?? "—"} 地块</div></div>
        <div className="panel stat-card"><div className="k">ΔNDVI 均值</div><div className="v">{s.ndvi_change_mean ?? "—"}</div><div className="sub">[{s.ndvi_change_min}, {s.ndvi_change_max}]</div></div>
      </div>

      <div className="panel" style={{ marginBottom: 18 }}>
        <div className="panel-head"><div><h2>真影像证据</h2><div className="sub">{d.name} · 四角与疑点框已注经纬度</div></div></div>
        <div className="panel-pad">
          <div className="evi-imgs">
            {[["baseline_png", "基线影像（项目前）"], ["monitoring_png", "监测影像（本核算期）"], ["annotated_png", "边界叠加 + 疑点标注"]].map(([k, cap]) => {
              const b64 = (d as any)[k] as string;
              return b64 ? (
                <div className="evi-img" key={k}>
                  <img src={`data:image/png;base64,${b64}`} alt={cap} />
                  <div className="cap">{cap}</div>
                </div>
              ) : null;
            })}
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><div><h2>疑点斑块与靶向核查清单</h2><div className="sub">GNSS 坐标供现场靶向</div></div></div>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>疑点</th><th>类型</th><th>风险</th><th>ΔNDVI</th><th>强降占比</th><th>中心坐标 (N, E)</th><th>置信 / SAR</th></tr></thead>
            <tbody>
              {d.anomalies.length === 0 && <tr><td colSpan={7} className="empty">边界内未检出显著变化疑点（NDVI 稳定）。</td></tr>}
              {d.anomalies.map((a) => (
                <tr key={a.anomaly_id} className={`sev-stripe sev-${a.risk_level}`}>
                  <td style={{ fontWeight: 700 }}>{a.anomaly_id}</td>
                  <td>{a.type}</td>
                  <td>{riskChip(a.risk_level)}</td>
                  <td className="tnum">{a.ndvi_change}</td>
                  <td className="tnum">{a.drop_frac ?? "—"}</td>
                  <td className="mono tnum">{a.lat}, {a.lon}</td>
                  <td>{confCell(a)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {typeof s.sar_note === "string" && <div className="disclaimer-bar" style={{ marginTop: 16 }}>{s.sar_note}</div>}
      {!hideReport && <CustomerReports token={d.cache_key} />}
    </>
  );
}

export function ChangeDetection() {
  const [dataset, setDataset] = useState("heilongjiang");
  const ev = useAsync<RsEvidence>();
  const run = () => ev.run(() => api.rsDemo(dataset));
  const d = ev.data;
  return (
    <>
      <div className="page-head">
        <div className="page-title">边界卫士 · 遥感变化检测</div>
        <div className="page-lede">真 Sentinel-2 双期影像 → NDVI 时序变化 → 边界内疑点标注（相对变化，不依赖绝对生物量精度）</div>
      </div>
      <div className="panel panel-pad" style={{ marginBottom: 18 }}>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 260 }}>
            <label>监测区数据集（内置 demo 边界）</label>
            <select value={dataset} onChange={(e) => setDataset(e.target.value)}>
              {RS_DATASETS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <button className="btn btn-primary" onClick={run} disabled={ev.loading}>
            {ev.loading ? <><span className="spin" /> 拉取真影像…</> : "▶ 跑变化检测"}
          </button>
          {d?.ok && d.cache_key && <ReportButton token={d.cache_key} />}
        </div>
        {ev.error && <div style={{ color: "var(--crit)", fontSize: 13, marginTop: 12 }}>失败：{ev.error}</div>}
      </div>

      {d && d.ok && <EvidenceResult d={d} />}
      {d && !d.ok && <div className="panel empty" style={{ color: "var(--crit)" }}>{d.reason}</div>}
      {!d && !ev.loading && <div className="panel empty">选择监测区并点击「跑变化检测」——将真拉两期 Sentinel-2 影像。</div>}
    </>
  );
}

// ============ 真实项目上传核查 ============
export function ProjectUpload() {
  const [file, setFile] = useState<File | null>(null);
  const [f, setF] = useState({
    project_name: "我的造林碳汇项目",
    baseline_start: "2019-06-01", baseline_end: "2019-09-15",
    monitoring_start: "2024-06-01", monitoring_end: "2024-09-15",
    expect_afforestation: true, domain: "forestry",
    methodology: "", crediting_period: "", monitoring_period: "",
    authorization_ref: "", project_data_source: "",
  });
  const ev = useAsync<RsEvidence>();
  const set = (k: keyof typeof f) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setF({ ...f, [k]: e.target.type === "checkbox" ? (e.target as HTMLInputElement).checked : e.target.value });

  const submit = () => {
    if (!file) return;
    const fd = new FormData();
    fd.append("boundary_file", file);
    Object.entries(f).forEach(([k, v]) => fd.append(k, String(v)));
    ev.run(() => api.rsUpload(fd));
  };
  const d = ev.data;

  return (
    <>
      <div className="page-head">
        <div className="page-title">真实项目上传核查</div>
        <div className="page-lede">上传项目边界 GeoJSON + 时间窗 + 合规溯源 → 真拉两期 Sentinel-2 → 边界内变化检测 + 靶向清单 + DOE 报告</div>
      </div>
      <div className="grid g2" style={{ alignItems: "start" }}>
        <div className="panel">
          <div className="panel-head"><div><h2>项目参数</h2><div className="sub">边界矢量 + 基线/监测时间窗</div></div></div>
          <div className="panel-pad grid" style={{ gap: 14 }}>
            <div className="field">
              <label>项目边界 GeoJSON（Polygon / MultiPolygon / FeatureCollection）*</label>
              <input type="file" accept=".geojson,.json,application/geo+json,application/json"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              {file && <span style={{ fontSize: 12, color: "var(--forest-600)" }}>已选：{file.name}</span>}
            </div>
            <div className="field"><label>项目名称</label><input value={f.project_name} onChange={set("project_name")} /></div>
            <div className="row">
              <div className="field" style={{ flex: 1 }}><label>基线起</label><input type="date" value={f.baseline_start} onChange={set("baseline_start")} /></div>
              <div className="field" style={{ flex: 1 }}><label>基线止</label><input type="date" value={f.baseline_end} onChange={set("baseline_end")} /></div>
            </div>
            <div className="row">
              <div className="field" style={{ flex: 1 }}><label>监测起</label><input type="date" value={f.monitoring_start} onChange={set("monitoring_start")} /></div>
              <div className="field" style={{ flex: 1 }}><label>监测止</label><input type="date" value={f.monitoring_end} onChange={set("monitoring_end")} /></div>
            </div>
            <div className="row">
              <div className="field" style={{ flex: 1 }}>
                <label>碳汇领域</label>
                <select value={f.domain} onChange={set("domain")}>
                  <option value="forestry">林业造林</option>
                  <option value="bluecarbon">蓝碳红树林</option>
                  <option value="soil">土壤有机碳</option>
                </select>
              </div>
              <label style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 13, marginTop: 20 }}>
                <input type="checkbox" checked={f.expect_afforestation} onChange={set("expect_afforestation")} />
                预期造林（查未见造林）
              </label>
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><div><h2>合规溯源（可选）</h2><div className="sub">进报告，项目申报源与工具 S2 分列</div></div></div>
          <div className="panel-pad grid" style={{ gap: 14 }}>
            <div className="field"><label>采用方法学及版本</label><input value={f.methodology} onChange={set("methodology")} placeholder="如 CCER-14-001-V01" /></div>
            <div className="field"><label>计入期</label><input value={f.crediting_period} onChange={set("crediting_period")} placeholder="如 2020–2040" /></div>
            <div className="field"><label>本核算期</label><input value={f.monitoring_period} onChange={set("monitoring_period")} /></div>
            <div className="field"><label>项目申报数据源</label><input value={f.project_data_source} onChange={set("project_data_source")} placeholder="如 地块识别:高分二号" /></div>
            <div className="field"><label>采购/授权凭证号</label><input value={f.authorization_ref} onChange={set("authorization_ref")} placeholder="如 HT-2024-001" /></div>
            <button className="btn btn-primary" onClick={submit} disabled={!file || ev.loading} style={{ justifyContent: "center" }}>
              {ev.loading ? <><span className="spin" /> 真拉影像 + 变化检测…</> : "▶ 上传并核查"}
            </button>
            {!file && <div style={{ fontSize: 12, color: "var(--ink-400)" }}>请先选择边界 GeoJSON 文件。</div>}
            {ev.error && <div style={{ color: "var(--crit)", fontSize: 13 }}>失败：{ev.error}</div>}
          </div>
        </div>
      </div>

      {d?.ok && (
        <>
          <div className="row" style={{ margin: "22px 0 6px", justifyContent: "space-between" }}>
            <div className="page-title" style={{ fontSize: 18 }}>核查结果 · {d.name}</div>
            {d.cache_key && <ReportButton token={d.cache_key} />}
          </div>
          <EvidenceResult d={d} />
        </>
      )}
      {d && !d.ok && <div className="panel empty" style={{ color: "var(--crit)", marginTop: 18 }}>{d.reason}</div>}
    </>
  );
}

// ============ 碳眼引擎（SSE 进度）============
const CE_DATASETS = [{ key: "heilongjiang", label: "合成林业演示区 A" }, { key: "puer", label: "合成林业演示区 B" }];
const CE_DOMAINS = [{ key: "", label: "林业（默认）" }, { key: "soil", label: "土壤有机碳" }, { key: "bluecarbon", label: "蓝碳红树林" }];
export function CarbonEye() {
  const [dataset, setDataset] = useState("heilongjiang");
  const [domain, setDomain] = useState("");
  const [progress, setProgress] = useState<{ step: number; total: number; label: string } | null>(null);
  const [summary, setSummary] = useState<CarbonEyeSummary | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const esRef = useRef<EventSource | null>(null);

  const run = () => {
    setRunning(true); setError(null); setSummary(null); setProgress({ step: 0, total: 8, label: "启动…" });
    esRef.current?.close();
    const es = new EventSource(api.carbonEyeStreamUrl(dataset, domain || undefined));
    esRef.current = es;
    es.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.type === "progress") setProgress({ step: msg.step, total: msg.total, label: msg.label });
      else if (msg.type === "done") { setSummary(msg.summary); setRunning(false); es.close(); }
      else if (msg.type === "error") { setError(msg.message); setRunning(false); es.close(); }
    };
    es.onerror = () => { setError("SSE 连接中断（后端是否在 8000 运行？）"); setRunning(false); es.close(); };
  };
  useEffect(() => () => esRef.current?.close(), []);

  const pct = progress ? Math.round((progress.step / progress.total) * 100) : 0;
  return (
    <>
      <div className="page-head">
        <div className="page-title">碳眼引擎 · 生物量交叉验证</div>
        <div className="page-lede">多源特征融合 → 飞轮训练 → 空间外推 → 存证。生物量为辅助参考，绝对值以地面实测为准。</div>
      </div>
      <div className="panel panel-pad" style={{ marginBottom: 18 }}>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 200 }}>
            <label>数据集</label>
            <select value={dataset} onChange={(e) => setDataset(e.target.value)}>
              {CE_DATASETS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <div className="field" style={{ minWidth: 200 }}>
            <label>碳汇领域</label>
            <select value={domain} onChange={(e) => setDomain(e.target.value)}>
              {CE_DOMAINS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <button className="btn btn-primary" onClick={run} disabled={running}>
            {running ? <><span className="spin" /> 运行中…</> : "▶ 运行碳眼引擎"}
          </button>
        </div>
        {progress && running && (
          <div style={{ marginTop: 16 }}>
            <div className="progress"><div className="progress-bar" style={{ width: `${pct}%` }} /></div>
            <div className="progress-label">{progress.step}/{progress.total} · {progress.label}</div>
          </div>
        )}
        {error && <div style={{ color: "var(--crit)", fontSize: 13, marginTop: 12 }}>失败：{error}</div>}
      </div>

      {summary && (
        <>
          <div className="grid g4" style={{ marginBottom: 18 }}>
            <div className="panel stat-card"><div className="k">样地数</div><div className="v">{summary.plot_count}</div><div className="sub">{summary.eco_region ?? "—"}</div></div>
            <div className="panel stat-card"><div className="k">区内 R²</div><div className="v">{summary.r2 ?? "—"}</div><div className="sub">CV≠绝对/跨区</div></div>
            <div className="panel stat-card"><div className="k">RMSE</div><div className="v">{summary.rmse ?? "—"}</div><div className="sub">{summary.quantity_label ?? "AGB"}</div></div>
            <div className="panel stat-card"><div className="k">飞轮样本池</div><div className="v">{summary.pool_samples ?? "—"}</div><div className="sub">{summary.model_status_label ?? summary.model_status ?? "—"}</div></div>
          </div>
          <div className="grid g2">
            <div className="panel">
              <div className="panel-head"><div><h2>指标</h2><div className="sub">{summary.carbon_model ?? "forestry"} · {summary.quantity_label ?? "生物量"}</div></div></div>
              <div className="tbl-wrap"><table className="tbl"><tbody>
                {summary.metrics.map((m) => (
                  <tr key={m.name}><td style={{ color: "var(--ink-500)" }}>{m.name}</td><td className="tnum" style={{ fontWeight: 700 }}>{m.value}</td></tr>
                ))}
              </tbody></table></div>
            </div>
            <div className="panel">
              <div className="panel-head"><div><h2>方法学 & 留痕说明</h2><div className="sub">{summary.methodology_name ?? "—"} {summary.methodology_code ?? ""}</div></div></div>
              <div className="panel-pad">
                {summary.domain_disclaimer && <div className="disclaimer-bar" style={{ marginBottom: 12 }}>{summary.domain_disclaimer}</div>}
                <ul className="notes-list">{summary.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
              </div>
            </div>
          </div>
        </>
      )}
      {!summary && !running && <div className="panel empty">选择数据集与领域，运行全链路（SSE 实时进度）。</div>}
    </>
  );
}

// ============ 数据源合规校验 ============
const PRESET_SOURCES = ["sentinel-2", "landsat-8", "google_earth", "高德地图", "高分二号", "吉林一号"];
export function ComplianceCheck() {
  const [name, setName] = useState("sentinel-2");
  const [res, setRes] = useState("");
  const q = useAsync<any>();
  const run = () => q.run(() => api.validateSource(name, res ? Number(res) : undefined));
  const v = q.data;
  return (
    <>
      <div className="page-head">
        <div className="page-title">数据源合规校验</div>
        <div className="page-lede">禁用源（百度/高德/谷歌地球）硬阻断 · 亚米级涉密判定 · CGCS2000 坐标系声明</div>
      </div>
      <div className="panel panel-pad" style={{ marginBottom: 18 }}>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 240 }}>
            <label>数据源名称</label>
            <input list="srclist" value={name} onChange={(e) => setName(e.target.value)} />
            <datalist id="srclist">{PRESET_SOURCES.map((s) => <option key={s} value={s} />)}</datalist>
          </div>
          <div className="field" style={{ minWidth: 160 }}>
            <label>分辨率 (m，可选)</label>
            <input value={res} onChange={(e) => setRes(e.target.value)} placeholder="如 0.3 / 10" />
          </div>
          <button className="btn btn-primary" onClick={run} disabled={q.loading}>{q.loading ? "校验中…" : "校验"}</button>
        </div>
        <div className="row" style={{ marginTop: 10, gap: 8 }}>
          {PRESET_SOURCES.map((s) => <button key={s} className="btn btn-outline btn-sm" onClick={() => setName(s)}>{s}</button>)}
        </div>
        {q.error && <div style={{ color: "var(--crit)", fontSize: 13, marginTop: 12 }}>失败：{q.error}</div>}
      </div>
      {v && (
        <div className="panel panel-pad">
          <div className="row" style={{ gap: 10, marginBottom: 16 }}>
            {v.banned || v.verdict?.legal === false
              ? <span className="chip chip-crit">硬阻断 · 禁用源{v.banned_hit ? `（${v.banned_hit}）` : ""}</span>
              : <span className="chip chip-ok">合法源 · 放行</span>}
            {v.verdict?.classified && <span className="chip chip-warn">涉密（优于 0.5m）</span>}
            {(v.verdict?.warnings ?? []).length > 0 && <span className="chip chip-info">{v.verdict.warnings.length} 项提示</span>}
          </div>
          <div className="tbl-wrap"><table className="tbl"><tbody>
            {Object.entries(flatten(v)).map(([k, val]) => (
              <tr key={k}><td style={{ color: "var(--ink-500)", width: 220 }}>{k}</td><td className="mono" style={{ fontSize: 12.5 }}>{String(val)}</td></tr>
            ))}
          </tbody></table></div>
        </div>
      )}
      {!v && <div className="panel empty">输入数据源名称（试试 <b>google_earth</b> 看硬阻断、<b>sentinel-2</b> 看放行）。</div>}
    </>
  );
}
function flatten(o: any, prefix = ""): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, val] of Object.entries(o ?? {})) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (val && typeof val === "object" && !Array.isArray(val)) Object.assign(out, flatten(val, key));
    else out[key] = Array.isArray(val) ? val.join("; ") : val;
  }
  return out;
}

// ============ 存证审计 ============
export function Audit() {
  const q = useAsync<{ events: AuditEvent[] }>();
  useEffect(() => { q.run(() => api.audit(80)); /* eslint-disable-next-line */ }, []);
  const events = q.data?.events ?? [];
  const cols = events.length ? Object.keys(events[0]).slice(0, 6) : [];
  return (
    <>
      <div className="page-head">
        <div className="page-title">区块链存证审计</div>
        <div className="page-lede">操作留痕 · 哈希链 · 影像时间窗 / 模型版本 / 参数 / 样地坐标</div>
      </div>
      <div className="panel">
        <div className="panel-head"><div><h2>审计事件</h2><div className="sub">{events.length} 条（最近）</div></div>
          <button className="btn btn-outline btn-sm" onClick={() => q.run(() => api.audit(80))}>刷新</button></div>
        {q.loading && <div className="empty">加载中…</div>}
        {q.error && <div className="empty" style={{ color: "var(--crit)" }}>加载失败：{q.error}</div>}
        {!q.loading && !q.error && events.length === 0 && <div className="empty">暂无审计事件——先在其他模块跑一次核查。</div>}
        {events.length > 0 && (
          <div className="tbl-wrap"><table className="tbl">
            <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{events.map((ev, i) => (
              <tr key={i}>{cols.map((c) => <td key={c} className="mono" style={{ fontSize: 12 }}>{String((ev as any)[c] ?? "")}</td>)}</tr>
            ))}</tbody>
          </table></div>
        )}
      </div>
      <div style={{ marginTop: 16, fontSize: 12, color: "var(--ink-400)" }}>接口：GET /projects/{DEMO_PID}/audit/events</div>
    </>
  );
}

// ============================================================
// 角色工作台（按「用户」组织，非按「功能」）——技术模块沉到幕后
// ============================================================


// 一眼看风险的彩色状态条（三角色共用）
function RiskBar({ high, total }: { high: number; total: number }) {
  const s = high > 0 ? { e: "🔴", t: "需关注风险", c: "var(--crit)", bg: "var(--crit-bg)" }
    : total > 0 ? { e: "🟡", t: "轻度关注", c: "var(--warn)", bg: "var(--warn-bg)" }
      : { e: "🟢", t: "状态正常", c: "var(--ok)", bg: "var(--ok-bg)" };
  return (
    <div className="risk-bar" style={{ background: s.bg, borderLeft: `4px solid ${s.c}` }}>
      <span style={{ fontSize: 22, lineHeight: 1 }}>{s.e}</span>
      <span style={{ color: s.c, fontWeight: 800, fontSize: 16 }}>{s.t}</span>
      <span style={{ color: "var(--ink-500)", fontSize: 13 }}>
        本期遥感监测 {total} 处变化疑点{high > 0 ? `，其中 ${high} 处高风险需优先现场核实` : "，均为轻度 / 无显著风险"}。结论以现场核查为准。
      </span>
    </div>
  );
}

// ============ 三角色工作台（统一：风险条 + 顶部 PDF + 内联 HTML 报告，报告含全部卫星影像+分析）============
function RoleWorkspace({ view, mode, title, lede, cta, pdfLabel, emptyHint }:
  { view: string; mode: string; title: string; lede: string; cta: string; pdfLabel: string; emptyHint: string }) {
  const preset = RS_DATASETS[0];
  // 客户自定义参数：地理位置 + 碳汇领域 + 基线/监测时间范围
  const [loc, setLoc] = useState(preset.key);
  const [domain, setDomain] = useState(preset.domain);
  const [blStart, setBlStart] = useState(preset.bl[0]);
  const [blEnd, setBlEnd] = useState(preset.bl[1]);
  const [moStart, setMoStart] = useState(preset.mo[0]);
  const [moEnd, setMoEnd] = useState(preset.mo[1]);
  const [reportUrl, setReportUrl] = useState<string | null>(null);
  const [data, setData] = useState<ViewData | null>(null);
  const [loading, setLoading] = useState(false);
  const [dlBusy, setDlBusy] = useState(false);
  const [pdfReady, setPdfReady] = useState(false);   // 后台预渲染是否已就绪
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ step: number; total: number; label: string } | null>(null);
  const reportRef = useRef<HTMLDivElement | null>(null);
  const pdfPromiseRef = useRef<Promise<string> | null>(null);   // 后台预渲染 PDF
  const tokenRef = useRef<string | null>(null);                 // 本次检测的证据 token
  const esRef = useRef<EventSource | null>(null);               // 进度流

  // 报告一生成就自动滚到屏幕上方，不用客户手动滑
  useEffect(() => {
    if (reportUrl) reportRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [reportUrl]);

  // 切换地理位置 → 预填该区域推荐时间窗与领域（客户可再改）
  const pickLoc = (k: string) => {
    const d = RS_DATASETS.find((x) => x.key === k) ?? preset;
    setLoc(k); setDomain(d.domain);
    setBlStart(d.bl[0]); setBlEnd(d.bl[1]); setMoStart(d.mo[0]); setMoEnd(d.mo[1]);
  };

  // 证据就绪（SSE done）→ 用 token 生成报告 + 体检数据 + 后台预渲染 PDF
  const onEvidenceReady = async (ev: RsEvidence) => {
    try {
      if (!ev.ok) throw new Error(ev.reason || "该时间范围内无足够晴空影像，请调整时间窗后重试");
      const tk = ev.cache_key; tokenRef.current = tk;
      const [r, vd] = await Promise.all([
        api.genMultiviewReport({ view, mode, fmt: "html", token: tk }),
        api.multiviewData({ token: tk }),
      ]);
      setReportUrl(api.reportViewUrl(r.filename));
      setData(vd);
      pdfPromiseRef.current = api.genMultiviewReport({ view, mode, fmt: "pdf", token: tk })
        .then((p) => { setPdfReady(true); return p.filename; });
      pdfPromiseRef.current.catch(() => { pdfPromiseRef.current = null; });
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setLoading(false); setProgress(null); }
  };

  // 按客户所选位置+时间范围+领域跑变化检测——SSE 实时进度（首次自定义窗 ~1-2 分钟）
  const run = () => {
    setLoading(true); setError(null); setReportUrl(null); setData(null);
    pdfPromiseRef.current = null; setPdfReady(false); tokenRef.current = null; setProgress(null);
    esRef.current?.close();
    const es = new EventSource(api.rsRunStreamUrl({ dataset: loc, baselineStart: blStart,
      baselineEnd: blEnd, monitoringStart: moStart, monitoringEnd: moEnd, domain }));
    esRef.current = es;
    es.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.type === "progress") setProgress({ step: msg.step, total: msg.total, label: msg.label });
      else if (msg.type === "done") { es.close(); onEvidenceReady(msg.payload as RsEvidence); }
      else if (msg.type === "error") { es.close(); setError(msg.message); setLoading(false); setProgress(null); }
    };
    es.onerror = () => { es.close(); setError("连接中断，请重试"); setLoading(false); setProgress(null); };
  };
  useEffect(() => () => esRef.current?.close(), []);   // 卸载时断流
  const downloadPdf = async () => {
    setDlBusy(true); setError(null);
    try {
      const tk = tokenRef.current;
      const filename = await (pdfPromiseRef.current ?? (tk
        ? api.genMultiviewReport({ view, mode, fmt: "pdf", token: tk }).then((p) => p.filename)
        : Promise.reject(new Error("请先生成报告"))));
      await api.downloadReport(filename);   // blob 下载，避开弹窗拦截
    } catch (e) {
      pdfPromiseRef.current = null; setPdfReady(false);
      setError(e instanceof Error ? e.message : String(e));
    } finally { setDlBusy(false); }
  };
  const high = data ? data.anomalies.filter((a) => a.risk === "高").length : 0;
  const total = data ? data.anomalies.length : 0;

  return (
    <>
      <div className="page-head">
        <div className="page-title">{title}</div>
        <div className="page-lede">{lede}</div>
      </div>
      <div className="panel panel-pad" style={{ marginBottom: 18 }}>
        <div className="row" style={{ flexWrap: "wrap", gap: 16, alignItems: "flex-end" }}>
          <div className="field" style={{ minWidth: 210 }}>
            <label>地理位置</label>
            <select value={loc} onChange={(e) => pickLoc(e.target.value)}>
              {RS_DATASETS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <div className="field" style={{ minWidth: 150 }}>
            <label>碳汇领域</label>
            <select value={domain} onChange={(e) => setDomain(e.target.value)}>
              {RS_DOMAINS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label>基线时间范围</label>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <input type="date" value={blStart} onChange={(e) => setBlStart(e.target.value)} />
              <span>~</span>
              <input type="date" value={blEnd} onChange={(e) => setBlEnd(e.target.value)} />
            </div>
          </div>
          <div className="field">
            <label>监测时间范围</label>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <input type="date" value={moStart} onChange={(e) => setMoStart(e.target.value)} />
              <span>~</span>
              <input type="date" value={moEnd} onChange={(e) => setMoEnd(e.target.value)} />
            </div>
          </div>
          <button className="btn btn-primary" onClick={run} disabled={loading}>
            {loading ? <><span className="spin" /> 分析中…</> : cta}
          </button>
        </div>
        <div className="sub" style={{ marginTop: 10, fontSize: 12 }}>
          选择你的区域与时间范围后生成报告。要用<strong>自己项目的边界文件</strong>？请 <a href="/site/#contact">申请正式账号</a> 上传（演示账号仅支持预置区域）。
        </div>
      </div>
      {error && <div className="panel empty" style={{ color: "var(--crit)" }}>失败：{error}</div>}
      {loading && (
        <div className="panel panel-pad">
          <div className="sub" style={{ marginBottom: 10 }}>
            {progress ? `${progress.label}（${progress.step}/${progress.total}）` : "正在准备…"}
            <span style={{ color: "var(--ink-400)", marginLeft: 8 }}>首次自选时间窗需真拉两期卫星影像，约 1–2 分钟；缓存后秒回。</span>
          </div>
          <div className="run-progress">
            <div className="run-progress-bar"
              style={{ width: `${progress ? Math.round((progress.step / Math.max(1, progress.total)) * 100) : 6}%` }} />
          </div>
        </div>
      )}
      {(data || reportUrl) && (
        <div ref={reportRef} style={{ scrollMarginTop: 72 }}>
          {data && <RiskBar high={high} total={total} />}
          {reportUrl && (
            <>
              <div className="panel panel-pad" style={{ marginTop: 14, marginBottom: 18, display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
                <div className="sub">本期遥感核查报告（下方内联预览，含卫星影像 + 分析）· 结论以现场核查为准</div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  {!dlBusy && (
                    <span className="sub" style={{ fontSize: 12, color: pdfReady ? "var(--ok, #16794a)" : "var(--muted)" }}>
                      {pdfReady ? "✓ PDF 已就绪" : "PDF 后台生成中…"}
                    </span>
                  )}
                  <button className="btn btn-primary" onClick={downloadPdf} disabled={dlBusy}>
                    {dlBusy ? <><span className="spin" /> 生成 PDF…</>
                      : pdfReady ? `${pdfLabel} ↓（秒下）` : `${pdfLabel} ↓`}
                  </button>
                </div>
              </div>
              <div className="panel" style={{ overflow: "hidden" }}>
                <iframe src={reportUrl} title="本期遥感核查报告" style={{ width: "100%", height: "84vh", border: "none", display: "block" }} />
              </div>
            </>
          )}
        </div>
      )}
      {!reportUrl && !loading && <div className="panel empty">{emptyHint}</div>}
    </>
  );
}

export function OwnerWorkspace() {
  return <RoleWorkspace view="owner" mode="filing"
    title="我的项目 · 遥感监测" lede="点一下看本期报告（含卫星影像），需要就下载 PDF 给管理层看。"
    cta="▶ 查看本期状态" pdfLabel="下载摘要报告 PDF"
    emptyHint="选择你的项目，点「查看本期状态」——系统自动拉取最新卫星影像并生成本期报告。" />;
}

export function DevWorkspace() {
  return <RoleWorkspace view="dev" mode="filing"
    title="项目体检 · 提交前预审" lede="跑一遍看项目能不能过审、还差什么材料，出一份可提交给 DOE 的备案申报版报告（含卫星影像 + 合规结论）。"
    cta="▶ 开始项目体检" pdfLabel="下载可提交报告 PDF"
    emptyHint="选择项目，点「开始项目体检」——自动跑变化检测 + 合规校验，生成可提交的备案申报版报告。" />;
}

export function DoeWorkspace() {
  return <RoleWorkspace view="doe" mode="doe_full"
    title="证据工作台 · DOE 核查" lede="汇集变化检测 / 边界面积 / 数据源合规 / 方法学逐条证据，生成 DOE 证据包（含全部卫星影像 + 分析）。"
    cta="▶ 汇集核查证据" pdfLabel="下载 DOE 证据包 PDF"
    emptyHint="选择核查项目，点「汇集核查证据」——真拉两期 Sentinel-2 影像做变化检测，生成 DOE 证据包。" />;
}
