"use strict";

/* Casebook Interactive Investigation Graph: 60fps pan/zoom/drag, Fit-to-View, Auto-Layout, Case Isolation & Canvas Export */
(() => {
  const el = id => document.getElementById(id);
  let activeCase = null;
  let selectedNodeId = null;
  let assetFilter = "";
  let scale = 0.9;
  let panX = 24;
  let panY = 24;
  let dragNode = null;
  let panning = false;
  let panStart = null;
  const nodeDomMap = new Map();

  function applyTransform() {
    const world = el("graph-world");
    if (world) world.style.transform = `translate(${panX}px, ${panY}px) scale(${scale})`;
    const zoomLbl = el("graph-zoom-label");
    if (zoomLbl) zoomLbl.textContent = Math.round(scale * 100) + "%";
  }

  function fitToView() {
    const stage = el("graph-stage");
    const nodes = activeCase?.graph?.nodes || [];
    if (!stage || !nodes.length) {
      scale = 1; panX = 24; panY = 24;
      applyTransform();
      return;
    }
    const rect = stage.getBoundingClientRect();
    const w = rect.width || 640;
    const h = rect.height || 420;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of nodes) {
      const nx = Number(n.x || 0), ny = Number(n.y || 0);
      if (nx < minX) minX = nx;
      if (ny < minY) minY = ny;
      if (nx + 215 > maxX) maxX = nx + 215;
      if (ny + 96 > maxY) maxY = ny + 96;
    }
    const graphW = Math.max(240, maxX - minX);
    const graphH = Math.max(120, maxY - minY);
    const pad = 44;
    scale = Math.min(1.15, Math.max(0.32, Math.min((w - pad * 2) / graphW, (h - pad * 2) / graphH)));
    panX = Math.round((w - graphW * scale) / 2 - minX * scale);
    panY = Math.round((h - graphH * scale) / 2 - minY * scale);
    applyTransform();
  }

  function autoLayout() {
    const nodes = activeCase?.graph?.nodes || [];
    const edges = activeCase?.graph?.edges || [];
    if (!nodes.length) return;
    // Breadth-first column layering from root / zero-indegree nodes
    const indeg = new Map(nodes.map(n => [n.id, 0]));
    const adj = new Map(nodes.map(n => [n.id, []]));
    for (const e of edges) {
      if (adj.has(e.source) && indeg.has(e.target)) {
        adj.get(e.source).push(e.target);
        indeg.set(e.target, (indeg.get(e.target) || 0) + 1);
      }
    }
    const col = new Map();
    const queue = [];
    for (const n of nodes) {
      if ((indeg.get(n.id) || 0) === 0 || n.category === "attacker" || n.category === "funder") {
        col.set(n.id, 0);
        queue.push(n.id);
      }
    }
    if (!queue.length && nodes[0]) {
      col.set(nodes[0].id, 0);
      queue.push(nodes[0].id);
    }
    while (queue.length) {
      const u = queue.shift();
      const cu = col.get(u) || 0;
      for (const v of adj.get(u) || []) {
        if (!col.has(v)) {
          col.set(v, Math.min(cu + 1, 6));
          queue.push(v);
        }
      }
    }
    const buckets = new Map();
    for (const n of nodes) {
      const c = col.has(n.id) ? col.get(n.id) : 1;
      if (!buckets.has(c)) buckets.set(c, []);
      buckets.get(c).push(n);
    }
    for (const [c, list] of buckets.entries()) {
      list.forEach((n, idx) => {
        n.x = 40 + c * 285;
        n.y = 40 + idx * 136;
      });
    }
    renderGraph();
    fitToView();
  }

  function renderEdgesOnly() {
    const svg = el("graph-edges");
    if (!svg || !activeCase) return;
    const nodes = activeCase.graph.nodes || [];
    const edges = activeCase.graph.edges || [];
    const nodeById = new Map(nodes.map(n => [n.id, n]));

    svg.replaceChildren();
    const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
    for (const [id, fill] of [["arrow-default", "#5a728e"], ["arrow-bridge", "#f59e0b"], ["arrow-accent", "#10b981"], ["arrow-rose", "#f43f5e"]]) {
      const m = document.createElementNS("http://www.w3.org/2000/svg", "marker");
      m.setAttribute("id", id); m.setAttribute("viewBox", "0 0 10 10");
      m.setAttribute("refX", "8"); m.setAttribute("refY", "5");
      m.setAttribute("markerWidth", "6"); m.setAttribute("markerHeight", "6");
      m.setAttribute("orient", "auto-start-reverse");
      const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
      p.setAttribute("d", "M 0 1 L 10 5 L 0 9 z"); p.setAttribute("fill", fill);
      m.append(p); defs.append(m);
    }
    svg.append(defs);

    for (const edge of edges) {
      const src = nodeById.get(edge.source);
      const dst = nodeById.get(edge.target);
      if (!src || !dst) continue;
      const sx = Number(src.x || 0), sy = Number(src.y || 0);
      const dx = Number(dst.x || 0), dy = Number(dst.y || 0);
      const rightToLeft = sx > dx + 180;
      const x1 = rightToLeft ? sx : sx + 215, y1 = sy + 44;
      const x2 = rightToLeft ? dx + 215 : dx, y2 = dy + 44;
      const mx = (x1 + x2) / 2;
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`);
      const matchesAsset = !assetFilter || edge.asset === assetFilter;
      let cls = "graph-edge-line";
      let marker = "url(#arrow-default)";
      if (edge.poisoning) { cls += " poisoning"; marker = "url(#arrow-rose)"; }
      else if (assetFilter && matchesAsset) { cls += " highlight"; marker = "url(#arrow-accent)"; }
      else if (edge.bridge) { cls += " bridge"; marker = "url(#arrow-bridge)"; }
      if (assetFilter && !matchesAsset) cls += " muted";
      path.setAttribute("class", cls);
      path.setAttribute("marker-end", marker);
      path.addEventListener("click", () => showEdgeDetail(edge));
      svg.append(path);

      const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
      text.setAttribute("x", String(mx));
      text.setAttribute("y", String((y1 + y2) / 2 - 6));
      text.setAttribute("text-anchor", "middle");
      text.setAttribute("class", "graph-edge-label");
      if (assetFilter && !matchesAsset) text.setAttribute("opacity", "0.2");
      text.textContent = (edge.label || `${edge.amount || ""} ${edge.asset || ""}`).slice(0, 38);
      svg.append(text);
    }
  }

  function renderGraph() {
    const svg = el("graph-edges");
    const nodesLayer = el("graph-nodes");
    const emptyEl = el("graph-empty-state");
    if (!svg || !nodesLayer) return;

    const nodes = activeCase?.graph?.nodes || [];
    if (emptyEl) emptyEl.hidden = nodes.length > 0;
    if (!nodes.length) {
      svg.replaceChildren();
      nodesLayer.replaceChildren();
      nodeDomMap.clear();
      return;
    }

    renderEdgesOnly();
    nodesLayer.replaceChildren();
    nodeDomMap.clear();

    for (const node of nodes) {
      const card = element("div", undefined, `graph-node cat-${node.category || "wallet"}${node.id === selectedNodeId ? " selected" : ""}`);
      card.style.left = `${node.x || 0}px`;
      card.style.top = `${node.y || 0}px`;
      const head = element("div", undefined, "graph-node-head");
      head.append(
        element("span", node.label || short(node.id), "graph-node-title"),
        badge((node.chain || "sol").slice(0, 3).toUpperCase(), node.chain === "ethereum" ? "info" : "neutral"),
      );
      const addr = element("div", short(node.id), "graph-node-addr");
      addr.title = node.id;
      const markers = element("div", undefined, "graph-node-markers");
      const m = node.markers || {};
      if (m.in_txs) markers.append(element("span", `in:${m.in_txs}`));
      if (m.out_txs) markers.append(element("span", `out:${m.out_txs}`));
      if (node.category) markers.append(element("span", node.category));
      card.append(head, addr, markers);

      card.addEventListener("pointerdown", ev => {
        ev.stopPropagation();
        selectedNodeId = node.id;
        dragNode = { node, card, startX: ev.clientX, startY: ev.clientY, origX: Number(node.x || 0), origY: Number(node.y || 0), moved: false };
        renderInspector();
        nodesLayer.querySelectorAll(".graph-node").forEach(n => n.classList.remove("selected"));
        card.classList.add("selected");
      });
      card.addEventListener("dblclick", ev => {
        ev.stopPropagation();
        smartExpand(node.id, node.chain || "solana", "both", 0);
      });
      nodeDomMap.set(node.id, card);
      nodesLayer.append(card);
    }
    applyTransform();
  }

  function showEdgeDetail(edge) {
    const box = el("graph-inspector");
    if (!box) return;
    box.replaceChildren();
    const head = element("div", undefined, "head-actions");
    head.append(
      element("strong", "Flow Edge", "small"),
      badge(edge.poisoning ? "Address Poisoning" : (edge.bridge ? "Cross-Chain Bridge" : (edge.chain || "solana").toUpperCase()),
            edge.poisoning ? "bad" : (edge.bridge ? "warn" : "info")),
    );
    box.append(
      head,
      element("p", edge.label || `${edge.amount} ${edge.asset}`, "small"),
      element("p", `${short(edge.source)} → ${short(edge.target)}`, "mono xs muted"),
    );
    if (edge.signatures?.length) {
      const strip = element("div", undefined, "head-actions");
      strip.style.marginTop = "6px";
      for (const sig of edge.signatures.slice(0, 5)) {
        const b = element("button", short(sig) + " ↗", "btn ghost xs mono");
        b.type = "button";
        b.addEventListener("click", () => {
          if (sig.startsWith("0x")) window.Casebook.openMultichain(sig, edge.chain || "ethereum");
          else window.Casebook.openTrace(sig);
        });
        strip.append(b);
      }
      box.append(strip);
    }
  }

  function renderInspector() {
    const box = el("graph-inspector");
    if (!box) return;
    const node = (activeCase?.graph?.nodes || []).find(n => n.id === selectedNodeId);
    box.replaceChildren();
    if (!node) {
      box.append(element("p", "Drag background to pan · Scroll to zoom · Drag any node to reposition · Double-click a node to expand flows.", "muted xs"));
      return;
    }
    const top = element("div", undefined, "head-actions");
    top.style.justifyContent = "space-between";
    const left = element("div", undefined, "head-actions");
    left.append(
      element("strong", node.label || short(node.id), "small"),
      badge((node.chain || "solana").toUpperCase(), "info"),
      badge(node.category || "wallet", node.category === "poisoning" || node.category === "attacker" ? "bad" : "neutral"),
    );
    const actions = element("div", undefined, "head-actions");
    const openBtn = element("button", "Inspect", "btn secondary xs"); openBtn.type = "button";
    openBtn.addEventListener("click", () => {
      if (node.chain && node.chain !== "solana") window.Casebook.openMultichain(node.id, node.chain);
      else window.Casebook.openWallet(node.id);
    });
    const expBtn = element("button", "Expand", "btn primary xs"); expBtn.type = "button";
    expBtn.addEventListener("click", () => smartExpand(node.id, node.chain || "solana", "both", 0));
    const traceBtn = element("button", "Anadu: Trace Outflows", "btn ghost xs"); traceBtn.type = "button";
    traceBtn.addEventListener("click", () => window.Casebook.askAnadu(
      `Trace outflows, counterparties, and cross-chain exits from ${node.id} (${node.chain || "solana"})`,
      true,
    ));
    const attrBtn = element("button", "Anadu: Attribution", "btn ghost xs"); attrBtn.type = "button";
    attrBtn.addEventListener("click", () => window.Casebook.askAnadu(
      `Check attribution, identity links, and address-poisoning spoofs for ${node.id} (${node.chain || "solana"})`,
      true,
    ));
    actions.append(openBtn, expBtn, traceBtn, attrBtn);
    top.append(left, actions);
    box.append(top, element("p", node.id, "mono xs muted wrap"));
    if (node.note) box.append(element("p", node.note, "xs"));
  }

  function renderEvidenceLocker() {
    const box = el("graph-evidence-locker");
    if (!box) return;
    box.replaceChildren();
    const items = activeCase?.items || [];
    if (!items.length) {
      box.append(element("p", "No pinned evidence receipts for the active case yet.", "desk-note"));
      return;
    }
    const { container, body } = makeTable(["Kind", "Title / Key", "Note", "SHA-256"]);
    for (const it of items) {
      const tr = element("tr");
      cell(tr, badge(it.kind || "note", "info"));
      const btn = element("button", `${it.title || short(it.key || "")} ↗`, "data-link small");
      btn.type = "button";
      btn.addEventListener("click", () => {
        if (it.kind === "trace") window.Casebook.openTrace(it.key);
        else if (it.kind === "bridge" || it.kind === "bridge_agg") window.Casebook.openBridge(it.key);
        else if (it.kind === "multichain") window.Casebook.openMultichain(it.key, "ethereum");
        else if (it.key) window.Casebook.openWallet(it.key);
      });
      cell(tr, btn);
      cell(tr, it.note || "—", "small muted");
      cell(tr, (it.sha256 || "—").slice(0, 14) + "…", "mono xs");
      body.append(tr);
    }
    box.append(container);
  }

  function renderCaseList(cases) {
    const box = el("saved-cases-list");
    if (!box) return;
    box.replaceChildren();
    if (!cases.length) {
      box.append(element("p", "No saved cases yet. Run an investigation on the Investigate workspace and click Save.", "desk-note"));
      return;
    }
    for (const c of cases) {
      const row = element("div", undefined, "case-list-row");
      const info = element("div");
      info.append(
        element("strong", c.title, "small"),
        element("div", `${c.node_count} nodes · ${c.edge_count} edges · ${c.item_count} evidence · ${c.status}`, "muted xs"),
      );
      const actions = element("div", undefined, "head-actions");
      const openBtn = element("button", "Open", "btn secondary xs"); openBtn.type = "button";
      openBtn.addEventListener("click", () => loadSavedCase(c.id));
      const delBtn = element("button", "Delete", "btn ghost xs"); delBtn.type = "button";
      delBtn.addEventListener("click", async () => {
        try {
          const hdrs = window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders({}) : {};
          await fetch("/api/cases/" + encodeURIComponent(c.id), { method: "DELETE", headers: hdrs });
          window.Casebook.toast("Deleted case");
          refreshCases();
          refreshWorkspaceDashboard();
        } catch (err) { showStatus("#graph-status", err.message); }
      });
      actions.append(openBtn, delBtn);
      row.append(info, actions);
      box.append(row);
    }
  }

  async function refreshCases() {
    if (!localServer) return;
    try {
      const data = await query("/api/cases");
      renderCaseList(data.cases || []);
    } catch { /* optional */ }
  }

  async function loadSavedCase(caseId) {
    try {
      const data = await query("/api/cases/" + encodeURIComponent(caseId));
      setActiveCase(data);
      window.Casebook.openGraph();
      window.Casebook.toast("Loaded case: " + data.title);
    } catch (err) {
      showStatus("#graph-status", err.message);
    }
  }

  function clearGraph(statusMsg = "") {
    activeCase = {
      title: "", summary: "", status: "open",
      graph: { nodes: [], edges: [], memos: [] }, items: [],
    };
    selectedNodeId = null;
    assetFilter = "";
    const titleInput = el("case-title-input");
    const summaryInput = el("case-summary-input");
    if (titleInput) titleInput.value = "";
    if (summaryInput) summaryInput.value = "";
    populateAssetFilter();
    renderGraph();
    renderInspector();
    renderEvidenceLocker();
    showStatus("#graph-status", statusMsg);
  }

  function setActiveCase(caseObj, { shouldLayout = false } = {}) {
    activeCase = structuredClone(caseObj);
    activeCase.graph = activeCase.graph || { nodes: [], edges: [], memos: [] };
    activeCase.items = activeCase.items || [];
    const titleInput = el("case-title-input");
    const summaryInput = el("case-summary-input");
    if (titleInput) titleInput.value = activeCase.title || "";
    if (summaryInput) summaryInput.value = activeCase.summary || "";
    selectedNodeId = activeCase.graph.nodes[0]?.id || null;
    assetFilter = "";
    populateAssetFilter();
    if (shouldLayout) {
      autoLayout();
    } else {
      renderGraph();
      requestAnimationFrame(() => fitToView());
    }
    renderInspector();
    renderEvidenceLocker();
  }

  function populateAssetFilter() {
    const sel = el("graph-asset-filter");
    if (!sel) return;
    const assets = [...new Set((activeCase?.graph?.edges || []).map(e => e.asset).filter(Boolean))];
    sel.replaceChildren(element("option", "All assets"));
    sel.firstChild.value = "";
    for (const a of assets) {
      const opt = element("option", "Highlight: " + a);
      opt.value = a;
      sel.append(opt);
    }
    sel.value = assetFilter;
  }

  async function smartExpand(address, chain, direction, minAmount) {
    if (!localServer) return;
    showStatus("#graph-status", `Expanding ${short(address)} (${chain}, ${direction})…`);
    try {
      const resp = await fetch("/api/graph/expand", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ address, chain, direction, min_amount: Number(minAmount || 0) }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Expand failed.");
      if (!activeCase || !(activeCase.graph?.nodes?.length)) {
        activeCase = {
          title: `Trace · ${short(address)}`, summary: `Live flow trace from ${address}`,
          status: "open", graph: { nodes: [], edges: [], memos: [] }, items: [],
        };
      }
      const existingNodes = new Map(activeCase.graph.nodes.map(n => [n.id, n]));
      for (const n of data.nodes || []) {
        if (!existingNodes.has(n.id)) activeCase.graph.nodes.push(n);
      }
      const existingEdges = new Set(activeCase.graph.edges.map(e => `${e.source}->${e.target}:${e.asset}`));
      for (const e of data.edges || []) {
        const k = `${e.source}->${e.target}:${e.asset}`;
        if (!existingEdges.has(k)) activeCase.graph.edges.push(e);
      }
      selectedNodeId = address;
      populateAssetFilter();
      autoLayout();
      renderInspector();
      showStatus("#graph-status", "");
      window.Casebook.toast(`Mapped ${data.nodes?.length || 0} nodes · ${data.edges?.length || 0} edges`);
    } catch (err) {
      showStatus("#graph-status", err.message);
    }
  }

  // Smooth 60fps Pan, Zoom-to-Cursor & In-Place Node Drag
  const stage = el("graph-stage");
  if (stage) {
    stage.addEventListener("pointerdown", ev => {
      if (ev.target.closest(".graph-node") || ev.target.closest(".graph-floating-controls")) return;
      panning = true;
      stage.classList.add("panning");
      panStart = { x: ev.clientX - panX, y: ev.clientY - panY };
    });
    window.addEventListener("pointermove", ev => {
      if (dragNode) {
        dragNode.node.x = Math.round(dragNode.origX + (ev.clientX - dragNode.startX) / scale);
        dragNode.node.y = Math.round(dragNode.origY + (ev.clientY - dragNode.startY) / scale);
        dragNode.card.style.left = `${dragNode.node.x}px`;
        dragNode.card.style.top = `${dragNode.node.y}px`;
        renderEdgesOnly();
      } else if (panning && panStart) {
        panX = ev.clientX - panStart.x;
        panY = ev.clientY - panStart.y;
        applyTransform();
      }
    });
    window.addEventListener("pointerup", () => {
      dragNode = null;
      panning = false;
      stage.classList.remove("panning");
    });
    stage.addEventListener("wheel", ev => {
      ev.preventDefault();
      const rect = stage.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const factor = ev.deltaY < 0 ? 1.1 : 0.91;
      const nextScale = Math.min(1.8, Math.max(0.28, scale * factor));
      const ratio = nextScale / scale;
      panX = mx - (mx - panX) * ratio;
      panY = my - (my - panY) * ratio;
      scale = nextScale;
      applyTransform();
    }, { passive: false });
  }

  // Controls
  el("graph-zoom-in")?.addEventListener("click", () => { scale = Math.min(1.8, scale * 1.18); applyTransform(); });
  el("graph-zoom-out")?.addEventListener("click", () => { scale = Math.max(0.28, scale * 0.84); applyTransform(); });
  el("graph-fit")?.addEventListener("click", fitToView);
  el("graph-layout")?.addEventListener("click", autoLayout);
  el("graph-clear")?.addEventListener("click", () => { clearGraph(""); window.Casebook.toast("Cleared canvas"); });
  el("graph-asset-filter")?.addEventListener("change", ev => { assetFilter = ev.target.value; renderEdgesOnly(); });

  el("graph-expand-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    const hops = Number(fd.get("max_hops") || 2);
    const addr = String(fd.get("address") || "").trim();
    const chain = String(fd.get("chain") || "solana");
    const direction = String(fd.get("direction") || "out");
    const minAmount = Number(fd.get("min_amount") || 0);
    if (hops <= 1) {
      smartExpand(addr, chain, direction, minAmount);
      return;
    }
    showStatus("#graph-status", `Tracing ${hops} hops (${direction}) from ${short(addr)}…`);
    try {
      const resp = await fetch("/api/graph/auto-trace", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ address: addr, chain, direction, max_hops: hops, min_amount: minAmount }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Auto-Trace failed.");
      setActiveCase({
        id: "trace-" + addr.slice(0, 8),
        title: `Flow Trace (${hops}-hop ${direction}) · ${short(addr)}`,
        summary: data.review_note || `Live ${hops}-hop trace from ${addr}.`,
        status: "open",
        graph: { nodes: data.nodes || [], edges: data.edges || [], memos: [] },
        items: [],
      }, { shouldLayout: true });
      showStatus("#graph-status", `Mapped ${data.node_count} nodes and ${data.edge_count} edges.`);
    } catch (err) {
      showStatus("#graph-status", err.message);
    }
  });

  el("graph-save-case")?.addEventListener("click", async () => {
    if (!localServer || !activeCase || !(activeCase.graph?.nodes?.length)) {
      window.Casebook.toast("Build a graph first before saving");
      return;
    }
    activeCase.title = (el("case-title-input")?.value || activeCase.title || "Untitled Investigation").trim();
    activeCase.summary = (el("case-summary-input")?.value || activeCase.summary || "").trim();
    try {
      const hdrs = (window.CasebookAuth?.authHeaders || (h => h))({ "Content-Type": "application/json", Accept: "application/json" });
      const resp = await fetch("/api/cases", {
        method: "POST",
        headers: hdrs,
        body: JSON.stringify(activeCase),
      });
      const saved = await resp.json();
      if (!resp.ok) throw new Error(saved.error || "Failed to save case.");
      activeCase = saved;
      window.Casebook.toast("Saved case to analyst workspace");
      refreshCases();
      refreshWorkspaceDashboard();
    } catch (err) {
      showStatus("#graph-status", err.message);
    }
  });

  function buildDiagramSvg() {
    const nodes = activeCase?.graph?.nodes || [];
    const edges = activeCase?.graph?.edges || [];
    if (!nodes.length) return null;
    const nodeById = new Map(nodes.map(n => [n.id, n]));
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of nodes) {
      const x = Number(n.x || 0), y = Number(n.y || 0);
      minX = Math.min(minX, x); minY = Math.min(minY, y);
      maxX = Math.max(maxX, x + 225); maxY = Math.max(maxY, y + 98);
    }
    const pad = 48;
    const width = Math.max(640, Math.ceil(maxX - minX + pad * 2));
    const height = Math.max(360, Math.ceil(maxY - minY + pad * 2));
    const ox = pad - minX, oy = pad - minY;
    const esc = s => String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
    const strokeByCat = { attacker: "#f43f5e", exploit: "#f43f5e", breakout: "#f43f5e", bridge: "#f59e0b", funder: "#a78bfa", collector: "#a78bfa", victim: "#10b981", bounty: "#10b981", poisoning: "#f43f5e" };

    const parts = [
      `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
      `<defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b"/></marker></defs>`,
      `<rect width="100%" height="100%" fill="#070a0f"/>`,
      `<text x="24" y="28" fill="#f1f5f9" font-family="Inter,Segoe UI,sans-serif" font-size="14" font-weight="700">${esc(activeCase.title || "Casebook Investigation Graph")}</text>`,
    ];
    for (const e of edges) {
      const s = nodeById.get(e.source), d = nodeById.get(e.target);
      if (!s || !d) continue;
      const sx = Number(s.x || 0) + ox, sy = Number(s.y || 0) + oy;
      const dx = Number(d.x || 0) + ox, dy = Number(d.y || 0) + oy;
      const x1 = sx + 215, y1 = sy + 44, x2 = dx, y2 = dy + 44, mx = (x1 + x2) / 2;
      const color = e.poisoning ? "#f43f5e" : (e.bridge ? "#f59e0b" : "#64748b");
      const dash = e.poisoning ? ' stroke-dasharray="5 4"' : "";
      parts.push(`<path d="M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}" fill="none" stroke="${color}" stroke-width="2"${dash} marker-end="url(#arr)"/>`);
      parts.push(`<text x="${mx}" y="${(y1 + y2) / 2 - 6}" text-anchor="middle" fill="#94a3b8" font-family="Consolas,monospace" font-size="10.5">${esc((e.label || `${e.amount || ""} ${e.asset || ""}`).slice(0, 38))}</text>`);
    }
    for (const n of nodes) {
      const x = Number(n.x || 0) + ox, y = Number(n.y || 0) + oy;
      const border = strokeByCat[n.category] || "#38bdf8";
      parts.push(`<rect x="${x}" y="${y}" width="215" height="84" rx="10" fill="#0f1520" stroke="${border}" stroke-width="1.6"/>`);
      parts.push(`<text x="${x + 12}" y="${y + 24}" fill="#f1f5f9" font-family="Inter,Segoe UI,sans-serif" font-size="12.5" font-weight="600">${esc((n.label || short(n.id)).slice(0, 26))}</text>`);
      parts.push(`<text x="${x + 12}" y="${y + 44}" fill="#38bdf8" font-family="Consolas,monospace" font-size="10.5">${esc(short(n.id))}</text>`);
      parts.push(`<text x="${x + 12}" y="${y + 66}" fill="#94a3b8" font-family="Consolas,monospace" font-size="10">${esc((n.chain || "solana").toUpperCase())} · ${esc(n.category || "wallet")}</text>`);
    }
    parts.push("</svg>");
    return { svg: parts.join(""), width, height };
  }

  function closeExportMenu() {
    const pop = el("graph-export-menu");
    if (pop) pop.hidden = true;
  }

  el("graph-export-toggle")?.addEventListener("click", ev => {
    ev.stopPropagation();
    const pop = el("graph-export-menu");
    if (pop) pop.hidden = !pop.hidden;
  });
  document.addEventListener("click", closeExportMenu);

  el("graph-export-svg")?.addEventListener("click", () => {
    closeExportMenu();
    const res = buildDiagramSvg();
    if (!res) { window.Casebook.toast("No graph nodes to export"); return; }
    downloadText((activeCase.id || "casebook-diagram") + ".svg", res.svg, "image/svg+xml;charset=utf-8");
    window.Casebook.toast("Downloaded visual SVG diagram");
  });

  el("graph-export-png")?.addEventListener("click", () => {
    closeExportMenu();
    const res = buildDiagramSvg();
    if (!res) { window.Casebook.toast("No graph nodes to export"); return; }
    const img = new Image();
    const blob = new Blob([res.svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    img.onload = () => {
      const c = document.createElement("canvas");
      c.width = res.width * 2; c.height = res.height * 2;
      const ctx = c.getContext("2d");
      ctx.scale(2, 2);
      ctx.drawImage(img, 0, 0);
      URL.revokeObjectURL(url);
      c.toBlob(pngBlob => {
        if (!pngBlob) return;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(pngBlob);
        a.download = (activeCase.id || "casebook-diagram") + ".png";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1500);
        window.Casebook.toast("Downloaded high-DPI PNG image");
      }, "image/png");
    };
    img.src = url;
  });

  el("graph-export-canvas")?.addEventListener("click", async () => {
    closeExportMenu();
    if (!activeCase?.graph?.nodes?.length) { window.Casebook.toast("No graph nodes to export"); return; }
    try {
      const resp = await fetch("/api/graph/export", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ ...activeCase, format: "canvas" }),
      });
      const data = await resp.json();
      downloadText((activeCase.id || "casebook-graph") + ".canvas", JSON.stringify(data.canvas, null, 2), "application/json");
      window.Casebook.toast("Exported JSON Canvas (.canvas) for diagram apps");
    } catch (err) { showStatus("#graph-status", err.message); }
  });

  el("graph-export-mermaid")?.addEventListener("click", async () => {
    closeExportMenu();
    if (!activeCase?.graph?.nodes?.length) { window.Casebook.toast("No graph nodes to export"); return; }
    try {
      const resp = await fetch("/api/graph/export", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ ...activeCase, format: "mermaid" }),
      });
      const data = await resp.json();
      const pre = el("graph-mermaid-preview");
      if (pre) { pre.textContent = data.mermaid; pre.hidden = false; }
      window.Casebook.copyText(data.mermaid, "Copied Mermaid flowchart");
    } catch (err) { showStatus("#graph-status", err.message); }
  });

  function mergeCaseObject(caseObj) {
    if (!caseObj?.graph?.nodes?.length) return;
    if (!activeCase?.graph?.nodes?.length) {
      setActiveCase(caseObj, { shouldLayout: true });
      refreshCases();
      return;
    }
    const nodeMap = new Map(activeCase.graph.nodes.map(n => [n.id, n]));
    for (const n of caseObj.graph.nodes) {
      if (!nodeMap.has(n.id)) nodeMap.set(n.id, { ...n });
      else nodeMap.set(n.id, { ...nodeMap.get(n.id), ...n });
    }
    const edgeKey = e => `${e.source}->${e.target}:${e.asset || ""}:${e.label || ""}`;
    const edgeMap = new Map((activeCase.graph.edges || []).map(e => [edgeKey(e), e]));
    for (const e of caseObj.graph.edges || []) {
      edgeMap.set(edgeKey(e), { ...(edgeMap.get(edgeKey(e)) || {}), ...e });
    }
    activeCase.graph.nodes = [...nodeMap.values()];
    activeCase.graph.edges = [...edgeMap.values()];
    if (!activeCase.title && caseObj.title) {
      activeCase.title = caseObj.title;
      const ti = el("case-title-input");
      if (ti) ti.value = activeCase.title;
    }
    populateAssetFilter();
    autoLayout();
    renderInspector();
    renderEvidenceLocker();
  }

  async function refreshWorkspaceDashboard() {
    if (!localServer) return;
    const subEl = el("dash-wallet-sub");
    const connBtn = el("dash-connect-btn");
    const listEl = el("dash-recent-threads");
    try {
      const ws = await query("/api/workspace");
      const c = ws.counts || {};
      const setTxt = (id, v) => { const n = el(id); if (n) n.textContent = String(v ?? 0); };
      setTxt("dash-count-threads", c.threads || 0);
      setTxt("dash-count-cases", c.cases || 0);
      setTxt("dash-count-labels", c.labels || 0);
      setTxt("dash-count-watchlists", c.watchlists || 0);
      if (subEl) {
        subEl.textContent = ws.authenticated
          ? `Signed in with Solana wallet ${ws.wallet} · Threads, flow canvases, labels & watchlists scoped to your address.`
          : "Local workspace · Connect your Solana wallet to bind history, canvases, labels & alerts to your pubkey.";
      }
      if (connBtn) connBtn.hidden = Boolean(ws.authenticated);
      if (listEl) {
        listEl.replaceChildren();
        const threads = ws.recent_threads || [];
        if (!threads.length) {
          listEl.append(element("p", "No saved Anadu threads yet. Ask Anadu on the Investigate tab and every turn auto-saves here.", "desk-note"));
        } else {
          for (const t of threads) {
            const row = element("div", undefined, "case-list-row");
            const info = element("div");
            const when = t.updated_at ? new Date(t.updated_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
            info.append(
              element("strong", t.title || "Untitled investigation", "small"),
              element("div", `${t.message_count || 0} msgs · ${t.node_count || 0} nodes · ${t.edge_count || 0} edges${when ? " · " + when : ""}`, "muted xs mono"),
            );
            const openBtn = element("button", "Resume →", "btn secondary xs");
            openBtn.type = "button";
            openBtn.addEventListener("click", () => window.Casebook?.openThread?.(t.id));
            row.append(info, openBtn);
            listEl.append(row);
          }
        }
      }
    } catch {}
  }

  el("dash-connect-btn")?.addEventListener("click", () => window.CasebookAuth?.connectWallet?.());
  window.addEventListener("casebook:auth", () => {
    refreshCases();
    refreshWorkspaceDashboard();
  });

  // Start completely clean — never auto-load a static case!
  clearGraph("");

  // Focus Canvas: hide the Anadu pane so manual analysts get a full-width flow canvas
  el("graph-focus-toggle")?.addEventListener("click", ev => {
    const split = document.querySelector(".investigate-split");
    if (!split) return;
    const on = split.classList.toggle("is-canvas-focus");
    const btn = ev.currentTarget;
    btn.setAttribute("aria-pressed", String(on));
    btn.textContent = on ? "Show Anadu" : "Focus Canvas";
    btn.dataset.tip = on ? "Bring back the Anadu panel" : "Hide Anadu for a full-width flow canvas";
    requestAnimationFrame(() => fitToView());
  });

  window.CasebookGraph = {
    clearGraph,
    fitToView,
    autoLayout,
    getSnapshot() {
      return activeCase
        ? { title: activeCase.title || "", graph: activeCase.graph || { nodes: [], edges: [], memos: [] } }
        : { title: "", graph: { nodes: [], edges: [], memos: [] } };
    },
    getDiagramSvg: buildDiagramSvg,
    loadCaseObject(caseObj) {
      setActiveCase(caseObj, { shouldLayout: true });
      refreshCases();
    },
    mergeCaseObject,
    smartExpand,
    refreshCases,
    refreshWorkspaceDashboard,
    ensureLoaded() {
      refreshCases();
      refreshWorkspaceDashboard();
      if (activeCase?.graph?.nodes?.length) requestAnimationFrame(() => fitToView());
    },
  };
})();
