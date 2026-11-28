import { useEffect, useState } from "react";
import { api, clearToken, getToken, type AuthUser } from "./api";
import { OwnerWorkspace, DevWorkspace, DoeWorkspace } from "./pages";

type Role = "owner" | "dev" | "doe";

const ROLES: { key: Role; icon: string; title: string; who: string; desc: string; accent: string }[] = [
  { key: "owner", icon: "🌲", title: "项目业主", who: "我有一个碳汇项目", desc: "看我的林子有没有风险，一键下载给管理层看的摘要。", accent: "#8b5a2b" },
  { key: "dev", icon: "🏢", title: "碳资产开发公司", who: "我帮客户开发 / 申报项目", desc: "提交前给项目做体检：能不能过审、还差什么材料，出可提交报告。", accent: "#2d6a4f" },
  { key: "doe", icon: "🛡", title: "DOE 审查机构", who: "我做审定 / 核查", desc: "汇集变化检测 / 边界 / 合规 / 方法学全量证据，生成 DOE 证据包。", accent: "#1a3a5c" },
];
const ROLE_MAP = Object.fromEntries(ROLES.map((r) => [r.key, r])) as Record<Role, typeof ROLES[number]>;

function Login({ onLogin }: { onLogin: (u: AuthUser) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    setBusy(true); setErr(null);
    try {
      const res = await api.login(username.trim(), password);
      onLogin(res.user);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <div className="login-wrap">
      <div className="login-card">
        <h1><span className="leaf">🌲</span> 中星安云 · ForestCarbon.AI</h1>
        <p className="sub">碳汇项目遥感核查工作台 · 登录</p>
        <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <div className="field">
            <label>用户名</label>
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
          </div>
          <div className="field">
            <label>口令</label>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </div>
          {err && <div style={{ color: "var(--crit)", fontSize: 13, marginBottom: 12 }}>{err}</div>}
          <button className="btn btn-primary" type="submit" disabled={busy}
            style={{ width: "100%", justifyContent: "center", marginTop: 4 }}>
            {busy ? <><span className="spin" /> 登录中…</> : "登录"}
          </button>
        </form>
        <div className="login-note">
          公开版不内置可用于互联网部署的默认凭证。<br />
          请按 README 在本地创建演示用户，登录后再选择工作台。
        </div>
        <div className="login-links">
          <a href="/site/#contact">申请正式账号</a>
          <span className="sep">·</span>
          <a href="/site/">返回官网首页</a>
        </div>
        <div className="login-contact">开源问题与建议：GitHub Issues / Discussions</div>
      </div>
    </div>
  );
}

function RoleLanding({ onPick }: { onPick: (r: Role) => void }) {
  return (
    <div className="role-landing">
      <div className="role-landing-head">
        <div style={{ fontSize: 20, fontWeight: 800, marginBottom: 8, color: "var(--forest-700)" }}><span className="leaf">🌲</span> 中星安云 · ForestCarbon.AI</div>
        <h1>你是谁？</h1>
        <p>选择你的身份，进入为你定制的工作台——只看你关心的，一键拿到你要的报告。</p>
      </div>
      <div className="role-cards">
        {ROLES.map((r) => (
          <button key={r.key} className="role-card" style={{ borderTopColor: r.accent }} onClick={() => onPick(r.key)}>
            <div className="role-ico" style={{ color: r.accent }}>{r.icon}</div>
            <div className="role-title">{r.title}</div>
            <div className="role-who">「{r.who}」</div>
            <div className="role-desc">{r.desc}</div>
            <div className="role-cta" style={{ color: r.accent }}>进入工作台 →</div>
          </button>
        ))}
      </div>
      <div className="role-foot">辅助验证工具 · 不替代法定现场核查与地面实测 · 对齐 CCER-14-001-V01 / CEC 审查细则</div>
    </div>
  );
}

export default function App() {
  const [session, setSession] = useState<AuthUser | null>(null);
  const [booting, setBooting] = useState(true);
  const [role, setRole] = useState<Role | null>(() => (localStorage.getItem("fc-role") as Role | null) ?? null);

  useEffect(() => {
    if (!getToken()) { setBooting(false); return; }
    api.me()
      .then((r) => { if (!r.user.anonymous) setSession(r.user); else clearToken(); })
      .catch(() => clearToken())
      .finally(() => setBooting(false));
  }, []);

  const pickRole = (r: Role) => { setRole(r); localStorage.setItem("fc-role", r); };
  const logout = () => { clearToken(); setSession(null); setRole(null); localStorage.removeItem("fc-role"); };

  useEffect(() => {
    const onExpired = () => { setSession(null); };
    window.addEventListener("fc-auth-expired", onExpired);
    return () => window.removeEventListener("fc-auth-expired", onExpired);
  }, []);

  if (booting) return <div className="login-wrap"><div className="spin" style={{ width: 28, height: 28 }} /></div>;
  if (!session) return <Login onLogin={setSession} />;
  if (!role) return <RoleLanding onPick={pickRole} />;

  const meta = ROLE_MAP[role];
  const initials = (session.name || session.sub).slice(0, 2);

  return (
    <div className="app app-role">
      <div className="main">
        <header className="topbar">
          <div className="crumb">
            <span className="role-badge" style={{ background: meta.accent }}>{meta.icon} {meta.title}</span>
          </div>
          <div className="topbar-right">
            <span className="chip chip-ok">遥感影像源 · 在线</span>
            <div className="role-switch">
              {ROLES.map((r) => (
                <button key={r.key} className={`role-pill${r.key === role ? " active" : ""}`}
                  style={r.key === role ? { background: r.accent, borderColor: r.accent, color: "#fff" } : undefined}
                  onClick={() => pickRole(r.key)}>{r.icon} {r.title}</button>
              ))}
            </div>
            <div className="user-badge">
              <div className="avatar">{initials}</div>
              <div>
                <div style={{ fontWeight: 700 }}>{session.name || session.sub}</div>
                <div style={{ fontSize: 11.5, color: "var(--ink-400)" }}>{session.tenant_id}</div>
              </div>
            </div>
            <button className="btn btn-outline btn-sm" onClick={logout}>退出</button>
          </div>
        </header>

        <main className="content">
          {role === "owner" && <OwnerWorkspace />}
          {role === "dev" && <DevWorkspace />}
          {role === "doe" && <DoeWorkspace />}
        </main>
      </div>
    </div>
  );
}
