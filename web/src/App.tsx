import { useState } from "react";
import "./App.css";
import shotRoles from "./assets/shot-roles.png";
import {
  site, stats, painPoints, chain, modules, honesty,
  compliance, security, serviceModels,
  audiences, proof, contact, faqs, knowledge,
} from "./data";

// 官网与后端同源部署（/site/ + 同源 API）；本地 vite dev 才指向 8000。
const API_BASE = import.meta.env.DEV ? "http://127.0.0.1:8000" : "";

function Nav() {
  return (
    <nav className="nav">
      <div className="container nav-inner">
        <a className="nav-logo" href="#top">
          <span className="leaf">🌲</span>
          {site.brandFull}
        </a>
        <div className="nav-links">
          <a href="#audiences">解决方案</a>
          <a href="#modules">产品模块</a>
          <a href="#proof">合成演示</a>
          <a href="#honesty">精度诚实</a>
          <a href="#service">服务与报价</a>
          <a href="#contact">参与开源</a>
        </div>
        <div className="nav-cta">
          <a className="btn btn-outline" href="/app/">登录工作台</a>
        </div>
      </div>
    </nav>
  );
}

function Hero() {
  return (
    <header className="hero" id="top">
      <div className="container hero-grid">
        <div>
          <span className="hero-eyebrow">🛰 CCER · DOE 第三方遥感验证</span>
          <h1>
            {site.heroTitle1}<br />
            <span className="accent">{site.heroTitle2}</span>
          </h1>
          <p className="hero-sub">{site.heroSub}</p>
          <p className="lede">{site.heroLede}</p>
          <div className="hero-actions">
            <a className="btn btn-primary" href="#contact">参与开源协作 →</a>
            <a className="btn btn-ghost" href="/app/" target="_blank" rel="noreferrer">进入演示工作台</a>
          </div>
          <p className="hero-disclaimer">{site.disclaimer}</p>
        </div>
        <aside className="hero-panel">
          <h4>三级验证链</h4>
          <div className="chain-mini">
            {chain.map((c) => (
              <div className="chain-mini-item" key={c.level}>
                <span className="chain-mini-dot" style={{ background: c.color }} />
                <div>
                  <strong>{c.name}</strong>
                  <span>{c.tag} · {c.subject}</span>
                </div>
              </div>
            ))}
          </div>
        </aside>
      </div>
    </header>
  );
}

function StatsBand() {
  return (
    <div className="stats-band">
      <div className="container stats-row">
        {stats.map((s) => (
          <div className="stat" key={s.label}>
            <div className="num">{s.value}</div>
            <div className="lab">{s.label}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Audiences() {
  return (
    <section id="audiences" className="aud-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">按角色进入</span>
          <h2 className="section-title">你是哪一类用户？</h2>
          <p className="section-lede">
            同一套遥感证据，三类客户关心的不一样——选择你的身份，直达最相关的能力与价值。
          </p>
        </div>
        <div className="grid grid-3">
          {audiences.map((a) => (
            <a className="card aud-card" href={a.href} key={a.key}>
              <div className="aud-icon">{a.icon}</div>
              <h3>{a.who}</h3>
              <p>{a.value}</p>
              <span className="aud-cta">{a.cta}</span>
            </a>
          ))}
        </div>
      </div>
    </section>
  );
}

function PainPoints() {
  return (
    <section id="pain">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">行业痛点</span>
          <h2 className="section-title">DOE 面临的四大核心痛点</h2>
          <p className="section-lede">
            本开源实现聚焦可复现的变化证据、数据溯源和人工复核衔接，不提供未经验证的市场规模或提效承诺。
          </p>
        </div>
        <div className="grid grid-4">
          {painPoints.map((p) => (
            <div className="card pain-card" key={p.title}>
              <h3>{p.title}</h3>
              <p className="detail">{p.detail}</p>
              <p className="cons">{p.consequence}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Chain() {
  return (
    <section id="chain">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">核心方案</span>
          <h2 className="section-title">三级验证链</h2>
          <p className="section-lede">
            法定优先、独立验证、效率赋能——地面实测锚定法定基准，机载雷达传递单木级精度，
            卫星遥感实现大范围动态监测。三级数据在报告中分层呈现，DOE 可自主选择引用层级。
          </p>
        </div>
        <div className="chain-wrap">
          {chain.map((c) => (
            <div className="card chain-card" key={c.level}>
              <div className="lvl" style={{ color: c.color }}>{c.level}</div>
              <h3>{c.name}</h3>
              <span className="tag">{c.tag}</span>
              <div className="basis">方法学依据：{c.basis}</div>
              <ul>
                {c.role.map((r) => <li key={r}>{r}</li>)}
              </ul>
              <div className="subject">实施主体：<b>{c.subject}</b></div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Modules() {
  return (
    <section id="modules" className="modules-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">产品模块</span>
          <h2 className="section-title">三大产品模块</h2>
          <p className="section-lede">
            边界卫士、碳眼引擎、报告工厂——每个模块都直接对应「核心交付物 + 量化收益」，技术细节可展开查看。
          </p>
        </div>
        <div className="grid grid-3">
          {modules.map((m) => (
            <div className="card mod-card" key={m.key}>
              <div className="mod-head">
                <div>
                  <h3>{m.name}</h3>
                  <div className="en">{m.en}</div>
                </div>
                <span className={`badge badge-${m.statusKind}`}>{m.status}</span>
              </div>
              <div className="role">{m.role}</div>
              <div className="mod-block-label">📦 核心交付物</div>
              <ul className="feat">{m.deliver.map((d) => <li key={d}>{d}</li>)}</ul>
              <div className="mod-gain">📊 {m.gain}</div>
              <div className="mod-block-label">DOE 价值</div>
              <ul className="val">{m.value.map((v) => <li key={v}>{v}</li>)}</ul>
              <details className="mod-tech">
                <summary>技术详情</summary>
                <ul className="feat">{m.features.map((f) => <li key={f}>{f}</li>)}</ul>
                <div className="mod-methodology">方法学对应：{m.methodology}</div>
              </details>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Screens() {
  const shots = [
    { img: shotRoles, cap: "多角色工作台", sub: "业主 / 开发公司 / DOE 三种演示视角" },
    { cap: "合成证据报告", sub: "演示风险灯、报告预览与导出结构", mock: "SYNTHETIC REPORT\n2 个高风险演示疑点" },
    { cap: "合成变化证据", sub: "演示边界、变化疑点与复核清单", mock: "DEMO MAP\n非真实卫星影像" },
  ];
  return (
    <section id="screens" className="screens-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">公开演示</span>
          <h2 className="section-title">工作台界面与合成数据示意</h2>
          <p className="section-lede">页面仅展示产品结构；项目、影像与指标均为合成演示。</p>
        </div>
        <div className="grid grid-3 screens-grid">
          {shots.map((s) => (
            <figure className="shot-card" key={s.cap}>
              <div className="shot-frame">
                {s.img
                  ? <img src={s.img} alt={s.cap} />
                  : <div style={{ whiteSpace: "pre-line", textAlign: "center", color: "#c5ed91", fontWeight: 700, letterSpacing: ".08em" }}>{s.mock}</div>}
              </div>
              <figcaption><strong>{s.cap}</strong><span>{s.sub}</span></figcaption>
            </figure>
          ))}
        </div>
        <div style={{ textAlign: "center", marginTop: 30 }}>
          <div className="screens-hint">本地配置账号后可体验完整流程 · 默认不内置公开账号</div>
          <a className="btn btn-primary" href="/app/" target="_blank" rel="noreferrer">进入演示工作台 →</a>
        </div>
      </div>
    </section>
  );
}

function Proof() {
  return (
    <section id="proof" className="proof-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">合成演示</span>
          <h2 className="section-title">可复现的页面与数据流程</h2>
          <p className="section-lede">以下数字、项目和结果均为合成演示，用于说明交付结构，不代表真实客户或生产效果。</p>
        </div>
        <div className="proof-stats">
          {proof.stats.map((s) => (
            <div className="proof-stat" key={s.label}>
              <div className="num">{s.value}</div>
              <div className="lab">{s.label}</div>
            </div>
          ))}
        </div>
        <div className="grid grid-2 proof-cases">
          {proof.cases.map((c) => (
            <div className="card case-card" key={c.region}>
              <div className="case-head">
                <h3>{c.region}</h3>
                <span className="case-area">{c.area}</span>
              </div>
              <div className="case-scope">数据：{c.client}　·　演示内容：{c.scope}</div>
              <p className="case-result">{c.result}</p>
            </div>
          ))}
        </div>
        <div className="proof-foot">
          <div className="card proof-team">
            <div className="mod-block-label">关于我们</div>
            <p>{proof.team}</p>
            <div className="quals">
              {proof.quals.map((q) => <span className="qual-chip" key={q}>{q}</span>)}
            </div>
          </div>
          <div className="card proof-partners">
            <div className="mod-block-label">遥感数据源与云平台</div>
            <div className="partner-wall">
              {proof.partners.map((p) => <span className="partner-logo" key={p}>{p}</span>)}
            </div>
            <div className="partner-note">均为平台真实在用的公开遥感数据源与云平台（开放授权，非商业合作背书）。</div>
          </div>
        </div>
      </div>
    </section>
  );
}

function Honesty() {
  return (
    <section id="honesty" className="honesty-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">诚实第一</span>
          <h2 className="section-title">{honesty.title}</h2>
          <p className="section-lede">{honesty.lede}</p>
        </div>
        <div className="honesty-grid">
          {honesty.points.map((pt) => (
            <div className="honesty-item" key={pt.h}>
              <h4>{pt.h}</h4>
              <p>{pt.p}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Compliance() {
  return (
    <section id="compliance">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">方法学合规</span>
          <h2 className="section-title">条款级合规映射</h2>
          <p className="section-lede">
            对标《温室气体自愿减排项目方法学 造林碳汇（CCER-14-001-V01）》——覆盖适用条件、碳层、
            额外性、减排量、抽样与监测全流程，每一条对应平台动作与证据留存；法定认定项诚实标注、不越位代认定。
          </p>
        </div>
        <div className="table-wrap">
          <table className="compliance">
            <thead>
              <tr>
                <th>方法学条款</th>
                <th>方法学要求</th>
                <th>ForestCarbon.AI 动作</th>
                <th>类型</th>
              </tr>
            </thead>
            <tbody>
              {compliance.map((c) => (
                <tr key={c.clause}>
                  <td>{c.clause}</td>
                  <td>{c.req}</td>
                  <td>{c.action}</td>
                  <td>
                    <span className={`clause-kind kind-${c.kind}`}>
                      {c.kind === "legal" ? "法定认定项" : "工具辅助"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="compliance-note">
          「工具辅助」= 平台可产出遥感证据支撑该条；「法定认定项」= 权属 / 湿地 / 额外性等须由具资质机构线下认定，
          工具不代替、不越位，只提供可留痕的辅助线索。
        </p>
      </div>
    </section>
  );
}

function Security() {
  return (
    <section id="security" className="security-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">数据安全</span>
          <h2 className="section-title">区块链存证 · 全链可溯源</h2>
          <p className="section-lede">
            每期项目监测数据自动上链存证，DOE 扫描报告二维码即可查看完整数据溯源链。
          </p>
        </div>
        <div className="sec-cols">
          <div className="card">
            <div className="mod-block-label">上链存证内容</div>
            <ul className="sec-list">
              {security.chain.map((s) => <li key={s}>{s}</li>)}
            </ul>
          </div>
          <div className="card">
            <div className="mod-block-label">存证技术</div>
            <div className="sec-kv">
              {security.tech.map((t) => (
                <div className="sec-kv-row" key={t.k}>
                  <span className="k">{t.k}</span>
                  <span className="v">{t.v}</span>
                </div>
              ))}
            </div>
            <div className="mod-block-label" style={{ marginTop: 20 }}>数据安全</div>
            <ul className="sec-list">
              {security.data.map((d) => <li key={d}>{d}</li>)}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}

function Service() {
  return (
    <section id="service">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">部署与服务</span>
          <h2 className="section-title">三种服务模式</h2>
          <p className="section-lede">
            从单次项目验证到年度监测订阅，再到头部机构联合研发——按项目面积 / 监测频次灵活计价，按需选择合作方式。
          </p>
        </div>
        <div className="svc-grid">
          {serviceModels.map((s) => (
            <div className={`card svc-card${s.featured ? " featured" : ""}`} key={s.name}>
              <h3>{s.name}</h3>
              <div className="scene">适用：{s.scene}</div>
              <div className="deliver">交付：{s.deliver}</div>
              <div className="cycle">周期：{s.cycle}</div>
              <div className="price">{s.price}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function Knowledge() {
  return (
    <section id="knowledge" className="kb-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">行业知识库</span>
          <h2 className="section-title">碳汇核查干货</h2>
          <p className="section-lede">CCER 造林碳汇核查要点、DOE 高频驳回点、遥感能力边界——持续更新的专业内容。</p>
        </div>
        <div className="grid grid-2 kb-grid">
          {knowledge.map((k) => (
            <details className="kb-card" key={k.title}>
              <summary>
                <span className="kb-tag">{k.tag}</span>
                <strong>{k.title}</strong>
                <span className="kb-summary">{k.summary}</span>
              </summary>
              <ul>{k.points.map((p) => <li key={p}>{p}</li>)}</ul>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

function Faq() {
  return (
    <section id="faq" className="faq-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">常见问题</span>
          <h2 className="section-title">你可能关心的</h2>
          <p className="section-lede">合规边界、数据安全、交付周期、方法学覆盖——先把高频疑问讲清楚。</p>
        </div>
        <div className="faq-list">
          {faqs.map((f) => (
            <details className="faq-item" key={f.q}>
              <summary>{f.q}</summary>
              <p>{f.a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

function Contact() {
  const [org, setOrg] = useState("");
  const [person, setPerson] = useState("");
  const [proj, setProj] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "done" | "error">("idle");
  const mailto =
    `mailto:${contact.email}?subject=` +
    encodeURIComponent("预约演示 / 免费核查额度申请") +
    "&body=" +
    encodeURIComponent(`单位名称：${org}\n联系人与联系方式：${person}\n项目所在区域 / 面积：${proj}\n\n（请描述您的需求）`);

  const submit = async () => {
    if (!org.trim() || !person.trim()) { setStatus("error"); return; }
    setStatus("sending");
    try {
      const r = await fetch(`${API_BASE}/leads`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ org, contact: person, project: proj, source: "website" }),
      });
      if (!r.ok) throw new Error(String(r.status));
      setStatus("done");
    } catch { setStatus("error"); }
  };

  return (
    <section id="contact" className="contact-section">
      <div className="container">
        <div className="section-head">
          <span className="eyebrow">开源协作</span>
          <h2 className="section-title">复现演示 · 提交改进</h2>
          <p className="section-lede">
            公开版不接收真实项目数据。请先用仓库内合成数据复现，再通过 GitHub Issues 提交问题或建议。
          </p>
        </div>
        <div className="contact-grid">
          <div className="card contact-form">
            {status === "done" ? (
              <div className="contact-done">
                <div className="done-check">✓</div>
                <h3>已收到，感谢！</h3>
                <p>演示请求已提交到本地后端。公开仓库建议通过 GitHub Issues 继续讨论。</p>
              </div>
            ) : (
              <>
                <label>单位名称 *
                  <input value={org} onChange={(e) => setOrg(e.target.value)} placeholder="如：XX 审定核查机构 / XX 碳资产公司" />
                </label>
                <label>联系人与联系方式 *
                  <input value={person} onChange={(e) => setPerson(e.target.value)} placeholder="姓名 + 电话 / 微信 / 邮箱" />
                </label>
                <label>项目所在区域 / 面积
                  <input value={proj} onChange={(e) => setProj(e.target.value)} placeholder="如：黑龙江 · 约 5000 公顷" />
                </label>
                <button className="btn btn-primary contact-submit" onClick={submit} disabled={status === "sending"}>
                  {status === "sending" ? "提交中…" : "提交并预约演示 →"}
                </button>
                {status === "error" && (
                  <div className="contact-err">
                    提交失败：请确认本地演示后端已启动；公开问题请改用 GitHub Issues。
                    {contact.email && <> 也可 <a href={mailto}>邮件联系</a>。</>}
                  </div>
                )}
                <div className="contact-hint">请勿在演示表单或公开 Issue 中提交真实项目边界、样地坐标或密钥。</div>
              </>
            )}
          </div>
          <div className="card contact-info">
            <div className="mod-block-label">公开协作渠道</div>
            {contact.email && (
              <div className="ci-row"><span className="k">邮箱</span><a href={`mailto:${contact.email}`}>{contact.email}</a></div>
            )}
            {contact.phone && <div className="ci-row"><span className="k">电话</span><a href={`tel:${contact.phone}`}>{contact.phone}</a></div>}
            <div className="ci-row"><span className="k">地址</span><span>{contact.address}</span></div>
            <div className="contact-hint">请在 GitHub 仓库中使用 Issues / Discussions。</div>
          </div>
        </div>
      </div>
    </section>
  );
}

function FloatingCta() {
  return (
    <div className="floating-cta">
      <div className="container fcta-inner">
        <span className="fcta-text">用合成数据复现遥感辅助核查流程</span>
        <div className="fcta-actions">
          <a className="btn btn-primary" href="#contact">参与开源</a>
          <a className="btn btn-outline" href="#service">查看部署方式</a>
          <a className="btn btn-ghost" href="/app/">进入工作台</a>
        </div>
      </div>
    </div>
  );
}

function Footer() {
  return (
    <footer className="footer">
      <div className="container">
        <div className="footer-grid">
          <div>
            <div className="nav-logo" style={{ color: "#eafff2", marginBottom: 14 }}>
              <span className="leaf">🌲</span> {site.brandFull}
            </div>
            <p style={{ maxWidth: 320, lineHeight: 1.6 }}>{site.tagline}</p>
          </div>
          <div>
            <h5>产品</h5>
            <ul>
              <li><a href="#chain">三级验证链</a></li>
              <li><a href="#modules">边界卫士 / 碳眼引擎 / 报告工厂</a></li>
              <li><a href="#compliance">方法学合规</a></li>
              <li><a href="/app/">核查工作台</a></li>
            </ul>
          </div>
          <div>
            <h5>联系</h5>
            <ul>
              {contact.email && <li><a href={`mailto:${contact.email}`}>{contact.email}</a></li>}
              <li>{contact.phone}</li>
              <li>技术依据：CCER-14-001-V01</li>
              <li>对齐：CEC《CCER 审定/核查实施细则》</li>
            </ul>
          </div>
        </div>
        <div className="footer-bottom">
          <strong>{site.disclaimer}</strong>
          <br />
          © 2026 {contact.company}（{site.brandFull}）. 本站内容基于生态环境部《温室气体自愿减排项目方法学 造林碳汇（CCER-14-001-V01）》公开文本编制，具体技术实现以方法学最新版本及生态环境部官方解释为准。
          <div className="footer-beian">
            <a href="https://beian.miit.gov.cn/" target="_blank" rel="noreferrer noopener">京ICP备2026043818号</a>
            <span>·</span>
            <span>{contact.company}</span>
            <span>·</span>
            <span>{contact.address}</span>
            {contact.email && (
              <>
                <span>·</span>
                <span>联系邮箱 {contact.email}</span>
              </>
            )}
          </div>
        </div>
      </div>
    </footer>
  );
}

export default function App() {
  return (
    <>
      <Nav />
      <Hero />
      <StatsBand />
      <Audiences />
      <PainPoints />
      <Chain />
      <Modules />
      <Screens />
      <Honesty />
      <Proof />
      <Compliance />
      <Security />
      <Service />
      <Knowledge />
      <Faq />
      <Contact />
      <Footer />
      <FloatingCta />
    </>
  );
}
