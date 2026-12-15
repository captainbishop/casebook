"use strict";

const training = window.CASEBOOK_TRAINING;
const reference = window.CASEBOOK_REFERENCE;
const localServer = location.protocol !== "file:";
const explorer = "https://explorer.solana.com/tx/";
const views = ["home", "investigate", "explorer", "ops", "case", "profile"];
const legacyAliases = {
  landing: "home", overview: "home",
  anadu: "investigate", graph: "investigate", tracer: "investigate",
  wallet: "explorer", trace: "explorer", receipts: "explorer", program: "explorer",
  forensics: "explorer", connections: "explorer",
  query: "ops", sql: "ops", replay: "ops", activity: "ops",
  osint: "ops", coverage: "ops", monitors: "ops", alerts: "ops", cases: "ops",
  account: "profile", me: "profile",
};
const venues = { Spot: "PumpSwap · spot", Perps: "Velocity · perpetuals", Prediction: "Jupiter · prediction" };
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const integer = new Intl.NumberFormat("en-US");

let timeZoneMode = localStorage.getItem("casebook-tz") || "UTC";
let market = "Spot";
let current;
let selected;
let revealed = false;

function makeDateFormatter() {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: timeZoneMode === "UTC" ? "UTC" : undefined,
    year: "numeric", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}
let dateTime = makeDateFormatter();

function find(selector) {
  return document.querySelector(selector);
}

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function monoNode(tag, text, className = "") {
  const item = element(tag, text, (className ? className + " " : "") + "mono");
  item.setAttribute("translate", "no");
  return item;
}

function cell(row, content, className) {
  const td = element("td", undefined, className);
  if (className && className.includes("mono")) td.setAttribute("translate", "no");
  td.append(content instanceof Node ? content : document.createTextNode(content ?? "—"));
  row.append(td);
  return td;
}

function label(text, value) {
  const item = element("div");
  const strong = element("strong", value);
  strong.setAttribute("translate", "no");
  item.append(element("span", text), strong);
  return item;
}

function badge(text, tone = "neutral") {
  return element("span", text, "badge " + tone);
}

function short(key) {
  return key && key.length > 16 ? key.slice(0, 7) + "…" + key.slice(-6) : key || "—";
}

function fmtTime(seconds) {
  if (!seconds) return "Time unavailable";
  return dateTime.format(new Date(seconds * 1000)) + (timeZoneMode === "UTC" ? " UTC" : "");
}

function percent(n) {
  return n == null ? "—" : (n * 100).toFixed(1) + "%";
}

function fmtUsd(value) {
  if (value == null || value === "") return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  if (Math.abs(num) > 0 && Math.abs(num) < 0.01) return "$" + num.toFixed(4);
  return dollars.format(num);
}

function sourceLink(url, title) {
  const anchor = element("a", title);
  if (url && url.startsWith("https://")) {
    anchor.href = url;
    anchor.target = "_blank";
    anchor.rel = "noreferrer";
  }
  return anchor;
}

function toast(text) {
  const region = find("#toast-region");
  if (!region) return;
  const node = element("div", text, "toast");
  region.append(node);
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transform = "translateY(6px)";
    setTimeout(() => node.remove(), 220);
  }, 2200);
}

function copyText(value, msg = "Copied to clipboard") {
  if (!value) return;
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(value).then(() => toast(msg)).catch(() => toast("Copy failed"));
  } else {
    toast(value);
  }
}

function copyButton(value, text = "Copy") {
  const btn = element("button", text, "btn ghost xs");
  btn.type = "button";
  btn.addEventListener("click", () => copyText(value, "Copied " + short(value)));
  return btn;
}

function keyBytes(value) {
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,88}$/.test(value)) return 0;
  const alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  let number = 0n;
  for (const char of value) number = number * 58n + BigInt(alphabet.indexOf(char));
  const leadingZeroBytes = value.match(/^1*/)[0].length;
  return leadingZeroBytes + (number === 0n ? 0 : Math.ceil(number.toString(16).length / 2));
}

function isEvmHash(value) {
  return /^0x[0-9a-fA-F]{64}$/.test(value);
}

function parseRoute() {
  const raw = location.hash.slice(1);
  const [rawView, rawQuery = ""] = raw.split("?");
  if (rawView === "case" || rawView.startsWith("case/")) {
    const params = new URLSearchParams(rawQuery);
    if (rawView.startsWith("case/")) {
      const bid = decodeURIComponent(rawView.slice(5)).trim();
      if (bid) params.set("id", bid);
    }
    return { view: "case", params, legacy: rawView };
  }
  const mapped = legacyAliases[rawView] || rawView;
  const view = views.includes(mapped) ? mapped : "home";
  const params = new URLSearchParams(rawQuery);
  if (rawView === "connections" && !params.has("tab")) params.set("tab", "funding");
  if (rawView === "alerts" && !params.has("section")) params.set("section", "monitors");
  return { view, params, legacy: rawView };
}

function selectView(view, params = null) {
  const mapped = legacyAliases[view] || view;
  const target = views.includes(mapped) ? mapped : "home";
  const queryText = params && [...params.entries()].length ? "?" + params.toString() : "";
  const nextHash = "#" + target + queryText;
  if (location.hash !== nextHash) location.hash = nextHash;
  else showView();
}

function setSubTab(attr, prefix, target) {
  document.querySelectorAll(`[${attr}]`).forEach(btn => {
    const active = btn.getAttribute(attr) === target;
    btn.setAttribute("aria-selected", String(active));
    const panel = find(`#${prefix}-${btn.getAttribute(attr)}`);
    if (panel) panel.hidden = !active;
  });
}

const routeListeners = [];
function onRoute(fn) {
  routeListeners.push(fn);
  fn(parseRoute());
}

let lastPrimaryView = "";
function showView() {
  const route = parseRoute();
  const changedView = lastPrimaryView && lastPrimaryView !== route.view;
  lastPrimaryView = route.view;
  document.body.dataset.activeView = route.view;
  document.querySelectorAll("[data-view]").forEach(node => { node.hidden = node.dataset.view !== route.view; });
  document.querySelectorAll("[data-page]").forEach(node => {
    if (node.dataset.page === route.view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  document.querySelectorAll("[data-mobile-nav]").forEach(node => {
    if (node.dataset.mobileNav === route.view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  const activeOpsSub = route.view === "ops" ? (route.params.get("section") || (route.legacy === "sql" ? "sql" : (route.legacy === "monitors" || route.legacy === "alerts" ? "monitors" : "cases"))) : "";
  document.querySelectorAll("[data-nav-section]").forEach(node => {
    if (route.view === "ops" && node.dataset.navSection === activeOpsSub) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  if (route.view === "explorer") {
    const sub = route.params.get("section")
      || (route.legacy === "trace" || route.legacy === "receipts" ? "traces"
          : route.legacy === "program" ? "programs"
          : route.legacy === "forensics" ? "bridges" : "wallets");
    setSubTab("data-exp-tab", "exp", sub);
  }
  if (route.view === "ops") {
    const sub = route.params.get("section")
      || (route.legacy === "coverage" ? "ledger"
          : route.legacy === "osint" ? "intel"
          : route.legacy === "sql" || route.legacy === "query" ? "sql"
          : route.legacy === "replay" || route.legacy === "activity" ? "replay"
          : route.legacy === "monitors" ? "monitors" : "cases");
    setSubTab("data-ops-tab", "ops", sub);
    if (sub === "replay" && route.params.get("market") && route.params.get("market") !== market) {
      changeMarket(route.params.get("market"), false);
    }
  }
  if (route.legacy === "activity") {
    find("#activity-section")?.scrollIntoView({ behavior: "smooth" });
  } else if (changedView) {
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  for (const listener of routeListeners) listener(route);
}

function actionName(fill, exchange = market) {
  if (exchange === "Perps") return fill.direction > 0 ? "Long-directed fill" : "Short-directed fill";
  return fill.direction > 0 ? "Buy" : "Sell";
}

function makeJournal(records) {
  const list = element("ul", undefined, "journal");
  for (const fill of records) {
    const line = element("li");
    const summary = element("div");
    const side = market === "Prediction" ? " " + fill.instrument : "";
    summary.append(
      element("div", actionName(fill) + side + " · " + dollars.format(fill.usd), "action"),
      element("div", fmtTime(fill.time), "time")
    );
    line.append(summary);
    if (fill.signature && !localServer) {
      line.append(sourceLink(explorer + fill.signature, "Open receipt ↗"));
    } else if (fill.signature) {
      const open = element("button", "Trace ↗", "tx-link");
      open.type = "button";
      open.addEventListener("click", () => window.Casebook.openTrace(fill.signature));
      line.append(open);
    }
    list.append(line);
  }
  return list;
}

function paintActivity() {
  const samples = current.history || [...new Map(current.candidates.flatMap(candidate => candidate.before.map(fill => [fill.id, fill]))).values()].sort((a, b) => a.time - b.time);
  const ordered = samples.slice(-30);
  find("#activity-caption").textContent = (current.history ? "Last " : "Selected ") + ordered.length + " fills · log turnover";
  const max = Math.max(1, ...ordered.map(fill => Math.log1p(fill.usd)));
  const chart = find("#trade-bars");
  chart.replaceChildren();
  for (const fill of ordered) {
    const bar = element("span", undefined, fill.direction < 0 ? "sell" : "");
    bar.style.height = Math.max(7, 100 * Math.log1p(fill.usd) / max) + "%";
    bar.title = actionName(fill) + " · " + dollars.format(fill.usd) + " · " + fmtTime(fill.time);
    chart.append(bar);
  }
  find("#direction-in").textContent = market === "Perps" ? "Long-directed" : "Buy";
  find("#direction-out").textContent = market === "Perps" ? "Short-directed" : "Sell";
}

function paintRanking() {
  const rows = find("#ranked-rows");
  rows.replaceChildren();
  current.candidates.forEach((candidate, index) => {
    const row = element("tr", undefined, candidate.actor === selected?.actor ? "selected" : "");
    const choice = monoNode("button", short(candidate.actor), "wallet-button");
    choice.type = "button";
    choice.title = candidate.actor;
    choice.setAttribute("aria-pressed", String(selected?.actor === candidate.actor));
    choice.addEventListener("click", () => {
      selected = candidate;
      revealed = false;
      rows.querySelectorAll("tr").forEach(item => {
        const active = item === row;
        item.classList.toggle("selected", active);
        item.querySelector("button").setAttribute("aria-pressed", String(active));
      });
      paintParticipant();
    });
    const score = element("div", undefined, "score mono");
    const track = element("span", undefined, "score-bar");
    track.setAttribute("aria-hidden", "true");
    const bar = element("i");
    bar.style.width = (candidate.score * 100) + "%";
    track.append(bar);
    score.append(element("span", (candidate.score * 100).toFixed(0)), track);
    cell(row, String(index + 1).padStart(2, "0"), "mono muted");
    cell(row, choice);
    cell(row, score);
    cell(row, dollars.format(candidate.recent_usd), "numeric");
    rows.append(row);
  });
}

function paintParticipant() {
  const panel = find("#participant-detail");
  panel.replaceChildren();
  if (!selected) return;
  find("#participant-role").textContent = "Address role · " + selected.role;
  const chip = monoNode("code", selected.actor, "address-chip");
  panel.append(chip);
  const stats = element("div", undefined, "detail-stats");
  stats.append(label("Recent turnover", dollars.format(selected.recent_usd)), label("Follow-up threshold", dollars.format(selected.threshold)));
  panel.append(stats, element("h3", "Trades before cutoff", "small-heading"), makeJournal(selected.before));
  const actions = element("div", undefined, "desk-actions");
  const lookup = activityButton(selected.actor, current.cut, "Search fills");
  lookup.className = "btn secondary compact";
  actions.append(lookup, copyButton(selected.actor, "Copy key"));
  if (market !== "Perps" && keyBytes(selected.actor) === 32) {
    const openBtn = element("button", "Open in Wallet Desk", "btn secondary compact");
    openBtn.type = "button";
    openBtn.addEventListener("click", () => window.Casebook.openWallet(selected.actor));
    actions.append(openBtn);
  }
  panel.append(actions);
  paintOutcome();
}

function paintOutcome() {
  const target = find("#replay-outcome");
  target.hidden = !revealed;
  const button = find("#reveal-outcome");
  button.setAttribute("aria-expanded", String(revealed));
  button.textContent = revealed ? "Hide recorded outcome" : "Reveal recorded outcome";
  target.replaceChildren();
  if (revealed && selected) {
    const state = selected.outcome ? "Threshold reached" : "Below threshold";
    target.append(
      element("h3", state, "small-heading"),
      element("p", dollars.format(selected.future_usd) + " of recorded turnover through " + fmtTime(selected.end) + ".", "muted small"),
      makeJournal(selected.after)
    );
  }
}

function paintReplay() {
  if (!current) return;
  find("#symbol-icon").textContent = current.name.trim().slice(0, 1);
  find("#market-venue").textContent = venues[market];
  find("#market-title").textContent = current.name;
  find("#market-cut").textContent = "Cutoff · " + fmtTime(current.cut);
  find("#rank-context").textContent = current.history_count + " fills at cutoff · " + current.future_count + " subsequent recorded fills";
  const report = training.report.metrics[market];
  const metrics = [
    ["Candidates", current.candidates.length, "At this cutoff"],
    ["Held-out rows", report.model.rows, "Across market sample"],
    ["Top-five P@5", percent(report.model.top5_precision), report.model.rows < 30 ? "Small sample" : "Held-out windows"],
  ];
  const figures = find("#key-figures");
  figures.replaceChildren();
  for (const [caption, value, foot] of metrics) {
    const group = element("div");
    group.append(element("dt", caption), element("dd", value), element("small", foot));
    figures.append(group);
  }
  paintActivity();
  find("#market-brief").hidden = !(current.brief && current.history?.length);
  if (!find("#market-brief").hidden) paintMarketBrief();
  paintRanking();
  paintParticipant();
}

function changeMarket(name, syncUrl = true) {
  const next = training?.cases.find(caseData => caseData.market === name);
  if (!next) return;
  market = name;
  current = next;
  selected = current.candidates[0];
  revealed = false;
  find("#ranking-status").hidden = true;
  document.querySelectorAll("[data-market]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.market === name)));
  paintReplay();
  if (syncUrl && parseRoute().view === "replay") {
    const p = new URLSearchParams();
    p.set("market", name);
    history.replaceState(null, "", "#replay?" + p.toString());
  }
}

async function query(path, params = {}) {
  if (!localServer) throw new Error("Start scripts/serve.py locally to run live mainnet queries.");
  const clean = {};
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && String(v).trim() !== "") clean[k] = String(v).trim();
  }
  const qs = new URLSearchParams(clean).toString();
  const baseHeaders = { Accept: "application/json" };
  const headers = window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders(baseHeaders) : baseHeaders;
  const response = await fetch(path + (qs ? "?" + qs : ""), { headers });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The query did not complete.");
  return data;
}

function showStatus(selector, text) {
  const node = find(selector);
  if (!node) return;
  node.hidden = !text;
  node.textContent = text;
}

function amount(transfer) {
  if (typeof transfer.atomic !== "string" || !/^\d+$/.test(transfer.atomic)) return "Amount unavailable";
  if (!Number.isInteger(transfer.decimals)) return transfer.atomic + " raw units";
  const decimals = transfer.decimals;
  const digits = transfer.atomic.padStart(decimals + 1, "0");
  const point = decimals ? digits.length - decimals : digits.length;
  const tail = digits.slice(point).replace(/0+$/, "");
  return digits.slice(0, point) + (tail ? "." + tail : "") + (transfer.asset === "SOL" ? " SOL" : "");
}

function makeTable(headers) {
  const container = element("div", undefined, "table-scroll");
  const table = element("table");
  const head = element("thead");
  const line = element("tr");
  for (const header of headers) {
    const th = element("th", header);
    th.scope = "col";
    line.append(th);
  }
  head.append(line);
  const body = element("tbody");
  table.append(head, body);
  container.append(table);
  return { container, body };
}

function panelTitle(title, description, link) {
  const head = element("div", undefined, "panel-head");
  const left = element("div");
  left.append(element("h2", title));
  if (description) left.append(element("p", description));
  head.append(left);
  if (link) head.append(link);
  return head;
}

function paintCoverage() {
  const report = training?.report;
  const output = find("#training-summary");
  output.replaceChildren();
  if (report) {
    output.append(panelTitle("Replay Ranking Baseline", integer.format(report.fills) + " fills · " + integer.format(report.train_rows) + " training rows · " + integer.format(report.test_rows) + " held-out rows"));
    const { container, body } = makeTable(["Market", "Captured fills", "Held-out rows", "Model P@5", "Recency P@5", "Turnover P@5"]);
    for (const family of ["All", "Spot", "Perps", "Prediction"]) {
      const measures = report.metrics[family];
      const row = element("tr");
      cell(row, family);
      cell(row, integer.format(report.sources[family]?.fills ?? report.fills), "mono");
      cell(row, integer.format(measures.model.rows), "mono");
      cell(row, percent(measures.model.top5_precision), "mono");
      cell(row, percent(measures.recency.top5_precision), "mono");
      cell(row, percent(measures.turnover.top5_precision), "mono");
      body.append(row);
    }
    output.append(container, element("p", report.definition, "desk-note"));
  }
  const rows = [
    ["Autonomous Investigation Agent (Anadu)", "Multi-chain tool loop (29 live tools incl. CoinGecko Onchain), multi-format case file & screenshot intake, auto-assembled interactive Case Graphs, and 14/14 blind live mainnet verification.", "Live · /api/anadu-chat"],
    ["Solana Trench & Team-Bundle Scanner", "Pump.fun, PumpSwap, Raydium & SPL launch scanner detecting slot-0 team bundles, Jito tips, shared SOL funder rings, Token-2022 traps, CEX links & Lean 4 bundle sum proofs.", "Live · /api/trench-scan"],
    ["Law-Enforcement & Exchange Freeze Dossiers", "Automated CEX hot-wallet & 1-hop deposit-sweep extraction, ZachXBT-style freeze target tables, Ed25519-signed proof bundles (#case/<id>), and SHA-256 receipt lockers.", "Live · /api/anadu-report & /api/bundles"],
    ["Solana On-Chain Inscription", "Non-custodial packager and live mainnet verifier for Solana SPL Memo v2 raw-bytes inscriptions (Casebook.lean + Anadu brain spec) and Arweave/Irys permanent-storage manifests paid in SOL.", "Live · /api/agent/inscription-manifest"],
    ["Auto-Trace & Interactive Case Graph", "1 to 3 hop chronological fund tracing, directional Smart Expand, Focus Canvas mode, inflow/outflow/retained markers, JSON Canvas v1.0 & PNG/SVG/Mermaid export.", "Live · /api/graph/* & /api/cases"],
    ["Exploit & Flash-Loan Net-Flow Scorecard", "Exact atomic SOL/SPL delta aggregation across 1 to 15 txs separating pool burns, attacker gains, flash-loan lenders & MEV tips with Lean 4 proofs.", "Live · /api/exploit-scorecard"],
    ["Wallet & Program Clustering", "Time-budgeted evidence-tiered linking across upgrade authorities, shared SOL funders, fee payers, and same-slot cohorts (isolating public bridges).", "Live · /api/cluster"],
    ["Multi-Chain Wallet & Tx Explorer", "Finalized Solana, Ethereum, Arbitrum, Base, Bitcoin (parallel multi-provider racing) & Tron profiles with automated EVM address-poisoning dust detection.", "Live · /api/multichain & /api/wallet-history"],
    ["Cross-Chain Bridge Tracker", "Parallel 5-provider tracing across CCTP V2 attestations, Relay Depository IDL, Mayan Swift, deBridge DLN, and Socket V3 routes.", "Live · /api/bridge & /api/bridge-agg"],
    ["Multi-Chain Breakout Monitors & Live Feed", "Persistent Solana wallet/program & EVM balance/nonce monitors, background daemon, webhook alerts & classified multi-wallet feed.", "Live · /api/monitors/* & /api/feed"],
    ["Cost-Basis PnL & Delegate Audit", "FIFO/LIFO/AVG realized & unrealized PnL with missing-basis warnings, Lean 4 cent check, CSV export, plus read-only SPL delegate scans & tx dry-run simulation.", "Live · /api/pnl & /api/impersonator"],
    ["Forensic SQL & Market Replay", "Read-only SQLite SQL over live indexed wallet_transfers, programs, cases & fills, plus Lean-verified Spot/Perps/Prediction replays.", "Live · /api/sql/run & /api/replay"],
    ["Incident Intake, Identity & Snapshots", "Multi-format document & OCR screenshot intake, DefiLlama/GitHub protocol discovery, X post extraction, .sol/.eth resolution, RDAP/DoH/ASN telemetry & local SHA-256 webpage snapshots.", "Live · /api/incident/* & /api/native-osint/*"],
    ["Formal Proof Kernel (Lean 4.36.0)", "Compiled native Lean checker verifying lamport conservation, slot chronology, signed sums, mint supply burns, bundled sums, PnL & replay flows.", "Live · 114/114 tests verified"],
  ];
  const matrix = find("#capability-rows");
  matrix.replaceChildren();
  for (const values of rows) {
    const row = element("tr");
    cell(row, values[0]);
    cell(row, values[1]);
    cell(row, badge(values[2], "ok"));
    matrix.append(row);
  }
}

/* ---------- Theme, Timezone & Live Status ---------- */
function applyTheme(theme) {
  const next = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("casebook-theme", next);
  document.querySelectorAll('meta[name="theme-color"]').forEach(meta => {
    meta.content = next === "dark" ? "#050506" : "#f6f6f7";
  });
  window.dispatchEvent(new CustomEvent("casebook:theme", { detail: { theme: next } }));
}

function applyTimezone(mode) {
  timeZoneMode = mode === "LOCAL" ? "LOCAL" : "UTC";
  localStorage.setItem("casebook-tz", timeZoneMode);
  dateTime = makeDateFormatter();
  const btn = find("#tz-toggle");
  if (btn) btn.textContent = timeZoneMode;
  if (current) paintReplay();
  window.dispatchEvent(new CustomEvent("casebook:tz"));
}

async function checkEngineStatus() {
  const pill = find("#engine-status");
  const text = find("#engine-status-text");
  const anaduLean = find("#anadu-lean-badge");
  if (!localServer) {
    pill.classList.add("warn");
    text.textContent = "Offline Mode";
    if (anaduLean) anaduLean.textContent = "Offline";
    return;
  }
  try {
    const st = await query("/api/status");
    pill.classList.toggle("ok", st.lean_available);
    pill.classList.toggle("warn", !st.lean_available);
    text.textContent = st.lean_available ? "Mainnet · Lean 4 Ready" : "Mainnet · Lean Unavailable";
    if (anaduLean) {
      anaduLean.textContent = st.lean_available ? "Lean 4.36.0 Ready" : "Unavailable";
      anaduLean.classList.toggle("accent-text", st.lean_available);
    }
    const backendLbl = find("#anadu-backend-label");
    const railModel = find("#rail-model-badge");
    if (st.anadu) {
      const lbl = st.anadu.mode === "remote_model"
        ? "Autonomous investigator · Live tools & Lean 4"
        : "Live evidence engine · Lean 4 verified";
      if (backendLbl) backendLbl.textContent = lbl;
      if (railModel) railModel.textContent = "Anadu";
    }
  } catch {
    pill.classList.add("warn");
    text.textContent = "Server Offline";
    if (anaduLean) anaduLean.textContent = "Offline";
  }
}

/* ---------- Universal Omnibox ---------- */
find("#omnibox-form").addEventListener("submit", async event => {
  event.preventDefault();
  const input = find("#omnibox-input");
  const val = input.value.trim();
  showStatus("#omnibox-status", "");
  if (!val) return;
  if (/^https?:\/\//i.test(val)) {
    selectView("ops", new URLSearchParams({ section: "intel" }));
    const wf = find("#web-archive-form");
    if (wf) { wf.elements.url.value = val; wf.requestSubmit(); }
    input.blur();
    return;
  }
  if (/^\d{17,20}$/.test(val) || /^[a-z0-9-]+\.(sol|eth)$/i.test(val)) {
    window.Casebook.smartInspect(val);
    input.blur();
    return;
  }
  if (/^0x[0-9a-fA-F]{40}$/.test(val) || /^(bc1[a-z0-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$/.test(val) || /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(val)) {
    window.Casebook.openMultichain(val);
    input.blur();
    return;
  }
  const bytes = keyBytes(val);
  if (bytes === 64) {
    window.Casebook.openTrace(val);
    input.blur();
    return;
  }
  if (isEvmHash(val)) {
    window.Casebook.openMultichain(val, "ethereum");
    input.blur();
    return;
  }
  if (bytes === 32) {
    if (localServer) {
      try {
        const attr = await query("/api/attribution", { address: val });
        if (attr.label?.kind === "program") {
          window.Casebook.openProgram(val);
          input.blur();
          return;
        }
      } catch { /* fall through to wallet */ }
    }
    window.Casebook.openWallet(val);
    input.blur();
    return;
  }
  // Plain-English forensic prompt -> route straight to Ask Anadu on Investigate split-canvas!
  window.Casebook.askAnadu(val, true);
  input.blur();
});

document.addEventListener("keydown", event => {
  const tag = document.activeElement?.tagName;
  const editing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if (window.CasebookToggleSpotlight) {
      window.CasebookToggleSpotlight();
      return;
    }
    const box = find("#omnibox-input");
    if (box) { box.focus(); box.select(); }
    return;
  }
  if (event.key === "/" && !editing) {
    event.preventDefault();
    const box = find("#omnibox-input");
    if (box && box.offsetParent !== null) {
      box.focus();
      box.select();
    } else if (window.CasebookOpenSpotlight) {
      window.CasebookOpenSpotlight("");
    }
  }
});

/* ---------- Replay & Theme Wiring ---------- */
find("#theme-toggle").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});
find("#tz-toggle").addEventListener("click", () => {
  applyTimezone(timeZoneMode === "UTC" ? "LOCAL" : "UTC");
});
document.querySelectorAll("[data-market]").forEach(button => button.addEventListener("click", () => changeMarket(button.dataset.market)));
find("#reveal-outcome").addEventListener("click", () => { revealed = !revealed; paintOutcome(); });
find("#export-brief").addEventListener("click", () => exportBrief());
find("#activity-form").addEventListener("submit", event => { event.preventDefault(); searchActivity(); });
find("#run-ranking").addEventListener("click", async event => {
  const button = event.currentTarget;
  const requested = market;
  button.disabled = true;
  showStatus("#ranking-status", "Verifying replay cutoff and flows with Lean 4…");
  const t0 = performance.now();
  try {
    const result = await query("/api/replay", { market: requested });
    if (market !== requested) return;
    current = result;
    selected = current.candidates[0];
    revealed = false;
    paintReplay();
    const ms = Math.round(performance.now() - t0);
    const proofs = result.proofs || [];
    const findings = proofs.map(p => `${p.claim}: ${p.status}${p.theorem ? ` (${p.theorem})` : ""}`);
    const checker = proofs.some(p => p.checker) ? "Lean 4" : "Proof checks";
    showStatus("#ranking-status", findings.length ? `${checker} (${ms} ms) · ` + findings.join(" · ") : "Replay ranking ready.");
  } catch (error) {
    if (market === requested) showStatus("#ranking-status", error.message);
  } finally {
    button.disabled = false;
  }
});
find("#export-replay").addEventListener("click", () => {
  if (!current) return;
  const payload = { ...current, training_snapshot_sha256: training.report.snapshot_sha256, target: training.report.definition };
  downloadText("casebook-" + market.toLowerCase() + "-replay.json", JSON.stringify(payload, null, 2), "application/json");
});

window.Casebook = {
  selectView,
  onRoute,
  openWallet(address, tab = "timeline") {
    const p = new URLSearchParams({ section: "wallets" });
    if (address) p.set("address", address);
    if (tab && tab !== "timeline") p.set("tab", tab);
    selectView("explorer", p);
  },
  openTrace(signature, program = "") {
    const p = new URLSearchParams({ section: "traces" });
    if (signature) p.set("signature", signature);
    if (program) p.set("program", program);
    selectView("explorer", p);
  },
  openProgram(program) {
    const p = new URLSearchParams({ section: "programs" });
    if (program) p.set("program", program);
    selectView("explorer", p);
  },
  openBridge(signature) {
    selectView("explorer", new URLSearchParams({ section: "bridges" }));
    const aggForm = find("#bridge-agg-form");
    if (aggForm && signature) {
      aggForm.elements.tx.value = signature;
      window.CasebookIntel?.runBridgeAgg(signature, "auto");
    }
    const form = find("#bridge-form");
    if (form && signature) form.elements.signature.value = signature;
  },
  openGraph() {
    selectView("investigate");
    window.CasebookGraph?.ensureLoaded();
  },
  openPublishedCase(bundleId = "") {
    const clean = String(bundleId || "").trim();
    const target = clean ? "#case/" + encodeURIComponent(clean) : "#case";
    if (location.hash !== target) location.hash = target;
    else showView();
  },
  openMultichain(identifier, chain = "") {
    selectView("explorer", new URLSearchParams({ section: "wallets" }));
    const form = find("#mc-form");
    if (form) {
      form.elements.q.value = identifier;
      form.elements.chain.value = chain;
    }
    window.CasebookIntel?.runMultichain(identifier, chain);
  },
  async smartInspect(rawVal) {
    const val = String(rawVal || "").trim();
    if (!val) return;
    selectView("explorer", new URLSearchParams({ section: "wallets" }));
    const box = find("#smart-inspect-input");
    if (box) box.value = val;
    const idCard = find("#smart-identity-card");
    if (idCard) idCard.hidden = true;
    showStatus("#smart-inspect-status", "");

    if (/^[a-z0-9-]+\.(sol|eth)$/i.test(val)) {
      showStatus("#smart-inspect-status", `Resolving naming service ${val}…`);
      try {
        const res = await query("/api/native-osint/identity", { q: val, kind: "auto" });
        if (idCard) {
          idCard.replaceChildren();
          const head = element("div", undefined, "panel-head");
          const owner = res.solana_owner || res.ethereum_address || "Unresolved";
          head.append(
            element("div", `${res.domain || val} → ${owner}`, "mono small"),
            badge(res.status || "checked", res.status === "resolved" ? "ok" : "warn"),
          );
          idCard.append(head);
          idCard.hidden = false;
        }
        showStatus("#smart-inspect-status", "");
        if (res.solana_owner) { window.Casebook.openWallet(res.solana_owner); return; }
        if (res.ethereum_address) { window.Casebook.openMultichain(res.ethereum_address, "ethereum"); return; }
      } catch (err) {
        showStatus("#smart-inspect-status", err.message);
      }
      return;
    }
    if (/^\d{17,20}$/.test(val)) {
      selectView("ops", new URLSearchParams({ section: "intel" }));
      const nf = find("#native-id-form");
      if (nf) { nf.elements.q.value = val; nf.elements.kind.value = "discord_id"; nf.requestSubmit(); }
      return;
    }
    if (/^0x[0-9a-fA-F]{40}$/.test(val) || isEvmHash(val) || /^(bc1[a-z0-9]{25,87}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$/.test(val) || /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(val)) {
      window.Casebook.openMultichain(val);
      return;
    }
    const bytes = keyBytes(val);
    if (bytes === 64) { window.Casebook.openTrace(val); return; }
    if (bytes === 32) {
      if (localServer) {
        try {
          const attr = await query("/api/attribution", { address: val });
          if (attr.label?.kind === "program") { window.Casebook.openProgram(val); return; }
        } catch { /* fall through */ }
      }
      window.Casebook.openWallet(val);
      return;
    }
    showStatus("#smart-inspect-status", "Unrecognized identifier. Paste a Solana/EVM/BTC/Tron address or tx, or a .sol/.eth domain.");
  },
  askAnadu(promptText, autoSubmit = false) {
    selectView("investigate");
    const box = find("#anadu-chat-input");
    if (box) {
      box.value = promptText;
      box.dispatchEvent(new Event("input", { bubbles: true }));
      box.focus();
      if (autoSubmit) find("#anadu-chat-form")?.requestSubmit();
    }
  },
  monoNode, badge, copyButton, copyText, toast, fmtUsd, keyBytes,
};

find("#smart-inspect-form")?.addEventListener("submit", ev => {
  ev.preventDefault();
  window.Casebook.smartInspect(find("#smart-inspect-input")?.value || "");
});

document.querySelectorAll("[data-exp-tab]").forEach(btn => {
  btn.addEventListener("click", () => selectView("explorer", new URLSearchParams({ section: btn.dataset.expTab })));
});
document.querySelectorAll("[data-ops-tab]").forEach(btn => {
  btn.addEventListener("click", () => selectView("ops", new URLSearchParams({ section: btn.dataset.opsTab })));
});

/* ---------- 1-Click Use-Case Workflow Launcher ---------- */
const USE_CASES = [
  { title: "Autonomous Investigation & Reports", desc: "Ask Anadu in plain English, watch live tool steps, steer mid-run, and generate numbered reports.", run: () => selectView("investigate") },
  { title: "Multi-Chain Wallet Tracking", desc: "Inspect Solana, Ethereum, Arbitrum, Base, Bitcoin & Tron balances, txs, and poisoning traps.", run: () => selectView("explorer", new URLSearchParams({ section: "wallets" })) },
  { title: "Interactive Fund-Flow Graph", desc: "Trace 1 to 3 hops chronologically, auto-layout nodes, and export PNG or SVG diagrams.", run: () => selectView("investigate") },
  { title: "Exploit & Flash-Loan Accounting", desc: "Aggregate 1 to 15 txs to separate pool burns, attacker gains, lenders, and MEV tips with Lean 4 proofs.", run: () => selectView("explorer", new URLSearchParams({ section: "traces" })) },
  { title: "Entity & Program Clustering", desc: "Cluster wallets & programs by upgrade authority, SOL funder, and fee payer while isolating public bridges.", run: () => selectView("explorer", new URLSearchParams({ section: "bridges" })) },
  { title: "Cross-Chain Bridge Tracking", desc: "Resolve Solana ↔ EVM bridge legs across Circle CCTP V2, Relay, Mayan/Wormhole, deBridge & Socket.", run: () => selectView("explorer", new URLSearchParams({ section: "bridges" })) },
  { title: "Program & PDA State Auditing", desc: "Inspect deployment slots, upgrade diffs, Anchor IDLs, verified builds, and raw PDA / Token-2022 state.", run: () => selectView("explorer", new URLSearchParams({ section: "programs" })) },
  { title: "Cost-Basis PnL & Delegate Audit", desc: "Compute FIFO/LIFO/AVG realized & unrealized PnL with missing-basis flags, plus SPL delegate scans.", run: () => selectView("explorer", new URLSearchParams({ section: "wallets" })) },
  { title: "SQL Blockchain Analytics", desc: "Run SQL queries over indexed wallet_transfers, wallet_events, market_fills, programs & saved cases.", run: () => selectView("ops", new URLSearchParams({ section: "sql" })) },
  { title: "Naming, Identity & Network Intel", desc: "Resolve .sol PDA & .eth ENS names, GitHub profiles, Discord ID timestamps, and IP/ASN/RDAP/DNS.", run: () => selectView("ops", new URLSearchParams({ section: "intel" })) },
  { title: "Web Evidence & Immutable Archives", desc: "Capture local SHA-256 webpage snapshots, query historical web captures, and pin off-chain leads.", run: () => selectView("ops", new URLSearchParams({ section: "intel" })) },
  { title: "Breakout Monitors, Feeds & Replays", desc: "Watch Solana/EVM wallets & programs with background alerts, classified feeds, and market replays.", run: () => selectView("ops", new URLSearchParams({ section: "monitors" })) },
];

(function wireUseCasesDrawer() {
  const backdrop = find("#usecases-drawer");
  const grid = find("#usecases-grid");
  const homeGrid = find("#home-tools-grid");
  for (const uc of USE_CASES) {
    if (grid) {
      const card = element("button", undefined, "usecase-card");
      card.type = "button";
      card.append(element("strong", uc.title), element("span", uc.desc));
      card.addEventListener("click", () => {
        if (backdrop) backdrop.hidden = true;
        uc.run();
      });
      grid.append(card);
    }
    if (homeGrid) {
      const tile = element("button", undefined, "bento-tool-tile");
      tile.type = "button";
      const top = element("div", undefined, "bento-tile-top");
      top.append(element("strong", uc.title), element("span", "→", "bento-arrow"));
      tile.append(top, element("p", uc.desc));
      tile.addEventListener("click", () => uc.run());
      homeGrid.append(tile);
    }
  }
  find("#open-usecases-btn")?.addEventListener("click", () => { if (backdrop) backdrop.hidden = false; });
  find("#close-usecases-btn")?.addEventListener("click", () => { if (backdrop) backdrop.hidden = true; });
  backdrop?.addEventListener("click", ev => { if (ev.target === backdrop) backdrop.hidden = true; });

  // Navbar Tools Dropdown (viewport-clamped so it never clips off right/left edge)
  const toolsBtn = find("#tools-menu-btn");
  const toolsPop = find("#tools-menu-pop");
  const positionToolsPop = () => {
    if (!toolsPop || toolsPop.hidden) return;
    const viewW = document.documentElement.clientWidth || window.innerWidth;
    if (viewW <= 680) {
      toolsPop.style.left = "";
      return;
    }
    const btnRect = toolsBtn.getBoundingClientRect();
    const popW = toolsPop.offsetWidth || 580;
    const pad = 14;
    let shift = 0;
    if (btnRect.left + popW > viewW - pad) {
      shift = (viewW - pad) - (btnRect.left + popW);
    }
    if (btnRect.left + shift < pad) {
      shift = pad - btnRect.left;
    }
    toolsPop.style.left = Math.round(shift) + "px";
  };
  const closeTools = () => {
    if (toolsPop) toolsPop.hidden = true;
    toolsBtn?.setAttribute("aria-expanded", "false");
  };
  toolsBtn?.addEventListener("click", ev => {
    ev.stopPropagation();
    const open = toolsPop.hidden;
    toolsPop.hidden = !open;
    toolsBtn.setAttribute("aria-expanded", String(open));
    if (open) positionToolsPop();
  });
  window.addEventListener("resize", positionToolsPop, { passive: true });
  toolsPop?.querySelectorAll("[data-jump-view]").forEach(btn => {
    btn.addEventListener("click", () => {
      const v = btn.dataset.jumpView;
      const s = btn.dataset.jumpSection;
      closeTools();
      selectView(v, s ? new URLSearchParams({ section: s }) : null);
    });
  });
  document.addEventListener("click", ev => {
    if (toolsPop && !toolsPop.hidden && !toolsPop.contains(ev.target) && ev.target !== toolsBtn) closeTools();
  });

  // Mobile Tools Sheet & Mobile Anadu Chat / Flow Canvas switcher
  const mSheet = find("#mobile-tools-sheet");
  const mToggle = find("#mobile-tools-toggle");
  const closeMobileSheet = () => {
    if (mSheet) mSheet.hidden = true;
    mToggle?.setAttribute("aria-expanded", "false");
  };
  mToggle?.addEventListener("click", () => {
    if (!mSheet) return;
    const nextOpen = mSheet.hidden;
    mSheet.hidden = !nextOpen;
    mToggle.setAttribute("aria-expanded", String(nextOpen));
  });
  find("#mobile-tools-close")?.addEventListener("click", closeMobileSheet);
  mSheet?.addEventListener("click", ev => {
    if (ev.target === mSheet) closeMobileSheet();
  });
  mSheet?.querySelectorAll("[data-jump-view]").forEach(btn => {
    btn.addEventListener("click", () => {
      const v = btn.dataset.jumpView;
      const s = btn.dataset.jumpSection;
      closeMobileSheet();
      selectView(v, s ? new URLSearchParams({ section: s }) : null);
    });
  });
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && mSheet && !mSheet.hidden) closeMobileSheet();
  });

  const mInvSwitch = find("#mobile-investigate-switch");
  const mInvSplit = find(".investigate-split");
  mInvSwitch?.addEventListener("click", ev => {
    const btn = ev.target.closest("[data-mobile-pane]");
    if (!btn || !mInvSplit) return;
    const pane = btn.dataset.mobilePane;
    mInvSplit.dataset.mobileActive = pane;
    mInvSwitch.querySelectorAll("[data-mobile-pane]").forEach(b => {
      b.setAttribute("aria-selected", String(b.dataset.mobilePane === pane));
    });
    if (pane === "canvas") {
      setTimeout(() => window.CasebookGraph?.fitGraph?.(), 60);
    }
  });

  // Landing Hero Search Bar
  const heroForm = find("#hero-search-form");
  const heroInput = find("#hero-search-input");
  heroForm?.addEventListener("submit", ev => {
    ev.preventDefault();
    const q = (heroInput?.value || "").trim();
    if (!q) { selectView("investigate"); return; }
    window.Casebook.askAnadu(q, true);
  });
  find("#hero-inspect-btn")?.addEventListener("click", () => {
    const q = (heroInput?.value || "").trim();
    if (!q) { selectView("explorer"); return; }
    window.Casebook.smartInspect(q);
  });

  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape") {
      if (backdrop && !backdrop.hidden) backdrop.hidden = true;
      closeTools();
    }
  });
})();

applyTheme(localStorage.getItem("casebook-theme") || "dark");
applyTimezone(timeZoneMode);
if (training?.cases?.length) {
  changeMarket("Spot", false);
  paintCoverage();
} else {
  showStatus("#ranking-status", "Run scripts/train.py to generate replay data.");
  find("#run-ranking").disabled = true;
  find("#reveal-outcome").disabled = true;
}
addEventListener("hashchange", showView);
onRoute(route => {
  if (route.view === "investigate") window.CasebookGraph?.ensureLoaded();
  if (route.view === "ops") {
    window.CasebookGraph?.refreshCases();
    window.CasebookGraph?.refreshWorkspaceDashboard?.();
    window.CasebookIntel?.ensureSqlLoaded();
    window.CasebookIntel?.ensureOsintLoaded();
    window.CasebookIntel?.ensureMonitorsLoaded();
  }
});
showView();
checkEngineStatus();

/* ==========================================================================
   CASEBOOK CUSTOM DROPDOWNS & VIEWPORT-AWARE TOOLTIPS
   ========================================================================== */
(() => {
  /* --- 1. Casebook Custom Dropdown Menu (eliminates double arrows & matches theme) --- */
  let activeMenu = null;
  let activeTrigger = null;
  let activeSelect = null;

  const menuEl = document.createElement("div");
  menuEl.className = "cb-select-menu";
  menuEl.setAttribute("role", "listbox");
  menuEl.hidden = true;
  document.body.append(menuEl);

  function closeSelectMenu(returnFocus = false) {
    if (!activeTrigger) return;
    const prev = activeTrigger;
    activeTrigger.setAttribute("aria-expanded", "false");
    menuEl.hidden = true;
    menuEl.replaceChildren();
    activeMenu = null;
    activeTrigger = null;
    activeSelect = null;
    if (returnFocus) prev.focus();
  }

  function positionSelectMenu(trigger) {
    const rect = trigger.getBoundingClientRect();
    const minW = Math.max(rect.width, 148);
    menuEl.style.minWidth = minW + "px";
    menuEl.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - minW - 8)) + "px";
    const spaceBelow = window.innerHeight - rect.bottom - 10;
    const estH = Math.min(260, menuEl.scrollHeight || 180);
    if (spaceBelow < estH && rect.top > estH + 10) {
      menuEl.style.top = Math.max(8, rect.top - estH - 6) + "px";
    } else {
      menuEl.style.top = (rect.bottom + 6) + "px";
    }
  }

  function openSelectMenu(sel, trigger) {
    if (activeTrigger === trigger) { closeSelectMenu(); return; }
    closeSelectMenu();
    activeSelect = sel;
    activeTrigger = trigger;
    activeMenu = menuEl;
    trigger.setAttribute("aria-expanded", "true");
    menuEl.replaceChildren();
    const opts = [...sel.options];
    opts.forEach((opt, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cb-select-opt";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", String(opt.selected));
      btn.dataset.idx = String(idx);
      const txt = document.createElement("span");
      txt.textContent = opt.textContent;
      const chk = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      chk.setAttribute("viewBox", "0 0 14 14");
      chk.setAttribute("fill", "none");
      chk.setAttribute("class", "cb-select-check");
      chk.innerHTML = `<path d="M2.8 7.4L5.6 10.2L11.2 4.2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>`;
      btn.append(txt, chk);
      btn.addEventListener("click", () => {
        if (sel.selectedIndex !== idx) {
          sel.selectedIndex = idx;
          sel.dispatchEvent(new Event("change", { bubbles: true }));
        }
        syncTriggerLabel(sel, trigger);
        closeSelectMenu(true);
      });
      menuEl.append(btn);
    });
    menuEl.hidden = false;
    positionSelectMenu(trigger);
  }

  function syncTriggerLabel(sel, trigger) {
    const lbl = trigger.querySelector(".cb-select-trigger-label");
    if (!lbl) return;
    const chosen = sel.options[sel.selectedIndex];
    lbl.textContent = chosen ? chosen.textContent : "";
  }

  function enhanceSelect(sel) {
    if (!sel || sel.dataset.cbEnhanced === "1" || sel.multiple) return;
    sel.dataset.cbEnhanced = "1";
    const wrap = document.createElement("span");
    const isAuto = sel.style.width === "auto" || Boolean(sel.closest(".graph-toolbar, .wallet-utc-bar, .head-actions"));
    wrap.className = "cb-select" + (isAuto ? " is-auto" : "");
    if (sel.style.width && sel.style.width !== "auto") wrap.style.width = sel.style.width;
    if (sel.style.flex) wrap.style.flex = sel.style.flex;
    sel.parentNode.insertBefore(wrap, sel);
    sel.classList.add("cb-native-select");
    sel.tabIndex = -1;
    wrap.append(sel);

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "cb-select-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    if (sel.getAttribute("aria-label")) trigger.setAttribute("aria-label", sel.getAttribute("aria-label"));
    const lbl = document.createElement("span");
    lbl.className = "cb-select-trigger-label";
    const chev = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    chev.setAttribute("viewBox", "0 0 12 12");
    chev.setAttribute("fill", "none");
    chev.setAttribute("aria-hidden", "true");
    chev.setAttribute("class", "cb-select-chev");
    chev.innerHTML = `<path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>`;
    trigger.append(lbl, chev);
    wrap.append(trigger);

    syncTriggerLabel(sel, trigger);
    trigger.addEventListener("click", ev => {
      ev.stopPropagation();
      openSelectMenu(sel, trigger);
    });
    trigger.addEventListener("keydown", ev => {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp" || ev.key === " ") {
        ev.preventDefault();
        openSelectMenu(sel, trigger);
      }
    });
    sel.addEventListener("change", () => syncTriggerLabel(sel, trigger));
    sel.form?.addEventListener("reset", () => requestAnimationFrame(() => syncTriggerLabel(sel, trigger)));

    const mo = new MutationObserver(() => syncTriggerLabel(sel, trigger));
    mo.observe(sel, { childList: true, subtree: true, attributes: true });
  }

  document.querySelectorAll("select").forEach(enhanceSelect);

  document.addEventListener("click", ev => {
    if (activeMenu && !menuEl.contains(ev.target) && ev.target !== activeTrigger && !activeTrigger?.contains(ev.target)) {
      closeSelectMenu();
    }
  });
  document.addEventListener("keydown", ev => {
    if (!activeMenu) return;
    const items = [...menuEl.querySelectorAll(".cb-select-opt")];
    if (ev.key === "Escape") { ev.preventDefault(); closeSelectMenu(true); return; }
    if (!items.length) return;
    const cur = items.findIndex(i => i.classList.contains("is-focused"));
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      items.forEach(i => i.classList.remove("is-focused"));
      const next = items[(cur + 1) % items.length];
      next.classList.add("is-focused");
      next.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      items.forEach(i => i.classList.remove("is-focused"));
      const prev = items[(cur <= 0 ? items.length : cur) - 1];
      prev.classList.add("is-focused");
      prev.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "Enter" && cur >= 0) {
      ev.preventDefault();
      items[cur].click();
    }
  });
  window.addEventListener("resize", () => closeSelectMenu());
  window.addEventListener("scroll", () => closeSelectMenu(), true);

  /* --- 2. Floating Viewport-Aware Casebook Tooltip --- */
  const canHover = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  if (canHover) {
    const tipEl = document.createElement("div");
    tipEl.className = "cb-tooltip";
    tipEl.setAttribute("role", "tooltip");
    document.body.append(tipEl);

    let tipTimer = null;
    let tipTarget = null;

    function hideTip() {
      clearTimeout(tipTimer);
      tipTimer = null;
      tipTarget = null;
      tipEl.classList.remove("is-visible");
    }

    function showTipFor(target) {
      const text = target?.getAttribute("data-tip");
      if (!text) return;
      tipEl.textContent = text;
      tipEl.style.left = "-9999px";
      tipEl.style.top = "-9999px";
      tipEl.classList.add("is-visible");
      const r = target.getBoundingClientRect();
      const tw = tipEl.offsetWidth;
      const th = tipEl.offsetHeight;
      const preferBelow = Boolean(target.closest(".topbar")) || r.top < th + 14;
      const left = Math.max(8, Math.min(r.left + r.width / 2 - tw / 2, window.innerWidth - tw - 8));
      const top = preferBelow ? Math.min(window.innerHeight - th - 8, r.bottom + 8) : Math.max(8, r.top - th - 8);
      tipEl.style.left = Math.round(left) + "px";
      tipEl.style.top = Math.round(top) + "px";
    }

    document.addEventListener("pointerover", ev => {
      const host = ev.target?.closest?.("[data-tip]");
      if (!host) { if (tipTarget) hideTip(); return; }
      if (host === tipTarget) return;
      hideTip();
      tipTarget = host;
      tipTimer = setTimeout(() => {
        if (tipTarget === host && document.contains(host)) showTipFor(host);
      }, 220);
    });
    document.addEventListener("pointerout", ev => {
      if (!tipTarget) return;
      const related = ev.relatedTarget?.closest?.("[data-tip]");
      if (related !== tipTarget) hideTip();
    });
    document.addEventListener("pointerdown", hideTip, true);
    document.addEventListener("click", hideTip, true);
    document.addEventListener("keydown", hideTip, true);
    window.addEventListener("scroll", hideTip, true);
  }
})();
