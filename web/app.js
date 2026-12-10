"use strict";

const training = window.CASEBOOK_TRAINING;
const reference = window.CASEBOOK_REFERENCE;
const localServer = location.protocol !== "file:";
const explorer = "https://explorer.solana.com/tx/";
const views = ["investigate", "replay", "activity", "connections", "receipts", "coverage"];
const venues = {Spot: "PumpSwap · spot", Perps: "Velocity · perpetuals", Prediction: "Jupiter · prediction"};
const dateTime = new Intl.DateTimeFormat("en-GB", {timeZone: "Africa/Lagos", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit"});
const dollars = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 2});
const integer = new Intl.NumberFormat("en-US");
let market = "Spot";
let current;
let selected;
let revealed = false;
let receiptRequest = 0;
let fundingRequest = 0;

function find(selector) {
  return document.querySelector(selector);
}

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function cell(row, content, className) {
  const td = element("td", undefined, className);
  td.append(content instanceof Node ? content : document.createTextNode(content ?? "—"));
  row.append(td);
  return td;
}

function label(text, value) {
  const item = element("div");
  item.append(element("span", text), element("strong", value));
  return item;
}

function short(key) {
  return key && key.length > 16 ? key.slice(0, 7) + "…" + key.slice(-6) : key || "—";
}

function fmtTime(seconds) {
  return seconds ? dateTime.format(new Date(seconds * 1000)) + " WAT" : "Time unavailable";
}

function percent(n) {
  return n == null ? "—" : (n * 100).toFixed(1) + "%";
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

const toolsMenu = find(".utility-nav");

function closeTools() {
  if (!toolsMenu.open) return;
  const summary = toolsMenu.querySelector("summary");
  const restoreFocus = toolsMenu.contains(document.activeElement);
  toolsMenu.open = false;
  if (restoreFocus) summary.focus();
}

function showView() {
  const name = location.hash.slice(1);
  const view = views.includes(name) ? name : "investigate";
  document.querySelectorAll("[data-view]").forEach(node => { node.hidden = node.dataset.view !== view; });
  document.querySelectorAll("[data-page]").forEach(node => {
    if (node.dataset.page === view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  closeTools();
}

function selectView(view) {
  location.hash = view;
  showView();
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
    summary.append(element("div", actionName(fill) + side + " · " + dollars.format(fill.usd), "action"), element("div", fmtTime(fill.time), "time"));
    line.append(summary);
    if (fill.signature && !localServer) {
      line.append(sourceLink(explorer + fill.signature, "Open receipt ↗"));
    } else if (fill.signature) {
      const open = element("button", "Inspect ↗", "tx-link");
      open.type = "button";
      open.addEventListener("click", () => inspect(fill.signature));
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
    const choice = element("button", short(candidate.actor), "wallet-button");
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
    cell(row, String(index + 1).padStart(2, "0"), "rank-cell mono");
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
  panel.append(element("code", selected.actor, "address-chip"));
  const stats = element("div", undefined, "detail-stats");
  stats.append(label("Recent turnover", dollars.format(selected.recent_usd)), label("Follow-up threshold", dollars.format(selected.threshold)));
  panel.append(stats, element("h3", "Trades before cutoff", "small-heading"), makeJournal(selected.before));
  const lookup = activityButton(selected.actor, current.cut, "View address activity");
  lookup.className = "button secondary compact";
  panel.append(lookup);
  if (market !== "Perps") {
    const button = element("button", "Open in funding connections", "button secondary compact");
    button.type = "button";
    button.addEventListener("click", () => {
      const form = find("#funding-form");
      form.elements.address.value = selected.actor;
      form.elements.before.value = selected.before.at(-1)?.signature || "";
      find("#funding-status").textContent = "";
      find("#funding-result").hidden = true;
      selectView("connections");
      form.elements.address.focus();
    });
    panel.append(button);
  }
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
    target.append(element("h3", state, "small-heading"), element("p", dollars.format(selected.future_usd) + " of recorded turnover through " + fmtTime(selected.end) + "."), makeJournal(selected.after));
  }
}

function paintReplay() {
  find("#symbol-icon").textContent = current.name.trim().slice(0, 1);
  find("#market-venue").textContent = venues[market];
  find("#market-title").textContent = current.name;
  find("#market-cut").textContent = "Cutoff · " + fmtTime(current.cut);
  find("#rank-context").textContent = current.history_count + " fills at cutoff · " + current.future_count + " subsequent recorded fills";
  const report = training.report.metrics[market];
  const metrics = [
    ["Candidates", current.candidates.length, "At this cutoff"],
    ["Held-out examples", report.model.rows, "Across this market sample"],
    ["Top-five precision", percent(report.model.top5_precision), report.model.rows < 30 ? "Small comparison sample" : "Across held-out windows"],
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

function changeMarket(name) {
  const next = training?.cases.find(caseData => caseData.market === name);
  if (!next) return;
  market = name;
  current = next;
  selected = current.candidates[0];
  revealed = false;
  find("#ranking-status").hidden = true;
  document.querySelectorAll("[data-market]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.market === name)));
  paintReplay();
}

async function query(path, params) {
  if (!localServer) throw new Error("Start the local Casebook server to run a new query. The captured replay and receipt can be opened from this file.");
  const response = await fetch(path + "?" + new URLSearchParams(params), {headers: {"Accept": "application/json"}});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The query did not complete.");
  return data;
}

function showStatus(selector, text) {
  const node = find(selector);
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
    const cell = element("th", header);
    cell.scope = "col";
    line.append(cell);
  }
  head.append(line);
  const body = element("tbody");
  table.append(head, body);
  container.append(table);
  return {container, body};
}

function panelTitle(title, description, link) {
  const head = element("div", undefined, "panel-head");
  const left = element("div");
  left.append(element("h2", title), element("p", description));
  head.append(left);
  if (link) head.append(link);
  return head;
}

function balanceCheck(check, totals) {
  const box = element("section", undefined, "balance-check");
  const heading = {reconciled: "Native SOL totals reconcile", different: "Native SOL totals differ", unavailable: "Native SOL check unavailable"};
  box.append(element("h3", heading[check.status]));
  if (totals) {
    const values = element("div", undefined, "detail-stats");
    values.append(label("Opening lamports", integer.format(BigInt(totals.opening))),
      label("Closing lamports", integer.format(BigInt(totals.closing))), label("Network fee", integer.format(BigInt(totals.fee))));
    box.append(values);
  }
  box.append(element("p", check.reason || "Lean 4 checked whether closing balances plus the network fee equal opening balances.", "subtext"));
  return box;
}

function paintReceipt(data) {
  const output = find("#receipt-result");
  output.replaceChildren(panelTitle(data.success ? "Finalized receipt" : "Finalized failed transaction", "Slot " + integer.format(data.slot) + " · " + fmtTime(data.time), sourceLink(data.source, "Open explorer ↗")));
  const meta = element("div", undefined, "participant-detail");
  meta.append(element("div", "Fee payer", "small-heading"), activityButton(data.fee_payer, data.time, data.fee_payer));
  const signers = element("div", undefined, "mono wrap");
  data.signers.forEach((address, index) => {
    if (index) signers.append(" · ");
    signers.append(activityButton(address, data.time, address));
  });
  meta.append(element("div", "Transaction signers", "small-heading"), signers);
  output.append(meta);
  if (data.balance_check) output.append(balanceCheck(data.balance_check, data.balance_totals));
  output.append(element("div", data.transfers.length + " decoded transfers", "participant-detail small-heading"));
  const {container, body} = makeTable(["Path", "From account", "To account", "Asset", "Amount"]);
  for (const transfer of data.transfers) {
    const row = element("tr");
    cell(row, transfer.path, "mono");
    cell(row, activityButton(transfer.source, data.time, short(transfer.source)), "mono");
    cell(row, activityButton(transfer.destination, data.time, short(transfer.destination)), "mono");
    cell(row, short(transfer.asset), "mono").title = transfer.asset || "";
    cell(row, amount(transfer), "mono");
    body.append(row);
  }
  if (data.transfers.length) output.append(container);
  else output.append(element("p", "No supported transfers were decoded for this receipt.", "message"));
  output.hidden = false;
}

async function inspect(signature, useReference = false) {
  const request = ++receiptRequest;
  const form = find("#receipt-form");
  form.elements.signature.value = signature;
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  const output = find("#receipt-result");
  output.hidden = true;
  selectView("receipts");
  showStatus("#receipt-status", "Loading finalized receipt…");
  try {
    const data = useReference ? reference : await query("/api/receipt", {signature});
    if (request !== receiptRequest) return;
    if (!data) throw new Error("The captured reference receipt is unavailable.");
    paintReceipt(data);
    showStatus("#receipt-status", useReference ? "Captured PumpSwap example." : "Receipt loaded from Solana mainnet.");
  } catch (error) {
    if (request === receiptRequest) showStatus("#receipt-status", error.message);
  } finally {
    if (request === receiptRequest) button.disabled = false;
  }
}

function paintFunding(data) {
  const output = find("#funding-result");
  const description = data.seed + " · " + data.scanned + " address-history entries scanned · Up to " + data.per_address + " per address · Depth " + data.depth;
  output.replaceChildren(panelTitle(data.edges.length + " observed inbound transfers", description));
  const {container, body} = makeTable(["Hop", "From", "To", "Amount", "Receipt", "Source activity"]);
  for (const edge of data.edges) {
    const row = element("tr");
    cell(row, edge.hop, "mono");
    const pivot = element("button", short(edge.source), "wallet-button");
    pivot.type = "button";
    pivot.title = "Trace " + edge.source;
    pivot.addEventListener("click", () => {
      const form = find("#funding-form");
      form.elements.address.value = edge.source;
      form.elements.before.value = edge.signature;
      output.hidden = true;
      showStatus("#funding-status", "Source address and reference transaction selected. Trace funding to search earlier transfers.");
      form.elements.address.focus();
    });
    cell(row, pivot, "mono");
    cell(row, short(edge.destination), "mono").title = edge.destination;
    cell(row, amount(edge), "mono");
    cell(row, sourceLink(edge.source_url, "Path " + edge.path + " ↗"));
    cell(row, activityButton(edge.source, edge.time, "Search fills"));
    body.append(row);
  }
  if (data.edges.length) output.append(container);
  else output.append(element("p", "No incoming native SOL transfers were found in the scanned history.", "message"));
  if (data.errors.length) output.append(element("p", data.errors.length + " provider read errors. Coverage is partial.", "message"));
  output.hidden = false;
}

function paintFundingTiming(data) {
  const output = find("#funding-check-result");
  const descriptions = {
    contradicted: ["Funding link contradicted", "The proposed source appears in a later slot. Lean 4 checked the ordering rule."],
    unresolved: ["Funding link unresolved", "Lean 4 checked that the proposed source appears in the same or an earlier slot."],
    unavailable: ["Funding timing unavailable", data.reason],
  };
  output.replaceChildren(panelTitle(...descriptions[data.status]));
  const {container, body} = makeTable(["Role", "Finalized slot", "Receipt"]);
  data.receipts.forEach((record, index) => {
    const row = element("tr");
    cell(row, index === 0 ? "Proposed source" : "Transaction to check");
    cell(row, integer.format(BigInt(record.slot)), "mono");
    cell(row, sourceLink(record.source, short(record.signature) + " ↗"), "mono");
    body.append(row);
  });
  output.append(container);
  output.hidden = false;
}

function paintCoverage() {
  const report = training?.report;
  if (!report) return;
  const output = find("#training-summary");
  output.append(panelTitle("Training run", integer.format(report.fills) + " fills · " + integer.format(report.train_rows) + " training rows · " + integer.format(report.test_rows) + " held-out rows"));
  const {container, body} = makeTable(["Market", "Captured fills", "Held-out rows", "Model P@5", "Recency P@5", "Turnover P@5"]);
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
  const owners = report.sources.Prediction.held_out_participants;
  const scope = owners ? " from " + owners + " sampled position owners" : "";
  output.append(container, element("p", report.definition + " Prediction has " + report.metrics.Prediction.model.rows + " held-out rows" + scope + ".", "panel-head subtext"));
  const rows = [
    ["Accounts and funding", "Incoming SOL, fee payer, signers and transfer paths at a known cutoff.", "Bounded live trace and receipt inspection"],
    ["Launchpads and spot", "Launch chronology, early allocations, accumulation and exits, pool changes, and verified bundle membership when a bundle record exists.", "Buy/sell turnover and two-sided sender counts on PumpSwap"],
    ["Perps", "Reconstruct fills, position changes, collateral, funding payments and liquidations.", "Velocity taker flow with and without the largest subaccount"],
    ["Prediction", "Funds committed, breadth behind odds moves, position changes and settlements.", "Contract turnover and sampled owner counts from Jupiter Predict"],
    ["Lending and staking", "Borrow, collateral and redemption history, shared collateral exposure and liquidation scenarios.", "Proposed"],
    ["LP and yield", "Migrations, vault ownership, liquidity removed and effect on executable depth.", "Transfer evidence in reference receipt"],
    ["Payments, bridges and RWAs", "Trace stablecoin deployment, venue handoffs, issuer flows, tokenized asset prices and governance context.", "Proposed"],
    ["Consumer apps and NFTs", "Retention beyond incentives, asset ownership activity and program participation over time.", "Proposed"],
    ["Investigations", "Save an evidence path, cross-check prior public incident roles, review hypotheses, and compare against a dated control group.", "Address search at a cutoff, funding and receipt pivots, brief and replay exports"],
  ];
  const matrix = find("#capability-rows");
  for (const values of rows) {
    const row = element("tr");
    values.forEach(value => cell(row, value));
    matrix.append(row);
  }
}

toolsMenu.addEventListener("click", event => {
  if (event.target.closest("a")) closeTools();
});
toolsMenu.addEventListener("keydown", event => {
  if (event.key === "Escape") closeTools();
});
document.addEventListener("click", event => {
  if (!toolsMenu.contains(event.target)) closeTools();
});
addEventListener("hashchange", showView);
showView();
document.querySelectorAll("[data-market]").forEach(button => button.addEventListener("click", () => changeMarket(button.dataset.market)));
find("#reveal-outcome").addEventListener("click", () => { revealed = !revealed; paintOutcome(); });
find("#export-brief").addEventListener("click", exportBrief);
find("#activity-form").addEventListener("submit", event => { event.preventDefault(); searchActivity(); });
find("#run-ranking").addEventListener("click", async event => {
  const button = event.currentTarget;
  const requested = market;
  button.disabled = true;
  showStatus("#ranking-status", "Checking the replay with anadu…");
  try {
    const result = await query("/api/replay", {market: requested});
    if (market !== requested) return;
    current = result;
    selected = current.candidates[0];
    revealed = false;
    paintReplay();
    const proofs = result.proofs || [];
    const findings = proofs.map(proof => proof.claim + " " + proof.status);
    const checker = proofs.some(proof => proof.checker) ? "Lean 4" : "Proof checks";
    showStatus("#ranking-status", findings.length ? [checker, ...findings].join(" · ") : "Replay ranking ready.");
  } catch (error) {
    if (market === requested) showStatus("#ranking-status", error.message);
  } finally {
    button.disabled = false;
  }
});
find("#export-replay").addEventListener("click", () => {
  if (!current) return;
  const payload = {...current, training_snapshot_sha256: training.report.snapshot_sha256, target: training.report.definition};
  downloadText("casebook-" + market.toLowerCase() + "-replay.json", JSON.stringify(payload, null, 2), "application/json");
});
find("#funding-form").addEventListener("submit", async event => {
  event.preventDefault();
  const request = ++fundingRequest;
  const form = event.currentTarget;
  const submit = form.querySelector("[type=submit]");
  submit.disabled = true;
  find("#funding-result").hidden = true;
  showStatus("#funding-status", "Searching finalized address history…");
  try {
    const result = await query("/api/funding", Object.fromEntries(new FormData(form).entries()));
    if (request !== fundingRequest) return;
    paintFunding(result);
    showStatus("#funding-status", "Transfers are linked to their finalized receipts.");
  } catch (error) {
    if (request === fundingRequest) showStatus("#funding-status", error.message);
  } finally {
    if (request === fundingRequest) submit.disabled = false;
  }
});
const capturedFunding = window.CASEBOOK_FUNDING_EXAMPLE;
find("#funding-check-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector("[type=submit]");
  const fields = form.querySelectorAll("input");
  const params = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
  submit.disabled = true;
  fields.forEach(field => { field.readOnly = true; });
  find("#funding-check-result").hidden = true;
  showStatus("#funding-check-status", "Reading both finalized receipts…");
  try {
    paintFundingTiming(await query("/api/funding-timing", params));
    showStatus("#funding-check-status", "");
  } catch (error) {
    showStatus("#funding-check-status", error.message);
  } finally {
    submit.disabled = false;
    fields.forEach(field => { field.readOnly = false; });
  }
});
find("#captured-funding").hidden = !capturedFunding;
find("#captured-funding").addEventListener("click", () => {
  ++fundingRequest;
  const form = find("#funding-form");
  form.elements.address.value = capturedFunding.seed;
  form.elements.before.value = capturedFunding.before || "";
  form.elements.depth.value = String(capturedFunding.depth);
  form.querySelector("[type=submit]").disabled = false;
  paintFunding(capturedFunding);
  showStatus("#funding-status", "Captured on " + fmtTime(Date.parse(capturedFunding.captured_at) / 1000) + " from finalized Solana receipts.");
});
find("#receipt-form").addEventListener("submit", event => { event.preventDefault(); inspect(event.currentTarget.elements.signature.value.trim()); });
find("#reference-receipt").addEventListener("click", () => { if (reference) inspect(reference.signature, true); });
if (reference) find("#receipt-form").elements.signature.value = reference.signature;
if (training?.cases?.length) {
  changeMarket("Spot");
  paintCoverage();
} else {
  showStatus("#ranking-status", "Run training to generate a replay.");
  find("#run-ranking").disabled = true;
  find("#reveal-outcome").disabled = true;
}
