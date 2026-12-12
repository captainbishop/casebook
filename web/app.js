"use strict";

const training = window.CASEBOOK_TRAINING;
const reference = window.CASEBOOK_REFERENCE;
const localServer = location.protocol !== "file:";
const explorer = "https://explorer.solana.com/tx/";
const views = ["wallet", "trace", "program", "forensics", "replay", "anadu", "coverage"];
const legacyAliases = { investigate: "wallet", receipts: "trace", connections: "wallet", activity: "replay" };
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
  const mapped = legacyAliases[rawView] || rawView;
  const view = views.includes(mapped) ? mapped : "wallet";
  const params = new URLSearchParams(rawQuery);
  if (rawView === "connections" && !params.has("tab")) params.set("tab", "funding");
  return { view, params, legacy: rawView };
}

function selectView(view, params = null) {
  const target = views.includes(view) ? view : "wallet";
  const queryText = params && [...params.entries()].length ? "?" + params.toString() : "";
  const nextHash = "#" + target + queryText;
  if (location.hash !== nextHash) location.hash = nextHash;
  else showView();
}

const routeListeners = [];
function onRoute(fn) {
  routeListeners.push(fn);
  fn(parseRoute());
}

function showView() {
  const route = parseRoute();
  document.querySelectorAll("[data-view]").forEach(node => { node.hidden = node.dataset.view !== route.view; });
  document.querySelectorAll("[data-page]").forEach(node => {
    if (node.dataset.page === route.view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  if (route.view === "replay" && route.params.get("market") && route.params.get("market") !== market) {
    changeMarket(route.params.get("market"), false);
  }
  if (route.legacy === "activity") {
    find("#activity-section")?.scrollIntoView({ behavior: "smooth" });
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
  const response = await fetch(path + (qs ? "?" + qs : ""), { headers: { Accept: "application/json" } });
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
    ["Wallet History & Archive", "Finalized mentions, live WebSocket watch, SPL/Token-2022 account discovery, resumable SQLite counterparty index.", "Live · /api/wallet-history & /api/address-archive"],
    ["Portfolio & Valuation", "Finalized SOL, SPL & Token-2022 balances grouped by mint with CoinGecko/GeckoTerminal USD quotes and optional Analyst PnL.", "Live · /api/portfolio"],
    ["Transaction & CPI Tracing", "Outer & nested inner CPI execution tree, resolved lookup tables, Anchor IDL decoding, deployment-slot safety, balance deltas, logs.", "Live · /api/trace & /api/receipt"],
    ["Program & Protocol Study", "Upgradeable / LoaderV4 / native deployment slots, executable SHA-256, OtterSec verified builds, on-chain Anchor IDL, upgrade diffs & SQLite history.", "Live · /api/program"],
    ["Universal Account & PDA Decoding", "Decode raw Solana PDA state via owner Anchor IDLs, plus Token-2022 extensions (transfer fee, permanent delegate), ALTs, and Stake accounts.", "Live · /api/account"],
    ["Formal Verification (Lean 4)", "Native lamport conservation, slot-order funding contradiction, replay cutoffs, signed sums/flows, owner counts, ordered transfer routes.", "Live · Compiled native Lean 4.36.0 checker"],
    ["Cross-Chain Bridges", "Circle CCTP V2 Solana message attestations paired with finalized Ethereum, Arbitrum, or Base logs by hash or block range.", "Live · /api/bridge"],
    ["Launch Cohorts", "Early mint acquisition windows, same-slot / shared fee-payer / shared signer / earlier SOL funder signals (bundle membership kept explicit).", "Live · /api/launch"],
    ["Lending & Liquidity", "Kamino lending obligations, leveraged positions, and liquidity snapshots separated from spot wallet holdings.", "Live · /api/positions"],
    ["Market Replay (Spot / Perps / Prediction)", "PumpSwap fills + CoinGecko SOL/USD benchmark, Velocity taker flow, Jupiter Predict owner concentration, LangGraph + Lean 4 verification.", "Live · /api/replay & /api/activity"],
    ["Address Attribution", "Published Circle, Orca, and Token-2022 declarations checked against live account types at a finalized slot.", "Live · /api/attribution"],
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
  const meta = find('meta[name="theme-color"]');
  if (meta) meta.content = next === "dark" ? "#080c12" : "#f4f7f9";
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
    if (backendLbl && st.anadu) {
      backendLbl.textContent = `Backend: ${st.anadu.model} (${st.anadu.mode === "remote_model" ? "LLM + live tools" : "Live mainnet tools + Lean 4"})`;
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
  const bytes = keyBytes(val);
  if (bytes === 64) {
    window.Casebook.openTrace(val);
    input.blur();
    return;
  }
  if (isEvmHash(val)) {
    selectView("forensics");
    const bridgeForm = find("#bridge-form");
    if (bridgeForm) {
      bridgeForm.elements.destination.value = val;
      bridgeForm.elements.signature.focus();
    }
    toast("EVM hash loaded in CCTP V2 Bridge Pairer — add Solana source signature");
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
  showStatus("#omnibox-status", "Unrecognized identifier. Enter a 32-byte Solana address/program/mint, a 64-byte Solana tx signature, or a 0x EVM tx hash.");
});

document.addEventListener("keydown", event => {
  const tag = document.activeElement?.tagName;
  const editing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
  if ((event.key === "/" && !editing) || ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k")) {
    event.preventDefault();
    const box = find("#omnibox-input");
    box.focus();
    box.select();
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
  onRoute,
  openWallet(address, tab = "timeline") {
    const p = new URLSearchParams();
    if (address) p.set("address", address);
    if (tab && tab !== "timeline") p.set("tab", tab);
    selectView("wallet", p);
  },
  openTrace(signature, program = "") {
    const p = new URLSearchParams();
    if (signature) p.set("signature", signature);
    if (program) p.set("program", program);
    selectView("trace", p);
  },
  openProgram(program) {
    const p = new URLSearchParams();
    if (program) p.set("program", program);
    selectView("program", p);
  },
  openBridge(signature) {
    selectView("forensics");
    const form = find("#bridge-form");
    if (form && signature) form.elements.signature.value = signature;
  },
  askAnadu(promptText) {
    selectView("anadu");
    const box = find("#anadu-chat-input");
    if (box) {
      box.value = promptText;
      box.focus();
    }
  },
  monoNode, badge, copyButton, copyText, toast, fmtUsd, keyBytes,
};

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
showView();
checkEngineStatus();
