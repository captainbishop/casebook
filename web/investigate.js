"use strict";

(() => {
  const example = window.CASEBOOK_FUNDING_EXAMPLE;
  const el = id => document.getElementById(id);
  const input = el("subject-input");
  const historyStack = [];
  let currentWallet;
  let detail = "timeline";
  let mapPoints = [];
  let fundingRequest = 0;

  const empty = text => element("p", text, "desk-note");

  function btn(text, run, style = "btn ghost xs") {
    const control = element("button", text, style);
    control.type = "button";
    control.addEventListener("click", run);
    return control;
  }

  function captured(address) {
    const events = new Map();
    for (const tx of example?.edges || []) {
      if (tx.source !== address && tx.destination !== address) continue;
      if (!events.has(tx.signature)) {
        events.set(tx.signature, {
          signature: tx.signature, slot: tx.slot, time: tx.time,
          source: tx.source_url, state: "captured", transfers: [],
        });
      }
      events.get(tx.signature).transfers.push(tx);
    }
    return events;
  }

  function syncUrl(state) {
    if (!state) return;
    if (location.hash.startsWith("#explorer") || location.hash.startsWith("#wallet")) {
      const p = new URLSearchParams({ section: "wallets" });
      if (!state.recorded || state.address !== example?.seed) p.set("address", state.address);
      if (detail !== "timeline") p.set("tab", detail);
      history.replaceState(null, "", "#explorer?" + p.toString());
    }
  }

  function showWallet(address, recorded, previous = false, targetTab = "timeline") {
    if (currentWallet) {
      stopWatch();
      if (!previous && currentWallet.address !== address) {
        historyStack.push({ address: currentWallet.address, recorded: currentWallet.recorded });
      }
    }
    currentWallet = {
      address, recorded,
      events: recorded ? captured(address) : new Map(),
      cursor: null, head: null, gap: null, busy: false,
      watching: false, selected: null,
      positions: null, positionBusy: false, positionError: "",
      portfolio: null, portfolioBusy: false, portfolioError: "",
      archive: null, archiveBusy: false, archiveError: "",
      attribution: null,
    };
    detail = ["timeline", "portfolio", "pnl", "archive", "positions", "funding", "impersonator"].includes(targetTab) ? targetTab : "timeline";
    const showingExample = recorded && address === example?.seed;
    input.value = showingExample ? "" : address;
    input.removeAttribute("aria-invalid");
    showStatus("#lookup-status", "");
    el("recorded-wallet").hidden = true;
    const pulseBoard = el("network-pulse-board");
    if (pulseBoard) pulseBoard.hidden = true;
    const mcRes = el("mc-result");
    if (mcRes) mcRes.hidden = true;
    el("wallet-workspace").hidden = false;
    resetUtcWindow();
    el("subject-name").textContent = short(address);
    el("subject-full").textContent = address;
    el("subject-attribution").hidden = true;
    const fundingForm = el("funding-form");
    if (fundingForm) fundingForm.elements.address.value = address;
    const icon = el("identicon");
    icon.replaceChildren();
    for (let i = 0; i < 25; i++) {
      const index = Math.floor(i / 5) * 3 + Math.min(i % 5, 4 - i % 5);
      icon.append(element("i", undefined, address.charCodeAt(index % address.length) % 2 ? "on" : ""));
    }
    el("investigation-status").textContent = recorded
      ? "Recorded SOL transfer sample · Captured " + (example?.captured_at || "").slice(0, 10)
      : "Reading finalized transactions mentioning this address…";
    el("kpi-portfolio-usd").textContent = "—";
    el("kpi-portfolio-sub").textContent = localServer ? "Open Portfolio tab to value" : "Local server required";
    el("kpi-archive-count").textContent = "—";
    el("kpi-archive-sub").textContent = "Token-account aware";
    syncUrl(currentWallet);
    if (localServer) checkAttribution(currentWallet);
    if (recorded) {
      render();
    } else {
      loadPage(currentWallet, "initial");
    }
    if (localServer && detail === "portfolio") fetchPortfolio(currentWallet);
    if (localServer && detail === "archive") fetchArchive(currentWallet, 0, 0);
    if (localServer && detail === "positions") fetchPositions(currentWallet);
  }

  async function checkAttribution(state) {
    try {
      const attr = await query("/api/attribution", { address: state.address });
      if (state !== currentWallet) return;
      state.attribution = attr;
      const node = el("subject-attribution");
      if (attr.label) {
        node.textContent = `${attr.label.entity} · ${attr.label.role} (${attr.status === "published_address_confirmed" ? "Confirmed" : attr.status})`;
        node.className = "badge " + (attr.status === "published_address_confirmed" ? "ok" : "warn");
        node.hidden = false;
      } else {
        node.hidden = true;
      }
    } catch { /* optional badge */ }
  }

  function activity(state) {
    const rows = [];
    for (const rec of [...state.events.values()].sort((a, b) => b.slot - a.slot || a.signature.localeCompare(b.signature))) {
      const before = rows.length;
      for (const t of rec.transfers || []) {
        const out = [t.source, t.source_owner].includes(state.address);
        const incoming = [t.destination, t.destination_owner].includes(state.address);
        if (!out && !incoming) continue;
        const self = out && incoming;
        const peer = self ? null : incoming ? t.source_owner || t.source : t.destination_owner || t.destination;
        const endpointKind = t.asset === "SOL" ? "Transfer address" : (incoming ? t.source_owner : t.destination_owner) ? "Token-account owner" : "Token account";
        rows.push({
          id: rec.signature + "/t/" + t.path, rec, path: t.path, transfer: t, peer, endpointKind,
          title: t.operation || (self ? "Self transfer" : incoming ? "Received" : "Sent"), incoming,
        });
      }
      for (const a of rec.actions || []) {
        rows.push({ id: rec.signature + "/a/" + a.path, rec, path: a.path, title: a.label, action: a });
      }
      if (rows.length === before) {
        rows.push({
          id: rec.signature, rec,
          title: rec.state === "failed" || rec.success === false ? "Failed transaction" : rec.state === "unavailable" ? "Receipt unavailable" : "Address mentioned",
        });
      }
    }
    return rows;
  }

  function qty(t) {
    if (!t) return "—";
    return amount(t) + (t.asset && t.asset !== "SOL" ? " " + short(t.asset) : "");
  }

  function select(row) {
    currentWallet.selected = row.id;
    render();
  }

  function render() {
    const state = currentWallet;
    if (!state) return;
    const rows = activity(state);
    const selected = rows.find(r => r.id === state.selected) || rows[0];
    if (selected) state.selected = selected.id;
    const peers = new Map();
    for (const row of rows) {
      if (row.peer) {
        if (!peers.has(row.peer)) peers.set(row.peer, []);
        peers.get(row.peer).push(row);
      }
    }
    el("previous-wallet").hidden = !historyStack.length;
    el("watch-wallet").textContent = state.watching ? "Stop watching" : "Watch address";
    showStatus("#watch-status", state.watchMessage || "");
    el("kpi-events-count").textContent = integer.format(state.events.size);
    el("kpi-events-sub").textContent = state.recorded ? "Captured sample" : (state.cursor ? "Paginated · more available" : "Loaded mentions");
    el("kpi-peers-count").textContent = integer.format(peers.size);

    document.querySelectorAll("[data-detail]").forEach(b => b.setAttribute("aria-selected", String(b.dataset.detail === detail)));
    for (const key of ["timeline", "portfolio", "pnl", "archive", "positions", "funding", "impersonator"]) {
      const node = el("desk-" + key);
      if (node) node.hidden = key !== detail;
    }
    drawReceipt(selected, peers);
    if (detail === "timeline") drawTimeline(state, rows);
    if (detail === "portfolio") drawPortfolio(state);
    if (detail === "archive" && !el("explorer").hidden) {
      drawCounterparties(state, peers, selected);
      drawArchive(state);
    }
    if (detail === "positions") drawPositions(state);
  }

  function makeDeskTable(headers, rows, selectedIdx = -1) {
    const container = element("div", undefined, "desk-table");
    const table = element("table");
    const head = table.createTHead().insertRow();
    for (const h of headers) {
      const th = element("th", h);
      th.scope = "col";
      head.append(th);
    }
    const body = table.createTBody();
    rows.forEach((values, i) => {
      const tr = body.insertRow();
      if (i === selectedIdx) tr.className = "selected";
      for (const v of values) cell(tr, v);
    });
    container.append(table);
    return container;
  }

  function drawTimeline(state, rows) {
    const panel = el("desk-timeline-body");
    panel.replaceChildren();
    if (rows.length) {
      const table = makeDeskTable(["Action", "Amount", "Counterparty / Protocol", "Slot"], rows.map(row => {
        const peer = row.peer ? short(row.peer) : row.action?.venue || "—";
        const slot = integer.format(row.rec.slot);
        const actionBtn = btn(row.title, () => select(row), "receipt-select");
        actionBtn.setAttribute("aria-pressed", String(row.id === state.selected));
        const amtNode = element("span", qty(row.transfer), "mono " + (row.transfer ? (row.incoming ? "pos" : "neg") : "muted"));
        const peerNode = element("span", peer, "mono muted");
        peerNode.setAttribute("translate", "no");
        return [actionBtn, amtNode, peerNode, element("span", slot, "mono muted")];
      }), rows.findIndex(row => row.id === state.selected));
      panel.append(table);
    } else {
      panel.append(empty(state.busy ? "Reading finalized address history…" : "No activity in the loaded records."));
    }
    if (state.cursor) {
      const older = btn(state.busy ? "Loading older…" : "Load older transactions", () => loadPage(state, "older"), "btn secondary compact");
      older.disabled = state.busy;
      const controls = element("div", undefined, "desk-controls");
      controls.append(older);
      panel.append(controls);
    }
  }

  function drawReceipt(row, peers) {
    const box = el("desk-receipt");
    box.replaceChildren();
    if (!row) { box.append(empty("Select an activity row to inspect its receipt.")); return; }
    box.append(element("h3", row.title + (row.transfer ? " · " + qty(row.transfer) : "")));
    const facts = element("dl", undefined, "receipt-facts");
    function fact(name, value, mono = false) {
      const dd = element("dd", value);
      if (mono) dd.setAttribute("translate", "no");
      facts.append(element("dt", name), dd);
    }
    fact("Slot", integer.format(row.rec.slot), true);
    fact("Time", fmtTime(row.rec.time));
    fact("Signature", short(row.rec.signature), true);
    if (row.path !== undefined) fact("Instruction path", row.path, true);
    if (row.peer) {
      fact(row.endpointKind, short(row.peer), true);
      fact("Observed transfers", String(peers.get(row.peer).length), true);
    }
    if (row.action) {
      fact("Protocol", row.action.venue);
      fact("Instruction", row.action.instruction, true);
    }
    if (row.rec.reason) fact("Provider note", row.rec.reason);
    box.append(facts);
    if (row.action) box.append(empty("Program executed this instruction. Wallet authority requires account-role evidence in CPI Tracer."));
    if (row.transfer?.withheld_fee != null) box.append(empty("Token-2022 withheld transfer fee detected. Amount shown is gross."));
    const links = element("div", undefined, "desk-actions");
    if (localServer) links.append(btn("Open Full CPI Trace", () => window.Casebook.openTrace(row.rec.signature), "btn primary compact"));
    if (row.peer) links.append(btn("Open Counterparty", () => pivot(row.peer), "btn secondary compact"));
    links.append(copyButton(row.rec.signature, "Copy Sig"), sourceLink(row.rec.source, "Explorer ↗"));
    box.append(links);
  }

  /* ---------- Portfolio & CoinGecko PnL ---------- */
  async function fetchPortfolio(state) {
    if (!localServer || state.portfolioBusy) return;
    state.portfolioBusy = true;
    state.portfolioError = "";
    showStatus("#portfolio-status", "Fetching SOL, SPL & Token-2022 balances and CoinGecko USD quotes…");
    render();
    try {
      const analytics = el("portfolio-analytics")?.checked ? "true" : "false";
      state.portfolio = await query("/api/portfolio", { address: state.address, analytics });
      if (state !== currentWallet) return;
      el("kpi-portfolio-usd").textContent = window.Casebook.fmtUsd(state.portfolio.priced_wallet_assets_usd);
      el("kpi-portfolio-sub").textContent = `${state.portfolio.assets.length} assets · ${state.portfolio.unpriced_assets} unpriced`;
      showStatus("#portfolio-status", `Valuation status: ${state.portfolio.valuation_status} · Observed ${fmtTime(Date.parse(state.portfolio.observed_at) / 1000)}`);
    } catch (e) {
      if (state === currentWallet) {
        state.portfolioError = e.message;
        showStatus("#portfolio-status", e.message);
      }
    } finally {
      state.portfolioBusy = false;
      if (state === currentWallet) render();
    }
  }

  function drawPortfolio(state) {
    const body = el("portfolio-body");
    body.replaceChildren();
    el("load-portfolio").disabled = state.portfolioBusy;
    if (!localServer) { body.append(empty("Start scripts/serve.py locally to fetch live wallet balances and CoinGecko USD quotes.")); return; }
    if (!state.portfolio) {
      body.append(empty(state.portfolioBusy ? "Querying Solana RPC and CoinGecko…" : "Click Fetch Portfolio to load finalized SOL, SPL, and Token-2022 balances."));
      return;
    }
    const p = state.portfolio;
    const summary = element("div", undefined, "desk-controls");
    summary.append(
      badge("Priced: " + window.Casebook.fmtUsd(p.priced_wallet_assets_usd), "ok"),
      badge(p.assets.length + " assets", "info"),
      badge(p.unpriced_assets + " unpriced", p.unpriced_assets ? "warn" : "neutral"),
    );
    for (const [key, cov] of Object.entries(p.balance_coverage || {})) {
      const lbl = key === "sol" ? "SOL" : key.startsWith("Tokenz") ? "Token-2022" : "SPL Token";
      summary.append(badge(`${lbl}: ${cov.status}`, cov.status === "observed" ? "ok" : "bad"));
    }
    body.append(summary);

    if (p.assets.length) {
      const { container, body: tbody } = makeTable(["Asset / Mint", "Program", "Balance", "Unit USD", "Value USD", "Accounts"]);
      for (const a of p.assets) {
        const tr = element("tr");
        const mintLabel = a.kind === "sol" ? "Native SOL" : short(a.mint);
        const mintNode = a.mint ? btn(mintLabel, () => window.Casebook.openWallet(a.mint), "data-link") : element("strong", "Native SOL");
        if (a.mint) mintNode.title = a.mint;
        cell(tr, mintNode, "mono");
        cell(tr, a.program ? (a.program.startsWith("Tokenz") ? badge("Token-2022", "info") : badge("SPL", "neutral")) : badge("System", "ok"));
        cell(tr, a.balance, "mono numeric");
        cell(tr, a.quote ? window.Casebook.fmtUsd(a.quote.usd) : "Unpriced", "mono numeric");
        cell(tr, a.value_usd != null ? window.Casebook.fmtUsd(a.value_usd) : "—", "mono numeric");
        cell(tr, String((a.accounts || []).length), "mono numeric");
        tbody.append(tr);
      }
      body.append(container);
    } else {
      body.append(empty("No non-zero SOL or token balances reported for this wallet."));
    }

    if (p.coingecko_wallet) {
      const cg = element("div", undefined, "desk-controls");
      cg.append(element("strong", "CoinGecko Analyst Analytics: "), element("span", JSON.stringify(p.coingecko_wallet).slice(0, 320), "mono small muted wrap"));
      body.append(cg);
    }
    if (p.price_errors && Object.keys(p.price_errors).length) {
      body.append(empty("Price feed warnings: " + Object.entries(p.price_errors).map(([k, v]) => `${k}: ${v}`).join(" · ")));
    }
  }

  /* ---------- Archive & Counterparty Map ---------- */
  async function fetchArchive(state, pages, receipts) {
    if (!localServer || state.archiveBusy) return;
    state.archiveBusy = true;
    state.archiveError = "";
    showStatus("#archive-status", pages ? `Indexing +${pages} signature pages and up to ${receipts} receipts into ~/.casebook/wallets.sqlite3…` : "Reading local SQLite wallet archive…");
    render();
    try {
      state.archive = await query("/api/address-archive", { address: state.address, offset: 0, pages, receipts });
      if (state !== currentWallet) return;
      const counts = state.archive.coverage?.receipt_counts || {};
      const total = Object.values(counts).reduce((a, b) => a + b, 0);
      el("kpi-archive-count").textContent = integer.format(total);
      el("kpi-archive-sub").textContent = `${(state.archive.coverage?.sources || []).length} tracked accounts · ${(state.archive.counterparties || []).length} counterparties`;
      showStatus("#archive-status", state.archive.scope);
    } catch (e) {
      if (state === currentWallet) {
        state.archiveError = e.message;
        showStatus("#archive-status", e.message);
      }
    } finally {
      state.archiveBusy = false;
      if (state === currentWallet) render();
    }
  }

  function drawArchive(state) {
    const body = el("archive-body");
    body.replaceChildren();
    el("read-archive").disabled = state.archiveBusy;
    el("index-archive").disabled = state.archiveBusy;
    if (!localServer) { body.append(empty("Start scripts/serve.py to read or advance the local SQLite wallet archive.")); return; }
    if (!state.archive) {
      body.append(empty(state.archiveBusy ? "Accessing SQLite archive…" : "Click Read Local to view cached records, or Index +2 Pages to scan SPL/Token-2022 accounts."));
      return;
    }
    const a = state.archive;
    const cov = a.coverage || {};
    const bar = element("div", undefined, "desk-controls");
    bar.append(
      badge(`${(cov.sources || []).length} sources`, "info"),
      badge(cov.all_discovered_sources_exhausted ? "All sources exhausted" : "More history available", cov.all_discovered_sources_exhausted ? "ok" : "warn"),
    );
    for (const [k, v] of Object.entries(cov.receipt_counts || {})) {
      bar.append(badge(`${k}: ${v}`, k === "indexed" ? "ok" : k === "failed" ? "bad" : "neutral"));
    }
    body.append(bar);

    if (a.counterparties?.length) {
      const { container, body: tbody } = makeTable(["Archived Counterparty", "Transfers", "Last Slot", "Sample"]);
      for (const cp of a.counterparties) {
        const tr = element("tr");
        cell(tr, btn(short(cp.counterparty), () => window.Casebook.openWallet(cp.counterparty), "data-link"), "mono");
        cell(tr, String(cp.transfer_count), "mono numeric");
        cell(tr, integer.format(cp.last_slot), "mono numeric");
        cell(tr, btn("Trace ↗", () => window.Casebook.openTrace(cp.sample_signature), "data-link"));
        tbody.append(tr);
      }
      body.append(container);
    } else {
      body.append(empty("No archived counterparties yet. Click Index +2 Pages to pull finalized receipts into SQLite."));
    }
  }

  function drawCounterparties(state, peers, selected) {
    const peerList = [...peers].sort((a, b) => b[1].length - a[1].length);
    el("peer-map").hidden = !peerList.length;
    if (peerList.length) {
      const transfers = peerList.reduce((count, [, rows]) => count + rows.length, 0);
      el("map-meta").textContent = peers.size + (peers.size === 1 ? " counterparty" : " counterparties")
        + " · " + transfers + (transfers === 1 ? " transfer" : " transfers");
      drawMap(state, peerList, selected);
    }
    el("peer-rows").replaceChildren(peerList.length
      ? makeDeskTable(["Counterparty", "Role", "Transfers", "Action"], peerList.map(([addr, rr]) => [
        btn(short(addr), () => select(rr[0]), "data-link"),
        rr[0].endpointKind,
        element("span", String(rr.length), "mono numeric"),
        btn("Open Desk", () => pivot(addr), "btn ghost xs"),
      ]))
      : empty("No direct transfer counterparties in the currently loaded page."));
  }

  function drawMap(state, peers, selected) {
    const layer = el("map-nodes");
    layer.replaceChildren();
    const list = peers.slice(0, 8);
    if (selected?.peer && !list.some(([addr]) => addr === selected.peer)) {
      list[list.length - 1] = peers.find(([addr]) => addr === selected.peer);
    }
    el("map-range").textContent = peers.length > list.length ? list.length + " of " + peers.length + " shown" : "";
    mapPoints = [];
    function addNode(address, x, y, style, onClick) {
      const n = btn("", onClick, "w-node " + style);
      n.title = address;
      n.setAttribute("aria-label", (style === "root" ? "Subject " : "Counterparty ") + address);
      n.style.left = x + "%";
      n.style.top = y + "%";
      const lbl = element("b", address.slice(0, 4) + "…" + address.slice(-4));
      lbl.setAttribute("translate", "no");
      n.append(element("span"), lbl);
      layer.append(n);
    }
    addNode(state.address, 50, 50, "root", () => { detail = "timeline"; render(); });
    list.forEach(([addr, rr], i) => {
      const theta = (i / Math.max(1, list.length)) * 2 * Math.PI - Math.PI / 2;
      const x = 50 + 35 * Math.cos(theta), y = 50 + 34 * Math.sin(theta);
      addNode(addr, x, y, addr === selected?.peer ? "chosen" : "", () => select(rr[0]));
      mapPoints.push({ x, y, chosen: addr === selected?.peer, bidirectional: rr.some(r => r.incoming) && rr.some(r => !r.incoming), incoming: rr[0].incoming });
    });
    drawMapLines();
  }

  function drawMapLines() {
    const layer = el("map-nodes");
    if (!layer) return;
    const w = layer.clientWidth, h = layer.clientHeight;
    if (!w || !h) return;
    const canvas = el("map-lines");
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const palette = getComputedStyle(document.documentElement);
    const selectedLine = palette.getPropertyValue("--accent").trim() || "#10b981";
    const line = palette.getPropertyValue("--line-strong").trim() || "#314560";
    ctx.scale(ratio, ratio);
    for (const p of mapPoints) {
      const x = p.x * w / 100, y = p.y * h / 100, cx = w / 2, cy = h / 2;
      ctx.strokeStyle = p.chosen ? selectedLine : line;
      ctx.fillStyle = ctx.strokeStyle;
      ctx.lineWidth = p.chosen ? 2 : 1.1;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(x, y); ctx.stroke();
      for (const inc of p.bidirectional ? [false, true] : [p.incoming]) {
        const angle = Math.atan2(y - cy, x - cx) + (inc ? Math.PI : 0);
        const frac = inc ? 0.39 : 0.61, ax = cx + (x - cx) * frac, ay = cy + (y - cy) * frac;
        ctx.beginPath(); ctx.moveTo(ax, ay);
        ctx.lineTo(ax - 7 * Math.cos(angle - 0.52), ay - 7 * Math.sin(angle - 0.52));
        ctx.lineTo(ax - 7 * Math.cos(angle + 0.52), ay - 7 * Math.sin(angle + 0.52));
        ctx.closePath(); ctx.fill();
      }
    }
  }

  /* ---------- Kamino Positions ---------- */
  async function fetchPositions(state) {
    if (!localServer || state.positionBusy) return;
    state.positionBusy = true;
    state.positionError = "";
    render();
    try {
      state.positions = await query("/api/positions", { address: state.address });
    } catch (e) {
      state.positionError = e.message;
    } finally {
      state.positionBusy = false;
      if (state === currentWallet) render();
    }
  }

  function drawPositions(state) {
    const panel = el("desk-positions");
    panel.replaceChildren();
    const head = element("div", undefined, "panel-head");
    const left = element("div");
    left.append(element("h2", "Kamino Lending & Liquidity Positions"), element("p", "Reported obligations, leveraged vaults, and liquidity strategies separated from spot balances."));
    const load = btn(state.positionBusy ? "Reading Kamino…" : state.positions ? "Refresh" : "Check Kamino", () => fetchPositions(state), "btn primary compact");
    load.disabled = state.positionBusy;
    head.append(left, load);
    panel.append(head);
    if (state.positionError) panel.append(empty(state.positionError));
    if (!state.positions) {
      if (!state.positionError) panel.append(empty("Click Check Kamino to query current reported positions for this wallet."));
      return;
    }
    const snapshot = state.positions;
    const rows = [];
    for (const [name, section] of Object.entries(snapshot.sections)) {
      const status = section.errors.length ? "Partial · " + section.errors.map(e => e.code).join(", ") : section.indexed ? "Indexed" : "Unindexed";
      const asOf = section.slot == null ? "Slot unavailable" : "Slot " + integer.format(section.slot);
      if (!section.positions?.length) {
        rows.push([name, section.indexed && !section.errors.length && section.positions ? "No reported positions" : "Coverage unavailable", "—", status + " · " + asOf]);
      }
      for (const p of section.positions || []) {
        const assets = legs => (legs || []).map(v => (v.amount ?? "?") + " " + (v.symbol || short(v.mint))).join(", ") || "—";
        const value = name === "liquidity" ? assets([p.tokenA, p.tokenB].filter(Boolean)) : "Deposits: " + assets(p.deposits) + " / Borrows: " + assets(p.borrows);
        const pubkey = p.obligation || p.strategy;
        rows.push([name, pubkey ? sourceLink("https://explorer.solana.com/address/" + encodeURIComponent(pubkey), short(pubkey)) : "—", value, status + " · " + asOf]);
      }
    }
    panel.append(makeDeskTable(["Product", "Position", "Reported Assets", "Coverage"], rows));
    const footer = element("div", undefined, "desk-controls");
    footer.append(sourceLink(snapshot.source, "Kamino API source ↗"), element("span", "Snapshot " + (snapshot.timestamp || "time unavailable"), "muted small"));
    panel.append(footer);
  }

  /* ---------- Funding Connections & Lean Chronology ---------- */
  function paintFunding(data) {
    const output = el("funding-result");
    output.replaceChildren(panelTitle(
      data.edges.length + " observed inbound SOL transfers",
      `${data.seed} · ${data.scanned} history entries scanned · Depth ${data.depth}`
    ));
    const { container, body } = makeTable(["Hop", "From", "To", "Amount", "Receipt", "Pivot"]);
    for (const edge of data.edges) {
      const tr = element("tr");
      cell(tr, String(edge.hop), "mono");
      cell(tr, btn(short(edge.source), () => window.Casebook.openWallet(edge.source), "data-link"), "mono");
      cell(tr, short(edge.destination), "mono");
      cell(tr, amount(edge), "mono numeric pos");
      cell(tr, localServer
        ? btn("Trace Path " + edge.path + " ↗", () => window.Casebook.openTrace(edge.signature), "data-link")
        : sourceLink(edge.source_url, "Path " + edge.path + " ↗"));
      cell(tr, btn("Trace Earlier", () => {
        const form = el("funding-form");
        form.elements.address.value = edge.source;
        form.elements.before.value = edge.signature;
        form.elements.address.focus();
      }, "btn ghost xs"));
      body.append(tr);
    }
    if (data.edges.length) output.append(container);
    else output.append(empty("No incoming native SOL transfers found in the scanned window."));
    if (data.errors?.length) output.append(empty(data.errors.length + " provider read errors · Coverage is partial."));
    output.hidden = false;
  }

  function paintFundingTiming(data) {
    const output = el("funding-check-result");
    const labels = {
      contradicted: ["Contradicted by Lean 4", "bad", "Proposed source occurs in a later slot than the target. Impossible funding link."],
      unresolved: ["Unresolved (Chronology Permitted)", "warn", "Lean 4 verified source slot ≤ target slot; slot order alone does not prove linkage."],
      unavailable: ["Lean 4 Check Unavailable", "neutral", data.reason || "Check could not complete."],
    };
    const [title, tone, desc] = labels[data.status] || labels.unavailable;
    const head = panelTitle(title, desc, badge(data.theorem || data.status, tone));
    output.replaceChildren(head);
    const { container, body } = makeTable(["Role", "Finalized Slot", "Signature"]);
    (data.receipts || []).forEach((record, index) => {
      const tr = element("tr");
      cell(tr, index === 0 ? "Proposed source" : "Target transaction");
      cell(tr, integer.format(BigInt(record.slot)), "mono numeric");
      cell(tr, btn(short(record.signature) + " ↗", () => window.Casebook.openTrace(record.signature), "data-link"), "mono");
      body.append(tr);
    });
    output.append(container);
    output.hidden = false;
  }

  /* ---------- Wallet History Pagination & WebSocket Watch ---------- */
  async function loadPage(s, mode) {
    if (s.busy || s !== currentWallet) return;
    s.busy = true;
    if (mode !== "watch") render();
    const args = { address: s.address };
    if (mode === "older" && s.cursor) args.before = s.cursor;
    if (mode === "watch" && s.head) {
      args.until = s.head;
      if (s.gap) args.before = s.gap.before;
    }
    try {
      const page = await query("/api/wallet-history", args);
      if (s !== currentWallet || (mode === "watch" && !s.watching)) return;
      for (const rec of page.events) s.events.set(rec.signature, rec);
      if (mode === "watch" && s.head) {
        const nextHead = s.gap?.head || page.events[0]?.signature || s.head;
        if (page.next) s.gap = { before: page.next, head: nextHead };
        else { s.head = nextHead; s.gap = null; }
      } else {
        s.cursor = page.next;
        if (mode !== "older") s.head = page.events[0]?.signature ?? null;
      }
      const missing = [...s.events.values()].filter(e => e.state === "unavailable").length;
      el("investigation-status").textContent = s.events.size + " finalized mentions loaded" + (missing ? " · " + missing + " unavailable" : "")
        + " · Use Archive tab for token-account-only transfers.";
    } catch (e) {
      if (s === currentWallet) el("investigation-status").textContent = e.message;
    } finally {
      s.busy = false;
      if (s === currentWallet) render();
    }
  }

  function stopWatch() {
    const s = currentWallet;
    if (!s) return;
    s.watching = false; s.watchMessage = "";
    clearInterval(s.timer); clearTimeout(s.wake);
    if (s.socket) { s.socket.onclose = s.socket.onmessage = s.socket.onerror = null; s.socket.close(); s.socket = null; }
  }

  function startWatch() {
    if (!localServer) {
      currentWallet.watchMessage = "Start scripts/serve.py to watch live mentions.";
      render();
      return;
    }
    if (currentWallet.recorded) showWallet(currentWallet.address, false, true);
    const s = currentWallet;
    s.watching = true; s.watchMessage = "Polling finalized mentions (12s)…";
    s.timer = setInterval(() => loadPage(s, "watch"), 12000);
    try {
      const socket = new WebSocket("wss://api.mainnet-beta.solana.com");
      s.socket = socket;
      socket.onopen = () => socket.send(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "logsSubscribe", params: [{ mentions: [s.address] }, { commitment: "finalized" }] }));
      socket.onmessage = e => {
        if (s !== currentWallet || !s.watching) return;
        let msg;
        try { msg = JSON.parse(e.data); } catch { return; }
        if (msg?.id === 1 && Number.isInteger(msg.result)) { s.watchMessage = "Live WebSocket · finalized mentions"; render(); }
        if (msg?.method === "logsNotification" && !s.wake) {
          s.wake = setTimeout(() => { s.wake = null; loadPage(s, "watch"); }, 2000);
        }
      };
      socket.onclose = () => { if (s === currentWallet && s.watching) { s.watchMessage = "Polling finalized history (12s)"; render(); } };
    } catch { s.watchMessage = "Polling finalized history (12s)"; }
    render();
  }

  function pivot(address) {
    const useCapture = currentWallet.recorded && captured(address).size > 0;
    showWallet(address, useCapture);
  }

  /* ---------- Event Wiring ---------- */
  input.addEventListener("input", () => { input.removeAttribute("aria-invalid"); showStatus("#lookup-status", ""); });
  el("subject-lookup").addEventListener("submit", event => {
    event.preventDefault();
    const value = input.value.trim();
    const bytes = keyBytes(value);
    if (bytes === 32) {
      showWallet(value, !localServer && captured(value).size > 0);
    } else if (bytes === 64) {
      window.Casebook.openTrace(value);
    } else {
      input.setAttribute("aria-invalid", "true");
      showStatus("#lookup-status", "Enter a valid 32-byte Solana address or 64-byte transaction signature.");
      input.focus();
    }
  });

  if (example) el("recorded-wallet").onclick = () => showWallet(example.seed, true);
  el("previous-wallet").onclick = () => {
    const prior = historyStack.pop();
    if (prior) showWallet(prior.address, prior.recorded, true);
  };
  el("copy-subject").onclick = () => currentWallet && window.Casebook.copyText(currentWallet.address, "Copied " + short(currentWallet.address));
  el("ask-anadu-wallet").onclick = () => currentWallet && window.Casebook.askAnadu(`Analyze this Solana address, its holdings, archive coverage, and any protocol role: ${currentWallet.address}`);
  el("open-as-program").onclick = () => currentWallet && window.Casebook.openProgram(currentWallet.address);
  el("watch-wallet").onclick = () => { if (currentWallet.watching) { stopWatch(); render(); } else startWatch(); };
  el("load-portfolio").onclick = () => currentWallet && fetchPortfolio(currentWallet);
  el("read-archive").onclick = () => currentWallet && fetchArchive(currentWallet, 0, 0);
  el("index-archive").onclick = () => currentWallet && fetchArchive(currentWallet, 2, 12);

  document.querySelectorAll("[data-detail]").forEach(b => {
    b.addEventListener("click", () => {
      detail = b.dataset.detail;
      syncUrl(currentWallet);
      render();
      if (detail === "portfolio" && currentWallet && !currentWallet.portfolio && localServer) fetchPortfolio(currentWallet);
      if (detail === "archive" && currentWallet && !currentWallet.archive && localServer) fetchArchive(currentWallet, 0, 0);
      if (detail === "positions" && currentWallet && !currentWallet.positions && localServer) fetchPositions(currentWallet);
    });
  });

  el("funding-form").addEventListener("submit", async event => {
    event.preventDefault();
    const req = ++fundingRequest;
    const form = event.currentTarget;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    el("funding-result").hidden = true;
    showStatus("#funding-status", "Tracing inbound native SOL transfers on Solana mainnet…");
    try {
      const data = await query("/api/funding", Object.fromEntries(new FormData(form).entries()));
      if (req !== fundingRequest) return;
      paintFunding(data);
      showStatus("#funding-status", "Funding trace complete.");
    } catch (e) {
      if (req === fundingRequest) showStatus("#funding-status", e.message);
    } finally {
      if (req === fundingRequest) submit.disabled = false;
    }
  });

  el("captured-funding").hidden = !example;
  el("captured-funding").addEventListener("click", () => {
    ++fundingRequest;
    const form = el("funding-form");
    form.elements.address.value = example.seed;
    form.elements.before.value = example.before || "";
    form.elements.depth.value = String(example.depth);
    paintFunding(example);
    showStatus("#funding-status", "Loaded captured SOL funding trace.");
  });

  /* ---------- UTC Incident-Window Jump ---------- */
  function resetUtcWindow() {
    const box = el("wallet-utc-result");
    if (box) { box.hidden = true; box.replaceChildren(); }
    const reset = el("wallet-utc-reset");
    if (reset) reset.hidden = true;
  }

  el("wallet-utc-form")?.addEventListener("submit", async event => {
    event.preventDefault();
    const state = currentWallet;
    if (!state) return;
    const box = el("wallet-utc-result");
    const form = event.currentTarget;
    const around = String(form.elements.around_utc.value || "").trim();
    const win = form.elements.window_minutes.value || "90";
    if (!around) return;
    if (!localServer) {
      box.replaceChildren(empty("Start scripts/serve.py to scan history around a UTC time."));
      box.hidden = false;
      return;
    }
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    box.replaceChildren(empty(`Scanning finalized history within \u00b1${win} min of ${around}\u2026`));
    box.hidden = false;
    try {
      const data = await query("/api/wallet-history", { address: state.address, around_utc: around, window_minutes: win });
      if (state !== currentWallet) return;
      box.replaceChildren();
      const head = element("div", undefined, "panel-head");
      head.append(
        element("div", `${data.match_count} transaction(s) within \u00b1${data.window_minutes} min of ${data.around_utc}`, "small"),
        element("span", `${data.pages_scanned} page(s) scanned${data.reached_window ? "" : " \u00b7 window not reached, older history remains"}`, "muted xs mono"),
      );
      box.append(head);
      if (!data.matches?.length) {
        box.append(empty("No finalized transactions in this window."));
      } else {
        const { container, body } = makeTable(["Block time (UTC)", "Offset", "Slot", "Status", "Signature"]);
        for (const m of data.matches) {
          const tr = element("tr");
          const off = m.delta_seconds;
          const offTxt = (off >= 0 ? "+" : "\u2212") + (Math.abs(off) >= 60 ? Math.round(Math.abs(off) / 60) + "m" : Math.abs(off) + "s");
          cell(tr, m.block_time_utc, "mono xs");
          cell(tr, offTxt, "mono xs");
          cell(tr, m.slot != null ? integer.format(m.slot) : "\u2014", "mono numeric");
          cell(tr, badge(m.state, m.state === "ok" ? "ok" : "bad"));
          cell(tr, btn(short(m.signature) + " \u2197", () => window.Casebook.openTrace(m.signature), "data-link"), "mono");
          body.append(tr);
        }
        box.append(container);
      }
      el("wallet-utc-reset").hidden = false;
    } catch (e) {
      if (state === currentWallet) box.replaceChildren(empty(e.message));
    } finally {
      submit.disabled = false;
    }
  });

  el("wallet-utc-reset")?.addEventListener("click", () => {
    const input = el("wallet-utc-input");
    if (input) input.value = "";
    resetUtcWindow();
  });

  el("funding-check-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const submit = form.querySelector("[type=submit]");
    const params = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim()]));
    submit.disabled = true;
    el("funding-check-result").hidden = true;
    showStatus("#funding-check-status", "Fetching finalized slots and checking order in Lean 4…");
    try {
      paintFundingTiming(await query("/api/funding-timing", params));
      showStatus("#funding-check-status", "");
    } catch (e) {
      showStatus("#funding-check-status", e.message);
    } finally {
      submit.disabled = false;
    }
  });

  /* ---------- Live Solana & Ethereum Explorer Pulse ---------- */
  let pulseLoaded = false;

  const COIN_SVGS = {
    SOL: `<svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="cb-sol-g" x1="2" y1="21" x2="22" y2="3" gradientUnits="userSpaceOnUse"><stop stop-color="#9945FF"/><stop offset="1" stop-color="#14F195"/></linearGradient></defs><path d="M5.2 16.3a.8.8 0 01.57-.24h13.8a.4.4 0 01.28.68l-2.75 2.75a.8.8 0 01-.57.24H2.73a.4.4 0 01-.28-.68l2.75-2.75zm0-11.8a.8.8 0 01.57-.24h13.8a.4.4 0 01.28.68L17.1 7.7a.8.8 0 01-.57.24H2.73a.4.4 0 01-.28-.68L5.2 4.5zm13.9 5.88a.8.8 0 00-.57-.24H4.73a.4.4 0 00-.28.68l2.75 2.75a.8.8 0 00.57.24h13.8a.4.4 0 00.28-.68l-2.75-2.75z" fill="url(#cb-sol-g)"/></svg>`,
    ETH: `<svg viewBox="0 0 24 24" fill="none"><path d="M12 2.5L6.2 12.15 12 15.6l5.8-3.45L12 2.5z" fill="#8EA8FF"/><path d="M12 2.5v13.1l5.8-3.45L12 2.5z" fill="#627EEA"/><path d="M12 16.85L6.2 13.4 12 21.5l5.8-8.1-5.8 3.45z" fill="#8EA8FF"/><path d="M12 16.85V21.5l5.8-8.1-5.8 3.45z" fill="#627EEA"/></svg>`,
    BTC: `<svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="12" r="10.5" fill="#F7931A"/><path d="M15.4 10.6c.24-1.6-1-2.46-2.66-3.04l.54-2.18-1.33-.33-.53 2.12c-.35-.09-.71-.17-1.06-.25l.53-2.13-1.33-.33-.54 2.18c-.29-.07-.57-.13-.85-.2l-1.84-.46-.35 1.42s.98.22.96.24c.54.13.63.49.62.77l-.62 2.48c.04.01.08.02.14.04l-.14-.03-.87 3.48c-.07.16-.23.41-.61.32.01.02-.96-.24-.96-.24l-.66 1.52 1.73.43c.32.08.64.17.95.25l-.55 2.2 1.33.33.54-2.18c.36.1.72.19 1.06.28l-.54 2.16 1.33.33.55-2.2c2.27.43 3.98.26 4.7-1.8.58-1.66-.03-2.61-1.22-3.23.87-.2 1.52-.77 1.7-1.95zm-3.04 4.26c-.41 1.66-3.2.76-4.1.54l.73-2.94c.9.22 3.8.67 3.37 2.4zm.41-4.29c-.38 1.51-2.7.74-3.45.55l.66-2.67c.75.19 3.18.54 2.79 2.12z" fill="#fff"/></svg>`,
  };

  let coinSvgSeq = 0;

  function makeCoinIcon(sym, small = false) {
    const span = element("span", undefined, "coin-icon" + (small ? " sm" : ""));
    span.setAttribute("aria-hidden", "true");
    let svg = COIN_SVGS[sym] || "";
    if (svg.includes("cb-sol-g")) {
      const uid = `cb-sol-g-${++coinSvgSeq}`;
      svg = svg.replaceAll("cb-sol-g", uid);
    }
    span.innerHTML = svg;
    return span;
  }

  function paintNetworkPulse(data) {
    const meta = el("pulse-meta");
    const mktStrip = el("pulse-market-strip");
    const solCard = el("pulse-solana-card");
    const ethCard = el("pulse-ethereum-card");
    if (!mktStrip || !solCard || !ethCard) return;

    const prices = data.prices || {};
    if (meta) {
      meta.textContent = `Live mainnet telemetry · Prices via ${prices.provider || "Public"} · Click any transaction to inspect`;
    }

    // Update the Home Landing Live Telemetry Strip (3 unified chain cards, zero duplication)
    const homeStrip = el("home-live-strip");
    if (homeStrip) {
      homeStrip.replaceChildren();
      const sol0 = data.solana || {};
      const eth0 = data.ethereum || {};
      const cards = [
        {
          sym: "SOL",
          name: "Solana",
          price: prices.SOL,
          metric: sol0.slot != null ? `Slot ${integer.format(sol0.slot)}` : "Mainnet RPC",
          sub: sol0.tps != null ? `${integer.format(Math.round(sol0.tps))} TPS` : "Finalized",
          tone: "sol",
        },
        {
          sym: "ETH",
          name: "Ethereum",
          price: prices.ETH,
          metric: eth0.block_number != null ? `Block #${integer.format(eth0.block_number)}` : "Mainnet RPC",
          sub: eth0.base_fee_gwei != null ? `${eth0.base_fee_gwei} gwei` : "Head block",
          tone: "eth",
        },
        {
          sym: "BTC",
          name: "Bitcoin",
          price: prices.BTC,
          metric: "Mainnet UTXO",
          sub: "Mempool live",
          tone: "btc",
        },
      ];
      for (const item of cards) {
        const tile = element("button", undefined, `home-ticker-card ticker-${item.tone}`);
        tile.type = "button";
        const top = element("div", undefined, "home-ticker-top");
        const left = element("div", undefined, "pulse-price-left");
        left.append(makeCoinIcon(item.sym, true), element("span", `${item.name} (${item.sym})`, "kpi-label"));
        const ch = item.price?.change_24h;
        top.append(left, ch != null ? badge(`${ch >= 0 ? "+" : ""}${Number(ch).toFixed(2)}%`, ch >= 0 ? "ok" : "bad") : badge("24h —", "neutral"));

        const mid = element("div", undefined, "home-ticker-mid");
        mid.append(element("strong", item.price?.usd != null ? fmtUsd(item.price.usd) : "—", "home-ticker-val mono"));

        const foot = element("div", undefined, "home-ticker-foot mono");
        const liveDot = element("span", undefined, "ticker-live-dot");
        liveDot.setAttribute("aria-hidden", "true");
        const chainStat = element("span", item.metric, "ticker-chain-stat");
        const chainSub = element("span", item.sub, "ticker-chain-sub");
        foot.append(liveDot, chainStat, chainSub);

        const wave = element("div", undefined, "ticker-wave");
        wave.setAttribute("aria-hidden", "true");
        wave.append(element("i"));

        tile.append(top, mid, foot, wave);
        tile.addEventListener("click", () => selectView("explorer"));
        homeStrip.append(tile);
      }
    }

    mktStrip.replaceChildren();
    for (const [sym, label] of [["SOL", "Solana"], ["ETH", "Ethereum"], ["BTC", "Bitcoin"]]) {
      const p = prices[sym];
      const card = element("div", undefined, "pulse-price-card");
      const top = element("div", undefined, "pulse-price-top");
      const left = element("div", undefined, "pulse-price-left");
      left.append(makeCoinIcon(sym), element("span", `${label} (${sym})`, "kpi-label"));
      const ch = p?.change_24h;
      const chBadge = ch != null
        ? badge(`${ch >= 0 ? "+" : ""}${Number(ch).toFixed(2)}%`, ch >= 0 ? "ok" : "bad")
        : badge("24h —", "neutral");
      top.append(left, chBadge);
      const val = element("strong", p?.usd != null ? fmtUsd(p.usd) : "—", "kpi-value mono pulse-price-val");
      card.append(top, val);
      mktStrip.append(card);
    }

    // Solana Live Block Card
    solCard.replaceChildren();
    const sol = data.solana || {};
    const solHead = element("div", undefined, "pulse-chain-head");
    const solTitle = element("div", undefined, "pulse-chain-title");
    const solText = element("div");
    solText.append(
      element("h3", "Solana Mainnet"),
      element("p", sol.block_time ? `Latest finalized block · ${fmtTime(sol.block_time)}` : "Latest finalized slot", "muted xs"),
    );
    solTitle.append(makeCoinIcon("SOL", true), solText);
    const solActions = element("div", undefined, "head-actions");
    solActions.append(badge(sol.status === "live" ? "Finalized · Live" : "Unavailable", sol.status === "live" ? "ok" : "warn"));
    if (sol.explorer_block) solActions.append(sourceLink(sol.explorer_block, "Block ↗"));
    solHead.append(solTitle, solActions);
    solCard.append(solHead);

    const solStats = element("div", undefined, "pulse-stat-row");
    const addStat = (wrap, lbl, val) => {
      const d = element("div", undefined, "pulse-stat");
      d.append(element("span", lbl), element("strong", val));
      wrap.append(d);
    };
    addStat(solStats, "Current Slot", sol.slot != null ? integer.format(sol.slot) : "—");
    addStat(solStats, "Live TPS", sol.tps != null ? integer.format(Math.round(sol.tps)) : "—");
    addStat(solStats, `Epoch ${sol.epoch ?? "—"}`, sol.epoch_progress_pct != null ? `${sol.epoch_progress_pct}%` : "—");
    solCard.append(solStats);

    const solList = element("div", undefined, "pulse-tx-list");
    const solTxs = sol.recent_transactions || [];
    if (solTxs.length) {
      for (const tx of solTxs) {
        const row = element("div", undefined, "pulse-tx-row");
        const btn = monoNode("button", short(tx.signature), "data-link");
        btn.type = "button";
        btn.addEventListener("click", () => window.Casebook.openTrace(tx.signature));
        const right = element("div", undefined, "head-actions");
        const traceBtn = element("button", "Trace CPI", "btn ghost xs");
        traceBtn.type = "button";
        traceBtn.setAttribute("data-tip", "Decode nested Solana CPI calls & Lean 4 balance check");
        traceBtn.addEventListener("click", () => window.Casebook.openTrace(tx.signature));
        right.append(element("span", `Slot ${integer.format(tx.slot)}`, "mono xs muted"), traceBtn);
        row.append(btn, right);
        solList.append(row);
      }
    } else {
      solList.append(element("p", sol.error || "No live Solana transactions returned yet.", "desk-note"));
    }
    solCard.append(solList);

    // Ethereum Live Block Card
    ethCard.replaceChildren();
    const eth = data.ethereum || {};
    const ethHead = element("div", undefined, "pulse-chain-head");
    const ethTitle = element("div", undefined, "pulse-chain-title");
    const ethText = element("div");
    ethText.append(
      element("h3", "Ethereum Mainnet"),
      element("p", eth.block_time ? `Latest block · ${fmtTime(eth.block_time)}` : "Latest head block", "muted xs"),
    );
    ethTitle.append(makeCoinIcon("ETH", true), ethText);
    const ethActions = element("div", undefined, "head-actions");
    ethActions.append(badge(eth.status === "live" ? "Head · Live" : "Unavailable", eth.status === "live" ? "ok" : "warn"));
    if (eth.explorer_block) ethActions.append(sourceLink(eth.explorer_block, "Block ↗"));
    ethHead.append(ethTitle, ethActions);
    ethCard.append(ethHead);

    const ethStats = element("div", undefined, "pulse-stat-row");
    addStat(ethStats, "Latest Block", eth.block_number != null ? integer.format(eth.block_number) : "—");
    addStat(ethStats, "Base Fee", eth.base_fee_gwei != null ? `${eth.base_fee_gwei} gwei` : "—");
    addStat(ethStats, "Block Txs", eth.tx_count != null ? `${integer.format(eth.tx_count)} (${eth.gas_used_pct ?? 0}% gas)` : "—");
    ethCard.append(ethStats);

    const ethList = element("div", undefined, "pulse-tx-list");
    const ethTxs = eth.recent_transactions || [];
    if (ethTxs.length) {
      for (const tx of ethTxs) {
        const row = element("div", undefined, "pulse-tx-row");
        const btn = monoNode("button", short(tx.hash), "data-link");
        btn.type = "button";
        btn.addEventListener("click", () => window.Casebook.openMultichain(tx.hash, "ethereum"));
        const right = element("div", undefined, "head-actions");
        const decBtn = element("button", "Decode Tx", "btn ghost xs");
        decBtn.type = "button";
        decBtn.setAttribute("data-tip", "Decode Ethereum ERC-20 transfers, approvals & gas");
        decBtn.addEventListener("click", () => window.Casebook.openMultichain(tx.hash, "ethereum"));
        right.append(element("span", `Block #${integer.format(tx.block)}`, "mono xs muted"), decBtn);
        row.append(btn, right);
        ethList.append(row);
      }
    } else {
      ethList.append(element("p", eth.error || "No live Ethereum transactions returned yet.", "desk-note"));
    }
    ethCard.append(ethList);
  }

  function makeBrandLoader(labelText = "Loading mainnet…") {
    const box = element("div", undefined, "cb-loader-stage");
    box.innerHTML = `<svg class="cb-loader-mark" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path class="cb-bar cb-bar-1" d="M5 10l22-4.8v4L5 14z"/>
      <path class="cb-bar cb-bar-2" d="M5 17.2l17-3.7v4L5 21.2z"/>
      <path class="cb-bar cb-bar-3" d="M5 24.4l12-2.6v4L5 28.4z"/>
    </svg>`;
    box.append(element("span", labelText, "mono xs muted"));
    return box;
  }

  function paintPulseSkeleton() {
    const mktStrip = el("pulse-market-strip");
    const solCard = el("pulse-solana-card");
    const ethCard = el("pulse-ethereum-card");
    if (mktStrip && !mktStrip.childNodes.length) {
      for (let i = 0; i < 3; i++) {
        const c = element("div", undefined, "pulse-price-card");
        const b = element("div", undefined, "skel-bar");
        b.style.width = "100%"; b.style.height = "26px";
        c.append(b);
        mktStrip.append(c);
      }
    }
    for (const [card, lbl] of [[solCard, "Syncing Solana slot…"], [ethCard, "Syncing Ethereum head…"]]) {
      if (card && !card.childNodes.length) {
        card.append(makeBrandLoader(lbl));
      }
    }
  }

  async function loadNetworkPulse(force = false) {
    if (!localServer) {
      const meta = el("pulse-meta");
      if (meta) meta.textContent = "Start scripts/serve.py locally to stream live Solana & Ethereum blocks.";
      return;
    }
    if (!pulseLoaded) paintPulseSkeleton();
    const btn = el("pulse-refresh-btn");
    if (btn) btn.disabled = true;
    try {
      const data = await query("/api/network/pulse", force ? { refresh: "1" } : {});
      paintNetworkPulse(data);
      pulseLoaded = true;
    } catch (err) {
      const meta = el("pulse-meta");
      if (meta) meta.textContent = "Live pulse error: " + err.message;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // Silently pre-warm Live Blocks right after startup so clicking Inspect is 0ms instant!
  if (localServer) setTimeout(() => { if (!pulseLoaded) loadNetworkPulse(false); }, 300);

  el("pulse-refresh-btn")?.addEventListener("click", () => loadNetworkPulse(true));
  el("back-to-pulse")?.addEventListener("click", () => {
    stopWatch();
    currentWallet = null;
    el("wallet-workspace").hidden = true;
    const mcRes = el("mc-result");
    if (mcRes) mcRes.hidden = true;
    const pulseBoard = el("network-pulse-board");
    if (pulseBoard) pulseBoard.hidden = false;
    loadNetworkPulse(false);
  });

  new ResizeObserver(drawMapLines).observe(el("wallet-map"));
  window.addEventListener("casebook:tz", () => render());
  window.addEventListener("pagehide", stopWatch);

  window.Casebook.onRoute(route => {
    const inWallets = route.view === "explorer" && (!route.params.get("section") || route.params.get("section") === "wallets");
    if (!inWallets) {
      stopWatch();
      return;
    }
    const addr = route.params.get("address");
    const tab = route.params.get("tab") || "timeline";
    if (addr && keyBytes(addr) === 32) {
      if (!currentWallet || currentWallet.address !== addr) {
        showWallet(addr, !localServer && captured(addr).size > 0, false, tab);
      } else if (tab !== detail) {
        detail = tab;
        render();
      }
    } else if (!currentWallet) {
      el("wallet-workspace").hidden = true;
      const pulseBoard = el("network-pulse-board");
      if (pulseBoard) pulseBoard.hidden = false;
      if (!pulseLoaded) loadNetworkPulse(false);
    } else if (currentWallet && tab !== detail) {
      detail = tab;
      render();
    }
  });
})();
