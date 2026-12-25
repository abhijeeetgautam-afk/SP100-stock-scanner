"use strict";

const RATINGS = ["Undervalued", "Fairly valued", "Overvalued", "Not rated"];
const state = { stocks: [], rating: "", sort: "ticker", ascending: true };
const $ = (selector) => document.querySelector(selector);

const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const missing = (value) => value === null || value === undefined;
const number = (value, digits = 1) => (missing(value) ? "–" : value.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits }));
const money = (value) => (missing(value) ? "–" : "$" + number(value, 2));
const percent = (value) => (missing(value) ? "–" : number(value * 100) + "%");
const signed = (value) => (missing(value) ? "–" : (value > 0 ? "+" : "") + percent(value));

function compact(value) {
  if (missing(value)) return "–";
  const sign = value < 0 ? "-" : "";
  const size = Math.abs(value);
  for (const [limit, suffix] of [[1e12, "T"], [1e9, "B"], [1e6, "M"]]) {
    if (size >= limit) return `${sign}$${number(size / limit)}${suffix}`;
  }
  return `${sign}$${number(size, 0)}`;
}

const badge = (rating) => `<span class="badge ${rating.split(" ")[0].toLowerCase()}">${escapeHtml(rating)}</span>`;
const sortValue = (stock, key) => (key === "pe" ? stock.metrics.pe : stock[key]);

function visibleStocks() {
  const query = $("#search").value.trim().toLowerCase();
  const sector = $("#sector").value;
  const confidence = $("#confidence").value;
  return state.stocks
    .filter((s) =>
      (!state.rating || s.rating === state.rating) &&
      (!sector || s.sector === sector) &&
      (!confidence || s.confidence === confidence) &&
      (!query || s.ticker.toLowerCase().includes(query) || s.name.toLowerCase().includes(query)))
    .sort((a, b) => {
      const x = sortValue(a, state.sort);
      const y = sortValue(b, state.sort);
      // Missing values stay at the bottom in both directions.
      if (missing(x) || missing(y)) return missing(x) - missing(y);
      const order = typeof x === "string" ? x.localeCompare(y) : x - y;
      return state.ascending ? order : -order;
    });
}

function renderTable() {
  const rows = visibleStocks();
  $("#count").textContent = `${rows.length} of ${state.stocks.length} stocks`;
  $("#stocks tbody").innerHTML = rows.map((s) => `
    <tr data-ticker="${escapeHtml(s.ticker)}" tabindex="0">
      <td><strong>${escapeHtml(s.ticker)}</strong></td>
      <td>${escapeHtml(s.name)}</td>
      <td>${badge(s.rating)}</td>
      <td>${escapeHtml(s.confidence)}</td>
      <td class="num">${money(s.price)}</td>
      <td class="num">${money(s.fair_value)}</td>
      <td class="num">${signed(s.gap)}</td>
      <td class="num">${number(s.metrics.pe)}</td>
      <td class="num">${compact(s.market_cap)}</td>
    </tr>`).join("");
  for (const th of document.querySelectorAll("#stocks th")) {
    th.setAttribute("aria-sort", th.dataset.key !== state.sort ? "none" : state.ascending ? "ascending" : "descending");
  }
}

function renderSummary() {
  $("#summary").innerHTML = RATINGS
    .map((rating) => [rating, state.stocks.filter((s) => s.rating === rating).length])
    .filter(([rating, total]) => total || rating !== "Not rated")
    .map(([rating, total]) => `
      <button type="button" data-rating="${rating}" aria-pressed="${state.rating === rating}">
        <span class="total">${total}</span>${badge(rating)}
      </button>`).join("");
}

function priceChart(prices) {
  if (prices.length < 2) return "";
  const values = prices.map((p) => p[1]);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const points = values
    .map((v, i) => `${((i / (values.length - 1)) * 600).toFixed(1)},${(150 - ((v - low) / (high - low || 1)) * 140).toFixed(1)}`)
    .join(" ");
  return `<figure>
    <svg viewBox="0 0 600 160" role="img" aria-label="Monthly share price"><polyline points="${points}"/></svg>
    <figcaption class="muted">Monthly price ${escapeHtml(prices[0][0])} to ${escapeHtml(prices.at(-1)[0])}. Range ${money(low)} – ${money(high)}</figcaption>
  </figure>`;
}

function table(headers, rows) {
  return `<div class="table-wrap"><table>
    <thead><tr>${headers.map((h, i) => `<th class="${i ? "num" : ""}">${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c, i) => `<td class="${i ? "num" : ""}">${c}</td>`).join("")}</tr>`).join("")}</tbody>
  </table></div>`;
}

function notesSection(notes) {
  if (!notes) return "";
  return `<h3>Notes from the 10-K filed ${escapeHtml(notes.filed)}</h3>
    ${notes.outdated ? '<p class="warning">A newer 10-K has been filed since these notes were written.</p>' : ""}
    <p><strong>Business.</strong> ${escapeHtml(notes.business)}</p>
    <p><strong>Financials.</strong> ${escapeHtml(notes.financials)}</p>
    <p><strong>Key risks</strong></p>
    <ul>${notes.risks.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
    <p><strong>Analyst view.</strong> ${escapeHtml(notes.view)}</p>
    <p class="muted">AI-written summary as of the filing date; check the filing before relying on it.</p>`;
}

function renderDetail(s) {
  const m = s.metrics;
  const metrics = [
    ["P/E", number(m.pe)], ["Price / free cash flow", number(m.pfcf)], ["EV / EBITDA", number(m.ev_ebitda)],
    ["Price / book", number(m.pb)], ["Price / sales", number(m.ps)], ["Revenue (12 months)", compact(m.revenue)],
    ["Net income (12 months)", compact(m.net_income)], ["Free cash flow", compact(m.free_cash_flow)],
    ["Operating margin", percent(m.operating_margin)], ["Net margin", percent(m.net_margin)],
    ["Return on equity", percent(m.return_on_equity)], ["Revenue growth (3-year, yearly)", percent(m.revenue_growth_3y)],
    ["Debt / equity", number(m.debt_to_equity, 2)], ["Dividend yield", percent(m.dividend_yield)], ["Beta", number(m.beta, 2)],
  ];
  const assumptions = Object.entries(s.assumptions ?? {})
    .map(([key, value]) => `${key.replaceAll("_", " ")}: ${key === "starting_cash_flow" ? compact(value) : percent(value)}`)
    .join(" · ");

  $("#detail-body").innerHTML = `
    <h2>${escapeHtml(s.name)} <span class="muted">${escapeHtml(s.ticker)}</span></h2>
    <p>${badge(s.rating)} <span class="muted">${escapeHtml(s.confidence)} confidence · ${escapeHtml(s.group)}</span></p>
    <p class="headline">Price <strong>${money(s.price)}</strong> · Fair value <strong>${money(s.fair_value)}</strong> · Premium <strong>${signed(s.gap)}</strong></p>
    <p class="muted">Price as of ${escapeHtml(s.price_date)}; financials to ${escapeHtml(s.period_end)}.</p>
    ${s.stale ? '<p class="warning">The last refresh failed for this company; figures are from an earlier run.</p>' : ""}
    ${s.warnings.map((w) => `<p class="warning">${escapeHtml(w)}</p>`).join("")}
    ${priceChart(s.prices)}
    <h3>How the estimate was built</h3>
    ${s.methods.length
      ? table(["Method", "Now", "Reference", "Implied price"],
        s.methods.map((x) => [escapeHtml(x.name), number(x.current), number(x.reference, x.reference < 10 ? 2 : 1), money(x.implied)]))
      : "<p>Not enough data for any valuation method.</p>"}
    ${assumptions ? `<p class="muted">${escapeHtml(assumptions)}</p>` : ""}
    <h3>Key metrics</h3>
    <dl class="metrics">${metrics.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>
    <h3>Annual financial statements</h3>
    ${table(["Fiscal year end", "Revenue", "Net income", "Operating cash flow", "Capital spending", "Equity", "Debt"],
      s.annual.map((y) => [escapeHtml(y.end), ...["revenue", "net_income", "cfo", "capex", "equity", "debt"].map((k) => compact(y[k]))]))}
    ${notesSection(s.notes)}
    <h3>SEC filings</h3>
    <ul>${s.filings.map((f) => `<li><a href="${escapeHtml(f.url)}" target="_blank" rel="noopener">${escapeHtml(f.form)}</a> filed ${escapeHtml(f.filed)}</li>`).join("")}</ul>`;
}

function showFromHash() {
  const ticker = decodeURIComponent(location.hash.slice(1));
  const stock = state.stocks.find((s) => s.ticker === ticker);
  const dialog = $("#detail");
  if (!stock) {
    dialog.close();
    return;
  }
  renderDetail(stock);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

function bind() {
  for (const id of ["#search", "#sector", "#confidence"]) $(id).addEventListener("input", renderTable);
  $("#summary").addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    state.rating = state.rating === button.dataset.rating ? "" : button.dataset.rating;
    renderSummary();
    renderTable();
  });
  $("#stocks thead").addEventListener("click", (event) => {
    const key = event.target.closest("th")?.dataset.key;
    if (!key) return;
    state.ascending = state.sort === key ? !state.ascending : true;
    state.sort = key;
    renderTable();
  });
  const open = (event) => {
    const row = event.target.closest("tr[data-ticker]");
    if (row && (event.type === "click" || event.key === "Enter")) location.hash = row.dataset.ticker;
  };
  $("#stocks tbody").addEventListener("click", open);
  $("#stocks tbody").addEventListener("keydown", open);
  $("#close").addEventListener("click", () => $("#detail").close());
  $("#detail").addEventListener("close", () => history.replaceState(null, "", location.pathname + location.search));
  window.addEventListener("hashchange", showFromHash);
}

async function start() {
  try {
    const response = await fetch("data/stocks.json", { cache: "no-cache" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    state.stocks = data.stocks;
    $("#updated").textContent = `Updated ${new Date(data.generated).toLocaleString()}.`;
    for (const sector of [...new Set(data.stocks.map((s) => s.sector))].sort()) {
      $("#sector").add(new Option(sector));
    }
    bind();
    renderSummary();
    renderTable();
    showFromHash();
  } catch (error) {
    $("#count").textContent = `Could not load data (${error.message}).`;
  }
}

start();
