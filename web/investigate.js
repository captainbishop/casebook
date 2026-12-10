"use strict";

(() => {
  const example = window.CASEBOOK_FUNDING_EXAMPLE;
  const el = id => document.getElementById(id);
  const input = el("subject-input");
  const history = [];
  let currentWallet;
  let detail = "timeline";
  let mapPoints = [];
  const empty = text => element("p", text, "desk-note");

  function button(text, run, style = "quiet-button") {
    const control = element("button", text, style);
    control.type = "button";
    control.addEventListener("click", run);
    return control;
  }

  function captured(address) {
    const events = new Map();
    for (const tx of example?.edges || []) {
      if (tx.source !== address && tx.destination !== address) continue;
      if (!events.has(tx.signature)) events.set(tx.signature, {signature: tx.signature, slot: tx.slot,
        time: tx.time, source: tx.source_url, state: "captured", transfers: []});
      events.get(tx.signature).transfers.push(tx);
    }
    return events;
  }

  function showWallet(address, recorded, previous = false) {
    if (currentWallet) {
      stopWatch();
      if (!previous && currentWallet.address !== address) history.push({address: currentWallet.address, recorded: currentWallet.recorded});
    }
    currentWallet = {address, recorded, events: recorded ? captured(address) : new Map(), cursor: null,
      head: null, gap: null, busy: false, watching: false, selected: null, positions: null, positionBusy: false};
    detail = "timeline";
    const showingExample = recorded && address === example?.seed;
    input.value = showingExample ? "" : address;
    input.removeAttribute("aria-invalid");
    showStatus("#lookup-status", "");
    el("recorded-wallet").hidden = !example || showingExample;
    el("wallet-workspace").hidden = false;
    el("desk-timeline").replaceChildren();
    el("subject-name").textContent = short(address);
    el("subject-full").textContent = address;
    const icon = el("identicon");
    icon.replaceChildren();
    for (let i = 0; i < 25; i++) {
      const index = Math.floor(i / 5) * 3 + Math.min(i % 5, 4 - i % 5);
      icon.append(element("i", undefined, address.charCodeAt(index % address.length) % 2 ? "on" : ""));
    }
    el("investigation-status").textContent = recorded
      ? "Recorded SOL transfer sample · Captured " + (example?.captured_at || "").slice(0, 10).replaceAll("-", "‑")
      : "Checking finalized transactions that mention this address…";
    if (recorded) render();
    else loadPage(currentWallet, "initial");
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
        rows.push({id: rec.signature + "/t/" + t.path, rec, path: t.path, transfer: t, peer, endpointKind,
          title: t.operation || (self ? "Transfer between own accounts" : incoming ? "Received" : "Sent"), incoming});
      }
      for (const a of rec.actions || []) rows.push({id: rec.signature + "/a/" + a.path, rec, path: a.path,
        title: a.label, action: a});
      if (rows.length === before) rows.push({id: rec.signature, rec, title: rec.state === "failed" || rec.success === false
        ? "Failed transaction" : rec.state === "unavailable" ? "Receipt unavailable" : "Address mentioned"});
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
    const stacked = matchMedia("(max-width: 760px)").matches;
    const selection = detail === "timeline" && !stacked
      ? el("desk-timeline").querySelector('[aria-pressed="true"]')
      : el("receipt-pane-title");
    selection?.focus({preventScroll: !stacked});
  }

  function render() {
    const state = currentWallet;
    if (!state) return;
    const rows = activity(state);
    const selected = rows.find(r => r.id === state.selected) || rows[0];
    if (selected) state.selected = selected.id;
    const peers = new Map();
    for (const row of rows) if (row.peer) {
      if (!peers.has(row.peer)) peers.set(row.peer, []);
      peers.get(row.peer).push(row);
    }
    el("previous-wallet").hidden = !history.length;
    el("watch-wallet").textContent = state.watching ? "Stop watching" : "Watch address";
    showStatus("#watch-status", state.watchMessage || "");
    document.querySelectorAll("[data-detail]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.detail === detail)));
    for (const key of ["timeline", "positions", "peers"]) el("desk-" + key).hidden = key !== detail;
    drawReceipt(selected, peers);
    if (detail === "timeline") drawTimeline(state, rows);
    if (detail === "positions") drawPositions(state);
    if (detail === "peers" && !el("investigate").hidden) drawCounterparties(state, peers, selected);
  }

  function drawTimeline(state, rows) {
    const panel = el("desk-timeline");
    const previousTable = panel.querySelector(".desk-table");
    const scrollTop = previousTable?.scrollTop ?? 0;
    const focusedRow = panel.contains(document.activeElement) ? document.activeElement.dataset.receiptRow : undefined;
    panel.replaceChildren();
    if (rows.length) {
      const table = makeTable(["Action", "Amount", "Counterparty / protocol", "Slot"], rows.map(row => {
        const peer = row.peer ? short(row.peer) : row.action?.venue || "—";
        const slot = integer.format(row.rec.slot);
        const action = button(row.title, () => select(row), "receipt-select");
        action.dataset.receiptRow = row.id;
        action.setAttribute("aria-pressed", String(row.id === state.selected));
        action.setAttribute("aria-controls", "desk-receipt");
        action.setAttribute("aria-label", "Inspect " + row.title + " · " + qty(row.transfer) + " · " + peer + " · Slot " + slot);
        return [action, qty(row.transfer), peer, slot];
      }), rows.findIndex(row => row.id === state.selected));
      panel.append(table);
      table.scrollTop = scrollTop;
      if (focusedRow) table.querySelector(`[data-receipt-row="${CSS.escape(focusedRow)}"]`)?.focus({preventScroll: true});
    } else panel.append(empty(state.busy ? "Reading address history…" : "No activity in the loaded records."));
    if (state.cursor) {
      const older = button(state.busy ? "Reading address history…" : "Load older transactions", () => loadPage(state, "older"));
      older.disabled = state.busy;
      const controls = element("div", undefined, "desk-controls"); controls.append(older); panel.append(controls);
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
    el("peer-rows").replaceChildren(peerList.length ? makeTable(["Counterparty", "Address role", "Transfers", "Investigate"], peerList.map(([addr, rr]) => [
      button(short(addr), () => select(rr[0]), "receipt-select"), rr[0].endpointKind, rr.length,
      button("Open address", () => pivot(addr))])) : empty("No direct transfer counterparty in the loaded records."));
  }

  function makeTable(headers, rows, selected = -1) {
    const container = element("div", undefined, "desk-table");
    const table = element("table");
    const head = table.createTHead().insertRow();
    for (const h of headers) { const th = element("th", h); th.scope = "col"; head.append(th); }
    const body = table.createTBody();
    rows.forEach((values, i) => { const tr = body.insertRow(); if (i === selected) tr.className = "selected"; for (const v of values) cell(tr, v); });
    container.append(table);
    return container;
  }

  function drawMap(state, peers, selected) {
    const layer = el("map-nodes");
    layer.replaceChildren();
    const list = peers.slice(0, 8);
    if (selected?.peer && !list.some(([addr]) => addr === selected.peer)) list[list.length - 1] = peers.find(([addr]) => addr === selected.peer);
    el("map-range").textContent = peers.length > list.length ? list.length + " of " + peers.length + " shown" : "";
    mapPoints = [];
    function addNode(address, x, y, style, onClick) {
      const n = button("", onClick, "w-node " + style);
      n.title = address;
      n.setAttribute("aria-label", (style === "root" ? "View activity for " : "Inspect a transfer involving ") + address);
      n.style.left = x + "%"; n.style.top = y + "%";
      n.append(element("span"), element("b", address.slice(0, 4) + "…" + address.slice(-4)));
      layer.append(n);
    }
    addNode(state.address, 50, 50, "root", () => {
      const tab = document.querySelector('[data-detail="timeline"]');
      tab.click();
      tab.focus();
    });
    list.forEach(([addr, rr], i) => {
      const theta = (i / Math.max(1, list.length)) * 2 * Math.PI - Math.PI / 2;
      const x = 50 + 35 * Math.cos(theta), y = 50 + 34 * Math.sin(theta);
      addNode(addr, x, y, addr === selected?.peer ? "chosen" : "", () => select(rr[0]));
      mapPoints.push({x, y, chosen: addr === selected?.peer, bidirectional: rr.some(r => r.incoming) && rr.some(r => !r.incoming), incoming: rr[0].incoming});
    });
    drawMapLines();
  }

  function drawMapLines() {
    const layer = el("map-nodes"), w = layer.clientWidth, h = layer.clientHeight;
    if (!w || !h) return;
    const canvas = el("map-lines");
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio);
    const ctx = canvas.getContext("2d"); if (!ctx) return;
    const palette = getComputedStyle(layer);
    const selectedLine = palette.getPropertyValue("--mint");
    const line = palette.getPropertyValue("--field-border");
    ctx.scale(ratio, ratio);
    for (const p of mapPoints) {
      const x = p.x * w / 100, y = p.y * h / 100, cx = w / 2, cy = h / 2;
      ctx.strokeStyle = p.chosen ? selectedLine : line; ctx.fillStyle = ctx.strokeStyle; ctx.lineWidth = p.chosen ? 2 : 1;
      ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(x, y); ctx.stroke();
      for (const inc of p.bidirectional ? [false, true] : [p.incoming]) {
        const angle = Math.atan2(y - cy, x - cx) + (inc ? Math.PI : 0);
        const frac = inc ? .39 : .61, ax = cx + (x - cx) * frac, ay = cy + (y - cy) * frac;
        ctx.beginPath(); ctx.moveTo(ax, ay);
        ctx.lineTo(ax - 7 * Math.cos(angle - .52), ay - 7 * Math.sin(angle - .52));
        ctx.lineTo(ax - 7 * Math.cos(angle + .52), ay - 7 * Math.sin(angle + .52));
        ctx.closePath(); ctx.fill();
      }
    }
  }

  function pivot(address) {
    const useCapture = currentWallet.recorded && captured(address).size > 0;
    showWallet(address, useCapture);
  }

  function drawReceipt(row, peers) {
    const box = el("desk-receipt"); box.replaceChildren();
    if (!row) { box.append(empty("Select an activity row to inspect its receipt.")); return; }
    box.append(element("h3", row.title + (row.transfer ? " " + qty(row.transfer) : "")));
    const facts = element("dl", undefined, "receipt-facts");
    function fact(name, value) { facts.append(element("dt", name), element("dd", value)); }
    fact("Slot", row.rec.slot.toLocaleString("en-US")); fact("Time", fmtTime(row.rec.time));
    if (row.path !== undefined) fact("Instruction", row.path);
    if (row.peer) { fact(row.endpointKind, short(row.peer)); fact("Transfers with this address", peers.get(row.peer).length); }
    if (row.action) { fact("Program", row.action.venue); fact("Instruction name", row.action.instruction); }
    if (row.rec.reason) fact("Provider", row.rec.reason);
    box.append(facts);
    if (row.action) box.append(empty("The program executed this instruction. Wallet authority requires its own account-role evidence."));
    if (row.transfer?.withheld_fee != null) box.append(empty("This instruction includes a withheld token fee. The amount shown is gross."));
    const links = element("div", undefined, "desk-actions");
    links.append(sourceLink(row.rec.source, "Open in Solana Explorer ↗"));
    if (localServer) links.append(button("Inspect receipt", () => inspect(row.rec.signature)));
    if (row.peer) links.append(button("Open counterparty", () => pivot(row.peer)));
    box.append(links);
  }

  function drawPositions(state) {
    const panel = el("desk-positions"); panel.replaceChildren();
    const controls = element("div", undefined, "desk-controls");
    const load = button(state.positionBusy ? "Reading Kamino…" : state.positions ? "Refresh positions" : "Check Kamino positions", async () => {
      state.positionBusy = true; state.positionError = ""; render();
      try { state.positions = await query("/api/positions", {address: state.address}); }
      catch (e) { state.positionError = e.message; }
      finally { state.positionBusy = false; if (state === currentWallet) render(); }
    });
    load.disabled = state.positionBusy;
    controls.append(load, element("span", "Kamino lending, leveraged obligations and liquidity strategies", "desk-note")); panel.append(controls);
    if (state.positionError) panel.append(empty(state.positionError));
    if (!state.positions) return;
    const snapshot = state.positions;
    const rows = [];
    for (const [name, section] of Object.entries(snapshot.sections)) {
      const status = section.errors.length ? "Partial · " + section.errors.map(e => e.code).join(", ") : section.indexed ? "Indexed" : "Unindexed";
      const asOf = section.slot == null ? "Slot unavailable" : "Slot " + section.slot.toLocaleString("en-US");
      if (!section.positions?.length) rows.push([name, section.indexed && !section.errors.length && section.positions ? "No reported positions" : "Coverage unavailable", "—", status + " · " + asOf]);
      for (const p of section.positions || []) {
        const assets = legs => (legs || []).map(v => (v.amount ?? "?") + " " + (v.symbol || short(v.mint))).join(", ") || "—";
        const value = name === "liquidity" ? assets([p.tokenA, p.tokenB].filter(Boolean)) : "Deposits: " + assets(p.deposits) + " / Borrows: " + assets(p.borrows);
        const pubkey = p.obligation || p.strategy;
        rows.push([name, pubkey ? sourceLink("https://explorer.solana.com/address/" + encodeURIComponent(pubkey), short(pubkey)) : "—", value, status + " · " + asOf]);
      }
    }
    panel.append(makeTable(["Product", "Position", "Reported assets", "Coverage"], rows));
    const source = element("div", undefined, "desk-controls");
    source.append(sourceLink(snapshot.source, "Kamino source ↗"), element("span", "Snapshot " + (snapshot.timestamp || "time unavailable"), "desk-note")); panel.append(source);
  }

  async function loadPage(s, mode) {
    if (s.busy || s !== currentWallet) return;
    s.busy = true;
    if (mode !== "watch") render();
    const args = {address: s.address};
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
        if (page.next) s.gap = {before: page.next, head: nextHead};
        else { s.head = nextHead; s.gap = null; }
      } else {
        s.cursor = page.next;
        if (mode !== "older") s.head = page.events[0]?.signature ?? null;
      }
      const missing = [...s.events.values()].filter(e => e.state === "unavailable").length;
      el("investigation-status").textContent = s.events.size + " finalized address mentions loaded" + (missing ? " · " + missing + " receipts unavailable" : "")
        + (s.gap ? " · Catching up on intervening transactions." : ". Token-account-only activity can fall outside this address history.");
    } catch (e) { if (s === currentWallet) el("investigation-status").textContent = e.message; }
    finally { s.busy = false; if (s === currentWallet) render(); }
  }

  function stopWatch() {
    const s = currentWallet; if (!s) return;
    s.watching = false; s.watchMessage = "";
    clearInterval(s.timer); clearTimeout(s.wake);
    if (s.socket) { s.socket.onclose = s.socket.onmessage = s.socket.onerror = null; s.socket.close(); s.socket = null; }
  }

  function startWatch() {
    if (!localServer) {
      currentWallet.watchMessage = "Start the local Casebook server to watch this wallet.";
      render();
      return;
    }
    if (currentWallet.recorded) showWallet(currentWallet.address, false, true);
    const s = currentWallet;
    s.watching = true; s.watchMessage = "Checking finalized history every 12 seconds.";
    s.timer = setInterval(() => loadPage(s, "watch"), 12000);
    try {
      const socket = new WebSocket("wss://api.mainnet-beta.solana.com"); s.socket = socket;
      socket.onopen = () => socket.send(JSON.stringify({jsonrpc:"2.0", id:1, method:"logsSubscribe", params:[{mentions:[s.address]}, {commitment:"finalized"}]}));
      socket.onmessage = e => {
        if (s !== currentWallet || !s.watching) return;
        let msg;
        try { msg = JSON.parse(e.data); } catch { return; }
        if (!msg) return;
        if (msg.id === 1 && Number.isInteger(msg.result)) { s.watchMessage = "Subscribed · finalized address mentions"; render(); }
        if (msg.method === "logsNotification" && !s.wake) {
          s.wake = setTimeout(() => { s.wake = null; loadPage(s, "watch"); }, 2000);
        }
      };
      socket.onclose = () => { if (s === currentWallet && s.watching) { s.watchMessage = "Polling finalized history every 12 seconds."; render(); } };
    } catch { s.watchMessage = "Polling finalized history every 12 seconds."; }
    render();
  }

  function keyBytes(value) {
    if (!/^[1-9A-HJ-NP-Za-km-z]{32,88}$/.test(value)) return 0;
    const alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
    let number = 0n;
    for (const char of value) number = number * 58n + BigInt(alphabet.indexOf(char));
    const leadingZeroBytes = value.match(/^1*/)[0].length;
    return leadingZeroBytes + (number === 0n ? 0 : Math.ceil(number.toString(16).length / 2));
  }

  input.addEventListener("input", () => {
    input.removeAttribute("aria-invalid");
    showStatus("#lookup-status", "");
  });
  el("subject-lookup").addEventListener("submit", event => {
    event.preventDefault();
    const value = input.value.trim();
    const bytes = keyBytes(value);
    if (bytes === 32) {
      showWallet(value, !localServer && captured(value).size > 0);
    } else if (bytes === 64) {
      inspect(value, !localServer && value === reference?.signature);
      el("receipt-title").focus();
    } else {
      input.setAttribute("aria-invalid", "true");
      showStatus("#lookup-status", "Enter a valid Solana wallet address or transaction signature.");
      input.focus();
    }
  });
  if (example) el("recorded-wallet").onclick = () => showWallet(example.seed, true);
  el("previous-wallet").onclick = () => {
    const prior = history.pop(); if (!prior) return;
    if (prior.recorded) showWallet(prior.address, true, true);
    else showWallet(prior.address, false, true);
  };
  el("watch-wallet").onclick = () => { if (currentWallet.watching) { stopWatch(); render(); } else startWatch(); };
  document.querySelectorAll("[data-detail]").forEach(b => b.onclick = () => { detail = b.dataset.detail; render(); });
  new ResizeObserver(drawMapLines).observe(el("wallet-map"));
  window.addEventListener("hashchange", () => { if (el("investigate").hidden) stopWatch(); else render(); });
  window.addEventListener("pagehide", stopWatch);
  if (example) showWallet(example.seed, true);
})();
