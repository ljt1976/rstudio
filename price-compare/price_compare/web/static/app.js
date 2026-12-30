/* ============================================================
 * PriceRadar 演示网页前端逻辑（原生 JS，无任何外部依赖）
 * 职责：调用后端 API（后端以子进程现场运行 CLI）→ 渲染 KPI、
 *       推荐卡片、内联 SVG 图表、对比表格与横向对比弹窗。
 * ============================================================ */
"use strict";

/* ---------------- 工具函数 ---------------- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function fmtPrice(v) { return "¥" + Number(v || 0).toFixed(2); }
function fmtSales(n) {
  n = Number(n || 0);
  if (n >= 10000) return (n / 10000).toFixed(1) + "万+";
  return n + "+";
}
function niceMax(v) {
  if (v <= 0) return 10;
  const pow = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / pow;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * pow;
}
function svgEl(tag, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}
function badgeClass(text) {
  if (text.includes("最低")) return "mb-cheapest";
  if (text.includes("性价比")) return "mb-value";
  if (text.includes("销量") || text.includes("爆款")) return "mb-sales";
  if (text.includes("口碑") || text.includes("评分")) return "mb-rating";
  return "mb-platform";
}

const PLATFORM_COLORS = { jd: "#e1251b", taobao: "#ff6a00", pdd: "#d63384" };
const LINE_PALETTE = ["#2f6bff", "#e1251b", "#12a150", "#f5a623", "#d63384", "#0ea5e9", "#7c3aed"];

/* ---------------- 全局状态 ---------------- */
const state = {
  data: null,
  selected: new Set(),     // 加入横向对比的 platform_product_id（最多 3）
  hiddenLines: new Set(),  // 被图例隐藏的趋势线 id
  loadingTimer: null,
};

/* ============================================================
 * 初始化 & 数据加载
 * ============================================================ */
document.addEventListener("DOMContentLoaded", () => {
  bindStaticEvents();
  if (window.__INITIAL_DATA__) {
    document.body.classList.add("standalone");
    renderAll(window.__INITIAL_DATA__);
  } else {
    loadExample();
  }
});

function bindStaticEvents() {
  $("#searchBtn").addEventListener("click", runSearch);
  $("#keywordInput").addEventListener("keydown", (e) => { if (e.key === "Enter") runSearch(); });
  $("#toggleRawBtn").addEventListener("click", () => {
    const wrap = $("#rawTableWrap");
    wrap.classList.toggle("hidden");
    $("#toggleRawBtn").textContent = wrap.classList.contains("hidden") ? "展开原始数据表 ▾" : "收起原始数据表 ▴";
  });
  $("#copyCmdBtn").addEventListener("click", copyCommand);
  $("#tableFilter").addEventListener("input", (e) => renderProductTableBody(e.target.value.trim().toLowerCase()));
  $("#openCompareBtn").addEventListener("click", openCompareModal);
  $("#clearCompareBtn").addEventListener("click", () => { state.selected.clear(); refreshCompareUI(); });
  $("#closeCompareBtn").addEventListener("click", closeCompareModal);
  $("#compareModal").addEventListener("click", (e) => { if (e.target.id === "compareModal") closeCompareModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeCompareModal(); });
}

async function loadExample() {
  setLoading(true, "正在运行内置示例脚本…");
  try {
    const resp = await fetch("/api/example");
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "示例加载失败");
    renderAll(data);
  } catch (err) {
    showError("初始化示例加载失败", err.message);
  } finally {
    setLoading(false);
  }
}

async function runSearch() {
  const keyword = $("#keywordInput").value.trim();
  if (!keyword) { showError("请输入关键词", "关键词不能为空"); return; }
  const platforms = $$("#platformChecks input:checked").map((i) => i.value);
  if (platforms.length === 0) { showError("请至少选择一个电商平台", ""); return; }
  const limit = $("#limitSelect").value;
  const mode = $("#modeSelect").value;

  clearError();
  setLoading(true);
  const qs = new URLSearchParams({ keyword, platforms: platforms.join(","), limit, mode });
  try {
    const resp = await fetch("/api/search?" + qs.toString());
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.error || "采集失败");
    state.selected.clear();
    state.hiddenLines.clear();
    renderAll(data);
  } catch (err) {
    showError("采集脚本执行失败", err.message + (mode === "live" ? "\n\n提示：在线模式受平台登录墙/风控限制，可切换回「离线模拟」体验完整流程。" : ""));
  } finally {
    setLoading(false);
  }
}

function copyCommand() {
  const text = $("#commandText").textContent;
  if (!text) return;
  navigator.clipboard?.writeText(text).then(
    () => { const btn = $("#copyCmdBtn"); const old = btn.textContent; btn.textContent = "已复制 ✓"; setTimeout(() => (btn.textContent = old), 1400); },
    () => {}
  );
}

/* ---------------- 加载动效 ---------------- */
function setLoading(on, hint) {
  const box = $("#loadingBox");
  const btn = $("#searchBtn");
  const steps = $$(".step");
  if (on) {
    box.classList.remove("hidden");
    btn.disabled = true;
    $(".btn-label", btn).textContent = "采集分析中…";
    $(".btn-spinner", btn).classList.remove("hidden");
    steps.forEach((s) => s.classList.remove("active", "done"));
    if (hint) { /* 保留默认步骤动画 */ }
    let i = 0;
    steps[0].classList.add("active");
    state.loadingTimer = setInterval(() => {
      steps[i].classList.remove("active");
      steps[i].classList.add("done");
      i = (i + 1) % steps.length;
      steps[i].classList.add("active");
      if (i === 0) { // 循环时重置
        steps.forEach((s) => s.classList.remove("done"));
        steps[0].classList.add("active");
      }
    }, 650);
  } else {
    box.classList.add("hidden");
    btn.disabled = false;
    $(".btn-label", btn).textContent = "开始采集对比";
    $(".btn-spinner", btn).classList.add("hidden");
    if (state.loadingTimer) clearInterval(state.loadingTimer);
    steps.forEach((s) => { s.classList.remove("active"); s.classList.add("done"); });
  }
}

function showError(title, detail) {
  const box = $("#errorBox");
  box.classList.remove("hidden");
  box.innerHTML = `<div class="err-title">⚠️ ${esc(title)}</div>${detail ? `<pre>${esc(detail)}</pre>` : ""}`;
  box.scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function clearError() { const box = $("#errorBox"); box.classList.add("hidden"); box.innerHTML = ""; }

/* ============================================================
 * 总渲染
 * ============================================================ */
function renderAll(data) {
  state.data = data;
  $("#resultArea").classList.remove("hidden");

  $("#commandText").textContent = data.command || "";
  const modePill = $("#dataModePill");
  if (data.data_mode === "live") {
    modePill.textContent = "数据源：在线实时抓取（best-effort）";
    modePill.style.background = "rgba(225,37,27,.35)";
  } else {
    modePill.textContent = "数据源：确定性模拟（结果可复现）";
  }

  renderRawCard(data);
  renderKpis(data);
  renderRecCards(data);
  renderCleanStrip(data);
  renderBarChart(data.platform_summary || []);
  renderLineChart(data.products || []);
  renderScatter(data.products || []);
  renderProductTable();
  refreshCompareUI();

  if ((data.errors || []).length) {
    const msg = data.errors.map((e) => `· ${e.platform_name}：${e.error}`).join("\n");
    showError("部分平台在线采集失败（已使用其余平台结果）", msg);
  }
}

/* ---------------- 原始数据示例表 ---------------- */
function renderRawCard(data) {
  const raws = data.raw_products || [];
  $("#rawTitle").textContent = `📦 原始采集数据示例：${data.query.keyword}（未清洗，共 ${raws.length} 条）`;
  $("#rawSub").textContent =
    "以下为采集脚本输出的原始记录，包含营销标题、重复商品 ID、近似重复铺货等脏数据；展开可查看每条记录在清洗管道中的判定。";
  const droppedTitles = new Set((data.clean_report?.dropped_details || []).map((d) => d.title));

  $("#rawTableBody").innerHTML = raws.map((p) => {
    const dropped = droppedTitles.has(p.title);
    return `<tr>
      <td><span class="plat-tag" style="background:${PLATFORM_COLORS[p.platform] || "#64748b"}">${esc(p.platform_name)}</span></td>
      <td style="max-width:340px">${esc(p.title)}</td>
      <td class="num" style="color:var(--red);font-weight:700">${fmtPrice(p.price)}</td>
      <td class="num" style="color:var(--ink-3)">${p.original_price ? fmtPrice(p.original_price) : "—"}</td>
      <td class="num">${esc(p.sales_text || fmtSales(p.sales))}</td>
      <td style="max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.shop_name || "—")}</td>
      <td class="num">${p.shop_rating ? "★ " + Number(p.shop_rating).toFixed(2) : "—"}</td>
      <td><a class="row-link" href="${esc(p.url)}" target="_blank" rel="noopener">打开 ↗</a></td>
      <td>${dropped ? '<span class="remove-flag">✗ 清洗剔除</span>' : '<span class="keep-flag">✓ 保留</span>'}</td>
    </tr>`;
  }).join("");
}

/* ---------------- KPI ---------------- */
function renderKpis(data) {
  const ps = data.products || [];
  if (!ps.length) { $("#kpiRow").innerHTML = ""; return; }
  const cheapest = ps[0];
  const avg = ps.reduce((s, p) => s + p.price, 0) / ps.length;
  const bestValue = ps.reduce((a, b) => ((a.value_score || 0) >= (b.value_score || 0) ? a : b));
  const rawCount = data.clean_report?.raw_count ?? ps.length;

  $("#kpiRow").innerHTML = `
    <div class="kpi-card k-green">
      <div class="kpi-label">有效对比商品（原始 ${rawCount} 条）</div>
      <div class="kpi-value">${ps.length}<span class="unit">件</span></div>
      <div class="kpi-foot">已完成清洗去重并按价格升序</div>
    </div>
    <div class="kpi-card k-red">
      <div class="kpi-label">全网最低价</div>
      <div class="kpi-value">${fmtPrice(cheapest.price)}</div>
      <div class="kpi-foot">${esc(cheapest.platform_name)} · ${esc(cheapest.title)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">市场平均价</div>
      <div class="kpi-value">${fmtPrice(avg)}</div>
      <div class="kpi-foot">样本覆盖 ${data.platform_summary?.length || 0} 个主流平台</div>
    </div>
    <div class="kpi-card k-gold">
      <div class="kpi-label">最高性价比评分</div>
      <div class="kpi-value">${Number(bestValue.value_score || 0).toFixed(1)}<span class="unit">/100</span></div>
      <div class="kpi-foot">${esc(bestValue.platform_name)} · ${esc(bestValue.title)}</div>
    </div>`;
}

/* ---------------- 推荐卡片 ---------------- */
function renderRecCards(data) {
  const ps = data.products || [];
  const byId = Object.fromEntries(ps.map((p) => [p.platform_product_id, p]));
  const rec = data.recommendations || {};
  const cards = [
    { key: "cheapest", cls: "r-cheapest", badge: "🏷 全网最低价", id: rec.cheapest },
    { key: "best_value", cls: "r-value", badge: "⭐ 性价比之选", id: rec.best_value },
    { key: "best_sales", cls: "r-sales", badge: "🔥 销量爆款", id: rec.best_sales },
    { key: "best_rated", cls: "r-rating", badge: "💎 口碑之选", id: rec.best_rated },
  ];
  $("#recRow").innerHTML = cards.map((c) => {
    const p = byId[c.id];
    if (!p) return "";
    return `<div class="rec-card ${c.cls}">
      <span class="rec-badge">${c.badge}</span>
      <div class="rec-title">${esc(p.title)}</div>
      <div class="rec-meta">
        <span class="rec-price">${fmtPrice(p.price)}</span>
        <span class="rec-score">性价比 ${Number(p.value_score || 0).toFixed(1)} 分</span>
      </div>
      <div class="rec-platform"><span class="plat-dot" style="width:9px;height:9px;border-radius:50%;display:inline-block;background:${PLATFORM_COLORS[p.platform]}"></span>${esc(p.platform_name)} · ★ ${p.shop_rating ? Number(p.shop_rating).toFixed(2) : "—"} · ${esc(p.sales_text || fmtSales(p.sales))}</div>
      <a class="rec-link" href="${esc(p.url)}" target="_blank" rel="noopener">前往平台查看 / 购买 →</a>
    </div>`;
  }).join("");
}

/* ---------------- 清洗报告条 ---------------- */
function renderCleanStrip(data) {
  const r = data.clean_report || {};
  $("#cleanStrip").innerHTML = `
    <span class="cs-title">🧹 数据清洗管道</span>
    <span class="cs-stat">原始采集 <b>${r.raw_count ?? 0}</b> 条</span>
    <span class="cs-arrow">→</span>
    <span class="cs-stat">精确去重 <b>${r.removed_exact_dup ?? 0}</b> 条</span>
    <span class="cs-stat">近似重复去除 <b>${r.removed_near_dup ?? 0}</b> 条</span>
    <span class="cs-stat">非法剔除 <b>${r.dropped_invalid ?? 0}</b> 条</span>
    <span class="cs-arrow">→</span>
    <span class="cs-pill">✓ 最终有效 ${r.clean_count ?? 0} 条，已按价格从低到高排序</span>`;
}

/* ============================================================
 * 图表 1：平台价格对比柱状图（纯 SVG 字符串）
 * ============================================================ */
function renderBarChart(summary) {
  const host = $("#barChart");
  if (!summary.length) { host.innerHTML = "<p class='chart-note'>暂无数据</p>"; return; }
  const W = 720, H = 300, ML = 54, MR = 16, MT = 26, MB = 52;
  const pw = W - ML - MR, ph = H - MT - MB;
  const maxV = niceMax(Math.max(...summary.map((s) => s.avg_price)) * 1.12);
  const y = (v) => MT + ph - (v / maxV) * ph;
  const ticks = 4;

  let grid = "";
  for (let i = 0; i <= ticks; i++) {
    const v = (maxV / ticks) * i;
    const yy = y(v);
    grid += `<line x1="${ML}" y1="${yy}" x2="${W - MR}" y2="${yy}" stroke="#edf0f7" stroke-width="1"/>
             <text x="${ML - 8}" y="${yy + 4}" text-anchor="end" font-size="11" fill="#8a94a6">${Math.round(v)}</text>`;
  }

  const groupW = pw / summary.length;
  const barW = Math.min(26, groupW / 3.4);
  let bars = "";
  summary.forEach((s, i) => {
    const cx = ML + groupW * i + groupW / 2;
    const x1 = cx - barW - 3, x2 = cx + 3;
    const yMin = y(s.min_price), yAvg = y(s.avg_price);
    bars += `
      <rect x="${x1}" y="${yMin}" width="${barW}" height="${MT + ph - yMin}" rx="5" fill="${s.color}" opacity="0.45">
        <title>${esc(s.platform_name)} 最低价 ${fmtPrice(s.min_price)}</title>
      </rect>
      <rect x="${x2}" y="${yAvg}" width="${barW}" height="${MT + ph - yAvg}" rx="5" fill="${s.color}">
        <title>${esc(s.platform_name)} 平均价 ${fmtPrice(s.avg_price)}（${s.count} 件，均分 ${s.avg_rating ?? "—"}）</title>
      </rect>
      <text x="${x1 + barW / 2}" y="${yMin - 5}" text-anchor="middle" font-size="10.5" font-weight="700" fill="${s.color}">${Math.round(s.min_price)}</text>
      <text x="${x2 + barW / 2}" y="${yAvg - 5}" text-anchor="middle" font-size="10.5" font-weight="700" fill="${s.color}">${Math.round(s.avg_price)}</text>
      <text x="${cx}" y="${MT + ph + 20}" text-anchor="middle" font-size="12.5" font-weight="700" fill="#1c2433">${esc(s.platform_name)}</text>
      <text x="${cx}" y="${MT + ph + 37}" text-anchor="middle" font-size="10.5" fill="#8a94a6">${s.count} 件样本 · ★${s.avg_rating ?? "—"}</text>`;
  });

  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="平台价格对比柱状图">
    ${grid}${bars}
    <rect x="${ML}" y="6" width="10" height="10" rx="2" fill="#9aa7c7" opacity="0.45"/><text x="${ML + 15}" y="15" font-size="11" fill="#556070">最低价</text>
    <rect x="${ML + 70}" y="6" width="10" height="10" rx="2" fill="#5b6b94"/><text x="${ML + 85}" y="15" font-size="11" fill="#556070">平均价</text>
    <line x1="${ML}" y1="${MT + ph}" x2="${W - MR}" y2="${MT + ph}" stroke="#d7deee"/>
  </svg>`;
}

/* ============================================================
 * 图表 2：30 天价格趋势（多折线 + 可点击图例）
 * ============================================================ */
function pickTrendProducts(products) {
  const chosen = [];
  const seen = new Set();
  const add = (p) => {
    if (p && !seen.has(p.platform_product_id) && chosen.length < 6) {
      seen.add(p.platform_product_id);
      chosen.push(p);
    }
  };
  const rec = state.data?.recommendations || {};
  const byId = Object.fromEntries(products.map((p) => [p.platform_product_id, p]));
  add(byId[rec.cheapest]);
  add(byId[rec.best_value]);
  add(byId[rec.best_sales]);
  // 各平台最低价
  const platformCheapest = {};
  for (const p of products) (platformCheapest[p.platform] ||= []).push(p);
  Object.values(platformCheapest).forEach((list) => add(list[0]));
  for (const p of products) add(p);
  return chosen.slice(0, 6);
}

function renderLineChart(products) {
  const legend = $("#lineLegend");
  const host = $("#lineChart");
  const chosen = pickTrendProducts(products);
  if (!chosen.length) { legend.innerHTML = ""; host.innerHTML = "<p class='chart-note'>暂无趋势数据</p>"; return; }

  legend.innerHTML = chosen.map((p, i) => {
    const off = state.hiddenLines.has(p.platform_product_id);
    const short = p.title.length > 22 ? p.title.slice(0, 22) + "…" : p.title;
    return `<span class="legend-item ${off ? "off" : ""}" data-pid="${esc(p.platform_product_id)}">
      <span class="legend-chip" style="background:${LINE_PALETTE[i % LINE_PALETTE.length]}"></span>
      ${esc(p.platform_name)} · ${esc(short)} · ${fmtPrice(p.price)}
    </span>`;
  }).join("");
  $$(".legend-item", legend).forEach((item) => {
    item.addEventListener("click", () => {
      const pid = item.dataset.pid;
      state.hiddenLines.has(pid) ? state.hiddenLines.delete(pid) : state.hiddenLines.add(pid);
      renderLineChart(products);
    });
  });

  const visible = chosen.filter((p) => !state.hiddenLines.has(p.platform_product_id));
  if (!visible.length) { host.innerHTML = "<p class='chart-note'>所有趋势线均已隐藏，点击上方图例恢复。</p>"; return; }

  const W = 1120, H = 360, ML = 58, MR = 20, MT = 18, MB = 44;
  const pw = W - ML - MR, ph = H - MT - MB;
  const allPrices = visible.flatMap((p) => (p.price_trend || []).map((q) => q.price));
  const minV = Math.min(...allPrices), maxV = Math.max(...allPrices);
  const pad = (maxV - minV) * 0.12 || maxV * 0.05 || 10;
  const lo = Math.max(0, minV - pad), hi = maxV + pad;
  const n = visible[0].price_trend.length;
  const x = (i) => ML + (n <= 1 ? 0 : (i / (n - 1)) * pw);
  const y = (v) => MT + ph - ((v - lo) / (hi - lo)) * ph;
  const ticks = 5;

  let grid = "";
  for (let i = 0; i <= ticks; i++) {
    const v = lo + ((hi - lo) / ticks) * i;
    const yy = y(v);
    grid += `<line x1="${ML}" y1="${yy}" x2="${W - MR}" y2="${yy}" stroke="#edf0f7"/>
             <text x="${ML - 8}" y="${yy + 4}" text-anchor="end" font-size="11" fill="#8a94a6">¥${v.toFixed(0)}</text>`;
  }
  // x 轴日期刻度（每 5 天）
  let xlabels = "";
  const dates = visible[0].price_trend.map((q) => q.date);
  for (let i = 0; i < n; i += 5) {
    const d = dates[i].slice(5).replace("-", "/");
    xlabels += `<text x="${x(i)}" y="${MT + ph + 22}" text-anchor="middle" font-size="11" fill="#8a94a6">${d}</text>`;
  }
  xlabels += `<text x="${x(n - 1)}" y="${MT + ph + 22}" text-anchor="middle" font-size="11" fill="#8a94a6">${dates[n - 1].slice(5).replace("-", "/")}</text>`;

  let lines = "";
  visible.forEach((p, idx) => {
    const color = LINE_PALETTE[chosen.indexOf(p) % LINE_PALETTE.length];
    const pts = p.price_trend.map((q, i) => `${x(i).toFixed(1)},${y(q.price).toFixed(1)}`);
    const d = "M" + pts.join(" L");
    const last = p.price_trend[n - 1];
    lines += `<path d="${d}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;
    p.price_trend.forEach((q, i) => {
      if (i === n - 1 || i % 5 === 0) {
        lines += `<circle cx="${x(i)}" cy="${y(q.price)}" r="3" fill="#fff" stroke="${color}" stroke-width="2">
          <title>${esc(p.title)}（${q.date}）\n价格：${fmtPrice(q.price)}</title></circle>`;
      }
    });
    lines += `<circle cx="${x(n - 1)}" cy="${y(last.price)}" r="4.5" fill="${color}">
      <title>${esc(p.title)} 当前价 ${fmtPrice(last.price)}</title></circle>`;
  });

  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="近30天价格趋势折线图">
    ${grid}
    <line x1="${ML}" y1="${MT + ph}" x2="${W - MR}" y2="${MT + ph}" stroke="#d7deee"/>
    ${xlabels}${lines}
  </svg>`;
}

/* ============================================================
 * 图表 3：价格-评分-销量 气泡图
 * ============================================================ */
function renderScatter(products) {
  const host = $("#scatterChart");
  if (!products.length) { host.innerHTML = "<p class='chart-note'>暂无数据</p>"; return; }
  const W = 1120, H = 340, ML = 58, MR = 24, MT = 20, MB = 48;
  const pw = W - ML - MR, ph = H - MT - MB;

  const prices = products.map((p) => p.price);
  const ratings = products.map((p) => p.shop_rating || 4.6);
  const minP = Math.min(...prices), maxP = Math.max(...prices);
  const xLo = minP * 0.92, xHi = maxP * 1.05;
  const yLo = Math.floor((Math.min(...ratings) - 0.08) * 20) / 20;
  const yHi = 5.0;
  const maxSales = Math.max(...products.map((p) => p.sales), 1);

  const x = (v) => ML + ((v - xLo) / (xHi - xLo)) * pw;
  const y = (v) => MT + ph - ((v - yLo) / (yHi - yLo)) * ph;
  const r = (s) => 5 + Math.sqrt(s / maxSales) * 17;

  let grid = "";
  for (let i = 0; i <= 5; i++) {
    const v = xLo + ((xHi - xLo) / 5) * i;
    grid += `<line x1="${x(v)}" y1="${MT}" x2="${x(v)}" y2="${MT + ph}" stroke="#f2f4fa"/>
             <text x="${x(v)}" y="${MT + ph + 20}" text-anchor="middle" font-size="11" fill="#8a94a6">¥${v.toFixed(0)}</text>`;
  }
  for (let i = 0; i <= 4; i++) {
    const v = yLo + ((yHi - yLo) / 4) * i;
    grid += `<line x1="${ML}" y1="${y(v)}" x2="${W - MR}" y2="${y(v)}" stroke="#edf0f7"/>
             <text x="${ML - 8}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#8a94a6">${v.toFixed(2)}</text>`;
  }

  let bubbles = products.map((p) => {
    const color = PLATFORM_COLORS[p.platform] || "#64748b";
    const rr = r(p.sales);
    return `<circle cx="${x(p.price)}" cy="${y(p.shop_rating || 4.6)}" r="${rr}"
      fill="${color}" fill-opacity="0.42" stroke="${color}" stroke-width="1.6">
      <title>${esc(p.title)}
平台：${esc(p.platform_name)}
价格：${fmtPrice(p.price)}
评分：${p.shop_rating ? p.shop_rating.toFixed(2) : "—"}
销量：${esc(p.sales_text || fmtSales(p.sales))}
性价比：${Number(p.value_score || 0).toFixed(1)} 分</title></circle>`;
  }).join("");

  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="价格评分散点气泡图">
    ${grid}
    <line x1="${ML}" y1="${MT + ph}" x2="${W - MR}" y2="${MT + ph}" stroke="#d7deee"/>
    <line x1="${ML}" y1="${MT}" x2="${ML}" y2="${MT + ph}" stroke="#d7deee"/>
    <text x="${ML + pw / 2}" y="${H - 6}" text-anchor="middle" font-size="11.5" fill="#556070">商品价格（元，越靠左价格越低）</text>
    <text x="16" y="${MT + ph / 2}" text-anchor="middle" font-size="11.5" fill="#556070" transform="rotate(-90 16 ${MT + ph / 2})">店铺评分</text>
    ${bubbles}
  </svg>`;
}

/* ============================================================
 * 商品对比表
 * ============================================================ */
function renderProductTable() {
  renderProductTableBody($("#tableFilter").value.trim().toLowerCase());
}

function renderProductTableBody(filter = "") {
  const products = state.data?.products || [];
  const rows = products.filter((p) => {
    if (!filter) return true;
    return (p.title + " " + (p.shop_name || "") + " " + p.platform_name).toLowerCase().includes(filter);
  });

  $("#productTableBody").innerHTML = rows.map((p) => {
    const checked = state.selected.has(p.platform_product_id) ? "checked" : "";
    const selectedCls = state.selected.has(p.platform_product_id) ? "row-selected" : "";
    const badges = (p.badges || []).map((b) => `<span class="mini-badge ${badgeClass(b)}">${esc(b)}</span>`).join("");
    const discount = p.original_price ? Math.round((p.price / p.original_price) * 100) / 10 : null;
    const trendMin = p.price_trend?.length ? Math.min(...p.price_trend.map((q) => q.price)) : p.price;
    const score = Number(p.value_score || 0);
    return `<tr class="${selectedCls}" data-pid="${esc(p.platform_product_id)}">
      <td class="col-check"><input type="checkbox" class="compare-check" data-pid="${esc(p.platform_product_id)}" ${checked} title="加入横向对比（最多3件）"/></td>
      <td><span class="plat-tag" style="background:${PLATFORM_COLORS[p.platform] || "#64748b"}">${esc(p.platform_name)}</span></td>
      <td>
        <div class="prod-title"><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.title)}</a></div>
        <div class="badge-list">${badges}</div>
      </td>
      <td class="num"><span class="price-now">${fmtPrice(p.price)}</span>${p.original_price ? `<span class="price-origin">${fmtPrice(p.original_price)}</span>` : ""}</td>
      <td class="num">${discount ? `<span class="discount-tag">${discount.toFixed(1)}折</span>` : "—"}</td>
      <td class="num sales-cell">${esc(p.sales_text || fmtSales(p.sales))}</td>
      <td class="shop-cell" title="${esc(p.shop_name || "")}">${esc(p.shop_name || "—")}</td>
      <td class="num">${p.shop_rating ? `<span class="rating-star">★</span> ${Number(p.shop_rating).toFixed(2)}` : "—"}</td>
      <td class="num score-cell">
        <span class="score-num">${score.toFixed(1)}</span>
        <div class="score-bar"><i style="width:${Math.min(100, score)}%"></i></div>
      </td>
      <td class="num" style="color:var(--ink-2)">${fmtPrice(trendMin)}</td>
      <td><a class="row-link" href="${esc(p.url)}" target="_blank" rel="noopener">购买 ↗</a></td>
    </tr>`;
  }).join("") || `<tr><td colspan="11" style="text-align:center;padding:30px;color:var(--ink-3)">没有匹配「${esc(filter)}」的商品</td></tr>`;

  $$(".compare-check", $("#productTableBody")).forEach((cb) => {
    cb.addEventListener("change", () => toggleSelect(cb.dataset.pid, cb.checked));
  });
}

function toggleSelect(pid, checked) {
  if (checked) {
    if (state.selected.size >= 3) {
      alert("横向对比最多选择 3 件商品");
      renderProductTable();
      return;
    }
    state.selected.add(pid);
  } else {
    state.selected.delete(pid);
  }
  renderProductTable();
  refreshCompareUI();
}

/* ---------------- 对比悬浮栏 ---------------- */
function refreshCompareUI() {
  const tray = $("#compareTray");
  const products = state.data?.products || [];
  const byId = Object.fromEntries(products.map((p) => [p.platform_product_id, p]));
  const ids = Array.from(state.selected);
  if (!ids.length) { tray.classList.add("hidden"); return; }
  tray.classList.remove("hidden");
  $("#trayItems").innerHTML = ids.map((id) => {
    const p = byId[id];
    if (!p) return "";
    return `<span class="tray-chip">
      <span class="plat-dot" style="width:9px;height:9px;border-radius:50%;background:${PLATFORM_COLORS[p.platform]}"></span>
      <span class="t-title">${esc(p.title)}</span>
      <button data-remove="${esc(id)}" title="移除">✕</button>
    </span>`;
  }).join("") + `<span class="tray-empty">${ids.length}/3</span>`;
  $$("[data-remove]", $("#trayItems")).forEach((b) =>
    b.addEventListener("click", () => { state.selected.delete(b.dataset.remove); renderProductTable(); refreshCompareUI(); }));
}

/* ---------------- 横向对比弹窗 ---------------- */
function sparklineSvg(prices) {
  const W = 150, H = 44, pad = 4;
  const lo = Math.min(...prices), hi = Math.max(...prices);
  const span = hi - lo || 1;
  const pts = prices.map((v, i) => {
    const x = pad + (i / (prices.length - 1)) * (W - pad * 2);
    const y = pad + (1 - (v - lo) / span) * (H - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const color = "#2f6bff";
  return `<svg viewBox="0 0 ${W} ${H}"><polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round"/>
    <circle cx="${pts[pts.length - 1].split(",")[0]}" cy="${pts[pts.length - 1].split(",")[1]}" r="2.6" fill="${color}"/></svg>`;
}

function openCompareModal() {
  const products = state.data?.products || [];
  const selected = products.filter((p) => state.selected.has(p.platform_product_id));
  if (selected.length < 2) { alert("请至少勾选 2 件商品进行横向对比（最多 3 件）"); return; }

  // 计算每行最优值（用于标记 ★）
  const winner = {
    price: Math.min(...selected.map((p) => p.price)),
    rating: Math.max(...selected.map((p) => p.shop_rating || 0)),
    sales: Math.max(...selected.map((p) => p.sales)),
    score: Math.max(...selected.map((p) => p.value_score || 0)),
    trendMin: Math.min(...selected.map((p) => Math.min(...(p.price_trend || [{ price: p.price }]).map((q) => q.price)))),
  };
  const star = (cond) => cond ? ' <span class="winner-dot" title="该项最优">★</span>' : "";

  const head = `<tr><th>对比维度</th>${selected.map((p) => `
    <th>
      <span class="plat-tag" style="background:${PLATFORM_COLORS[p.platform]};margin-bottom:8px">${esc(p.platform_name)}</span>
      <div class="cg-prod-title">${esc(p.title)}</div>
    </th>`).join("")}</tr>`;

  const row = (label, cells) => `<tr><td>${label}</td>${cells}</tr>`;
  const bodyRows = [
    row("当前价格", selected.map((p) =>
      `<td><span class="cg-price">${fmtPrice(p.price)}</span>${star(p.price === winner.price)}</td>`).join("")),
    row("原价 / 折扣", selected.map((p) =>
      `<td>${p.original_price ? `${fmtPrice(p.original_price)}<br/><span class="discount-tag">${(p.price / p.original_price * 10).toFixed(1)} 折</span>` : "—"}</td>`).join("")),
    row("月销量", selected.map((p) =>
      `<td>${esc(p.sales_text || fmtSales(p.sales))}${star(p.sales === winner.sales)}</td>`).join("")),
    row("店铺", selected.map((p) => `<td>${esc(p.shop_name || "—")}</td>`).join("")),
    row("店铺评分", selected.map((p) =>
      `<td>${p.shop_rating ? `★ ${Number(p.shop_rating).toFixed(2)}` : "—"}${star((p.shop_rating || 0) === winner.rating && p.shop_rating)}</td>`).join("")),
    row("性价比评分", selected.map((p) =>
      `<td><b>${Number(p.value_score || 0).toFixed(1)}</b> / 100${star((p.value_score || 0) === winner.score)}</td>`).join("")),
    row("近30天最低价", selected.map((p) => {
      const mn = Math.min(...(p.price_trend || [{ price: p.price }]).map((q) => q.price));
      return `<td>${fmtPrice(mn)}${star(mn === winner.trendMin)}</td>`;
    }).join("")),
    row("30天价格走势", selected.map((p) =>
      `<td class="spark-cell">${sparklineSvg((p.price_trend || []).map((q) => q.price))}</td>`).join("")),
    row("推荐标注", selected.map((p) =>
      `<td><div class="badge-list">${(p.badges || []).map((b) => `<span class="mini-badge ${badgeClass(b)}">${esc(b)}</span>`).join("") || "—"}</div></td>`).join("")),
    row("商品链接", selected.map((p) =>
      `<td><a class="cg-link" href="${esc(p.url)}" target="_blank" rel="noopener">前往 ${esc(p.platform_name)} 购买 ↗</a></td>`).join("")),
  ].join("");

  $("#compareModalBody").innerHTML = `<table class="compare-grid"><thead>${head}</thead><tbody>${bodyRows}</tbody></table>`;
  $("#compareModal").classList.remove("hidden");
}

function closeCompareModal() { $("#compareModal").classList.add("hidden"); }
