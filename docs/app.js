(() => {
  const data = window.FORESTCARBON_DEMO;
  const kpis = document.querySelector("#kpis");
  data.kpis.forEach((item) => {
    const node = document.createElement("div");
    node.className = "kpi";
    node.innerHTML = `<b>${item.value}</b><small>${item.label}</small>`;
    kpis.appendChild(node);
  });
  const tbody = document.querySelector("#anomalies");
  data.anomalies.forEach((item) => {
    const riskClass = item.risk === "高" ? "high" : item.risk === "中" ? "medium" : "low";
    const row = document.createElement("tr");
    row.innerHTML = `<td>${item.id}</td><td>${item.type}</td><td><span class="risk risk-${riskClass}">${item.risk}</span></td><td>${item.delta}</td><td>${item.action}</td>`;
    tbody.appendChild(row);
  });
  const sources = document.querySelector("#sources");
  data.sources.forEach(([name, role, license]) => {
    const node = document.createElement("div");
    node.innerHTML = `<b>${name}</b><span>${role}</span><small>${license}</small>`;
    sources.appendChild(node);
  });
})();
