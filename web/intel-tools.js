"use strict";

/* Casebook Native Intelligence Modules: Multi-Chain Explorer, Bridge Tracker, PnL Ledger, Delegate Audit,
   SQL Studio, Web Archives, Identity/Network Telemetry, Exploit Scorecard, Clustering & Breakout Monitors. */
(() => {
  const el = id => document.getElementById(id);

  /* ========================================================================
     1. MULTI-CHAIN EXPLORER (EVM / Bitcoin / Tron) inside Wallet Desk
     ======================================================================== */
  async function runMultichain(identifier, chain) {
    if (!localServer) { showStatus("#mc-status", "Start scripts/serve.py locally for live multi-chain queries."); return; }
    const q = (identifier || "").trim();
    if (!q) return;
    showStatus("#mc-status", `Querying ${chain || "auto-detected chain"} for ${short(q)}…`);
    const out = el("mc-result");
    try {
      const data = await query("/api/multichain", { q, ...(chain ? { chain } : {}) });
      if (data.chain === "solana") {
        showStatus("#mc-status", "");
        if (data.kind === "tx") window.Casebook.openTrace(q);
        else window.Casebook.openWallet(q);
        return;
      }
      const pulseBoard = el("network-pulse-board");
      if (pulseBoard) pulseBoard.hidden = true;
      const walletWs = el("wallet-workspace");
      if (walletWs) walletWs.hidden = true;
      out.replaceChildren();
      const head = element("div", undefined, "panel-head");
      const left = element("div");
      left.append(
        element("h3", `${data.chain.toUpperCase()} ${data.kind === "tx" ? "Transaction" : "Wallet Profile"} · ${short(data.address || data.hash)}`),
        element("p", data.address || data.hash, "mono xs muted wrap"),
      );
      const links = element("div", undefined, "head-actions");
      const backBtn = element("button", "← Live Blocks", "btn ghost xs");
      backBtn.type = "button";
      backBtn.addEventListener("click", () => {
        out.hidden = true;
        if (pulseBoard) pulseBoard.hidden = false;
      });
      links.append(backBtn);
      for (const [k, url] of Object.entries(data.sources || {})) {
        const a = sourceLink(url, k.toUpperCase() + " ↗");
        a.className = "btn ghost xs";
        links.append(a);
      }
      if (data.kind === "address" && data.chain !== "bitcoin" && data.chain !== "tron") {
        const expBtn = element("button", "Expand in Case Graph", "btn secondary xs");
        expBtn.type = "button";
        expBtn.addEventListener("click", () => {
          window.Casebook.openGraph();
          window.CasebookGraph?.smartExpand(data.address, data.chain, "both", 0);
        });
        links.append(expBtn);
      } else if (data.kind === "tx") {
        const askBtn = element("button", "Ask Anadu", "btn primary xs");
        askBtn.type = "button";
        askBtn.addEventListener("click", () => {
          window.Casebook.askAnadu(`Investigate this ${data.chain} transaction, trace all drained/moved tokens across downstream hops, check sender and recipient histories, and map the flow: ${data.hash}`);
        });
        links.append(askBtn);
        const firstRecipient = (data.token_transfers?.[0]?.to) || data.to;
        if (firstRecipient && data.chain !== "bitcoin" && data.chain !== "tron") {
          const traceBtn = element("button", "Trace Drain Path on Graph", "btn secondary xs");
          traceBtn.type = "button";
          traceBtn.addEventListener("click", () => {
            window.Casebook.openGraph();
            window.CasebookGraph?.smartExpand(firstRecipient, data.chain, "both", 0.01);
          });
          links.append(traceBtn);
        }
      }
      head.append(left, links);
      out.append(head);

      const bodyWrap = element("div", undefined, "mc-strip");
      if (data.poisoning_alerts?.length) {
        const warn = element("div", undefined, "poison-banner");
        warn.append(
          element("strong", `Address-Poisoning Dust Detected (${data.poisoning_alerts.length}): `),
          document.createTextNode(data.poisoning_alerts.map(p => `${short(p.spoof_address)} mimics ${short(p.mimics)}`).join(" · ")),
        );
        bodyWrap.append(warn);
      }
      if (data.forensic_flags?.length) {
        const flagBox = element("div", undefined, "poison-banner");
        flagBox.append(element("strong", "Forensic Signals: "), document.createTextNode(data.forensic_flags.join(" · ")));
        bodyWrap.append(flagBox);
      }
      const kpis = element("div", undefined, "kpi-strip");
      if (data.kind === "address") {
        kpis.append(
          metricCard("Native Balance", `${data.balance_native} ${data.symbol}`, `Atomic: ${data.balance_atomic}`),
          metricCard("Transactions", String(data.nonce ?? data.tx_count ?? data.transactions?.length ?? 0), data.is_contract ? `Contract: ${data.contract_name || "verified/bytecode"}` : "EOA / Address"),
          metricCard("Tokens", String((data.tokens || data.trc20_tokens || []).length), data.chain.toUpperCase()),
        );
      } else {
        const ttCount = (data.token_transfers || []).length;
        const usdLabel = data.usd_estimate_total != null ? `≈ ${fmtUsd(data.usd_estimate_total)}` : `${data.log_count ?? 0} receipt log(s)`;
        kpis.append(
          metricCard("Status", (data.status || (data.confirmed ? "confirmed" : "unconfirmed")).toUpperCase(), `Block ${data.block ?? "—"}${data.timestamp ? " · " + data.timestamp.slice(0, 19).replace("T", " ") + " UTC" : ""}`),
          metricCard("Method", data.method || "—", data.selector ? `Selector ${data.selector}` : data.chain.toUpperCase()),
          metricCard("Native Value", data.value_native != null ? `${data.value_native} ETH` : `${data.inputs?.length || 0} in / ${data.outputs?.length || 0} out`, data.fee_eth != null ? `Gas fee ${data.fee_eth} ETH` : "—"),
          metricCard("Token Movements", `${ttCount} transfer${ttCount === 1 ? "" : "s"}`, usdLabel),
        );
      }
      bodyWrap.append(kpis);
      if (data.explorer_note) bodyWrap.append(element("p", data.explorer_note, "muted xs"));

      const addrBtn = addr => {
        if (!addr) return "—";
        const b = element("button", short(addr), "data-link mono xs");
        b.type = "button";
        b.title = addr;
        b.addEventListener("click", () => runMultichain(addr, data.chain));
        return b;
      };

      if (data.kind === "tx" && (data.from || data.to)) {
        const partyGrid = element("div", undefined, "kv-grid");
        const mkKv = (lbl, node) => {
          const box = element("div", undefined, "kv-box");
          box.append(element("span", lbl));
          const st = element("strong");
          if (node instanceof Node) st.append(node); else st.textContent = node;
          box.append(st);
          return box;
        };
        partyGrid.append(
          mkKv("Transaction Sender (From)", addrBtn(data.from)),
          mkKv("Target Contract / Recipient (To)", addrBtn(data.to)),
        );
        bodyWrap.append(partyGrid);
      }

      if (data.token_transfers?.length) {
        const { container, body } = makeTable(["Asset", "Amount", "Est. USD", "From", "To", "Token Contract"]);
        for (const tr of data.token_transfers) {
          const row = element("tr");
          cell(row, badge(`${tr.token || "ERC20"}${tr.kind === "erc721" ? " #" + tr.token_id : ""}`, "info"));
          cell(row, `${tr.amount ?? tr.amount_atomic} ${tr.token || ""}`, "mono numeric");
          cell(row, tr.usd_estimate != null ? fmtUsd(tr.usd_estimate) : "—", "mono numeric");
          cell(row, addrBtn(tr.from));
          cell(row, addrBtn(tr.to));
          cell(row, addrBtn(tr.token_address));
          body.append(row);
        }
        bodyWrap.append(element("h4", `Decoded Token Transfers (${data.token_transfers.length})`, "small-heading"), container);
      }

      if (data.approvals?.length) {
        const { container, body } = makeTable(["Type", "Asset", "Owner", "Spender / Operator", "Risk"]);
        for (const ap of data.approvals) {
          const row = element("tr");
          cell(row, ap.kind || "approval", "mono xs");
          cell(row, ap.token || "—", "mono xs");
          cell(row, addrBtn(ap.owner));
          cell(row, addrBtn(ap.spender));
          cell(row, ap.unlimited || ap.approved ? badge("HIGH RISK · UNLIMITED", "bad") : badge("Scoped", "warn"));
          body.append(row);
        }
        bodyWrap.append(element("h4", `Decoded Approvals (${data.approvals.length})`, "small-heading"), container);
      }

      if (data.tokens?.length) {
        const { container, body } = makeTable(["Token", "Balance", "Contract"]);
        for (const tk of data.tokens.slice(0, 12)) {
          const tr = element("tr");
          cell(tr, tk.symbol || "ERC20");
          cell(tr, String(tk.balance), "mono numeric");
          cell(tr, short(tk.address || ""), "mono xs");
          body.append(tr);
        }
        bodyWrap.append(element("h4", "Token Balances", "small-heading"), container);
      }

      if (data.transactions?.length) {
        const { container, body } = makeTable(["Hash", "Block / Time", "From → To", "Amount", "Flags"]);
        for (const tx of data.transactions) {
          const tr = element("tr");
          const hashWrap = element("div", undefined, "head-actions");
          const inspectTxBtn = element("button", short(tx.hash), "data-link mono xs");
          inspectTxBtn.type = "button";
          inspectTxBtn.title = tx.hash;
          inspectTxBtn.addEventListener("click", () => runMultichain(tx.hash, data.chain));
          const extLink = sourceLink(tx.source, "↗");
          extLink.className = "mono xs muted";
          hashWrap.append(inspectTxBtn, extLink);
          cell(tr, hashWrap);
          cell(tr, `${tx.block ?? "—"} · ${(tx.timestamp || "").slice(0, 19)}`, "mono xs");
          cell(tr, tx.from ? `${short(tx.from)} → ${short(tx.to || "")}` : `${tx.inputs} in / ${tx.outputs} out`, "mono xs");
          cell(tr, tx.amount != null && tx.token ? `${tx.amount} ${tx.token}` : (tx.value_native != null ? `${tx.value_native} ETH` : (tx.net_btc != null ? `${tx.net_btc} BTC` : "—")), "mono numeric");
          const flag = tx.poisoning_flag?.reason === "lookalike_vanity_dust"
            ? badge("POISONING", "bad") : (tx.method ? badge(String(tx.method).slice(0, 22), "info") : (tx.status ? badge(tx.status, tx.status === "ok" ? "ok" : "warn") : "—"));
          cell(tr, flag);
          body.append(tr);
        }
        bodyWrap.append(element("h4", "Recent Transactions", "small-heading"), container);
      }
      out.append(bodyWrap);
      out.hidden = false;
      showStatus("#mc-status", "");
    } catch (err) {
      showStatus("#mc-status", err.message);
    }
  }

  function metricCard(title, value, sub) {
    const c = element("div", undefined, "kpi-card");
    c.append(element("span", title, "kpi-label"), element("strong", value, "kpi-value mono"), element("span", sub, "kpi-sub"));
    return c;
  }

  el("mc-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    runMultichain(fd.get("q"), fd.get("chain") || "");
  });
  document.querySelectorAll("[data-mc-sample]").forEach(btn => {
    btn.addEventListener("click", () => {
      const form = el("mc-form");
      if (form) {
        form.elements.q.value = btn.dataset.mcSample;
        form.elements.chain.value = btn.dataset.mcChain || "";
      }
      runMultichain(btn.dataset.mcSample, btn.dataset.mcChain || "");
    });
  });

  /* ========================================================================
     2. WALLET PNL & DELEGATE AUDIT
     ======================================================================== */
  el("run-pnl-btn")?.addEventListener("click", async () => {
    const addr = el("subject-full")?.textContent?.trim();
    if (!addr || !localServer) { showStatus("#pnl-status", "Open a Solana wallet locally first."); return; }
    const method = el("pnl-method")?.value || "fifo";
    showStatus("#pnl-status", `Computing ${method.toUpperCase()} cost-basis PnL with Lean 4 cent check…`);
    const out = el("pnl-result");
    try {
      const data = await query("/api/pnl", { address: addr, method });
      out.replaceChildren();
      const t = data.totals || {};
      const kpis = element("div", undefined, "kpi-strip");
      kpis.append(
        metricCard("Realized PnL", fmtUsd(t.realized_pnl_usd), `${data.method} method`),
        metricCard("Unrealized PnL", fmtUsd(t.unrealized_pnl_usd), "Open indexed lots"),
        metricCard("Unmatched / Missing Basis", String(t.unmatched_warnings || 0), "Flagged, never assumed $0"),
        metricCard("Lean 4 Sum Check", data.lean_check?.status || "unavailable", data.lean_check?.theorem || "signed_sum"),
      );
      out.append(kpis, element("p", data.accounting_policy?.cex_transfers || "", "desk-note"));
      if (data.assets?.length) {
        const { container, body } = makeTable(["Asset", "Spot USD", "Open Lots", "Realized PnL", "Unrealized PnL", "Missing Basis"]);
        for (const a of data.assets) {
          const tr = element("tr");
          cell(tr, a.symbol || short(a.mint));
          cell(tr, a.spot_usd != null ? fmtUsd(a.spot_usd) : "Unpriced", "mono numeric");
          cell(tr, String(a.open_lot_qty), "mono numeric");
          cell(tr, fmtUsd(a.realized_pnl_usd), "mono numeric");
          cell(tr, a.unrealized_pnl_usd != null ? fmtUsd(a.unrealized_pnl_usd) : "—", "mono numeric");
          cell(tr, String(a.missing_basis_disposals || 0), "mono numeric");
          body.append(tr);
        }
        out.append(container);
      }
      const csvLink = sourceLink(`/api/pnl?address=${encodeURIComponent(addr)}&method=${encodeURIComponent(method)}&format=csv`, "Download Tax Ledger CSV");
      csvLink.className = "btn secondary compact";
      csvLink.style.marginTop = "10px";
      csvLink.style.display = "inline-flex";
      out.append(csvLink);
      showStatus("#pnl-status", "");
    } catch (err) { showStatus("#pnl-status", err.message); }
  });

  el("run-impersonator-btn")?.addEventListener("click", async () => {
    const addr = el("subject-full")?.textContent?.trim();
    if (!addr || !localServer) { showStatus("#impersonator-status", "Open a wallet locally first."); return; }
    showStatus("#impersonator-status", "Scanning SPL/Token-2022 delegates, close authorities & Kamino positions (read-only)…");
    const out = el("impersonator-result");
    try {
      const data = await query("/api/impersonator", { address: addr });
      out.replaceChildren();
      const kpis = element("div", undefined, "kpi-strip");
      kpis.append(
        metricCard("SOL Balance", `${data.sol_balance} SOL`, `Slot ${integer.format(data.observed_slot || 0)}`),
        metricCard("Token Accounts", String(data.token_accounts_scanned || 0), "SPL + Token-2022"),
        metricCard("Active Delegates", String((data.active_delegates || []).length), "Third-party spend authority"),
        metricCard("External Close Auth", String((data.external_close_authorities || []).length), "Non-owner close authority"),
      );
      const linkBar = element("div", undefined, "head-actions");
      linkBar.style.margin = "10px 0";
      for (const [name, url] of Object.entries(data.session_links || {})) {
        const a = sourceLink(url, name.replaceAll("_", " ") + " ↗");
        a.className = "btn ghost xs";
        linkBar.append(a);
      }
      out.append(kpis, linkBar, element("p", data.safety_note || "", "desk-note"));
      if (data.active_delegates?.length) {
        const { container, body } = makeTable(["Token Account", "Mint", "Delegate", "Delegated Amount"]);
        for (const d of data.active_delegates) {
          const tr = element("tr");
          cell(tr, short(d.token_account), "mono"); cell(tr, short(d.mint), "mono");
          cell(tr, short(d.delegate), "mono"); cell(tr, d.delegated_ui || d.delegated_atomic, "mono numeric");
          body.append(tr);
        }
        out.append(element("h4", "Active SPL / Token-2022 Delegates", "small-heading"), container);
      }
      showStatus("#impersonator-status", "");
    } catch (err) { showStatus("#impersonator-status", err.message); }
  });

  /* ========================================================================
     3. CROSS-CHAIN BRIDGE TRACKER
     ======================================================================== */
  async function runBridgeAgg(tx, protocol) {
    if (!localServer) { showStatus("#bridge-agg-status", "Start scripts/serve.py locally."); return; }
    showStatus("#bridge-agg-status", `Probing cross-chain bridges (${protocol}) for ${short(tx)}…`);
    const out = el("bridge-agg-result");
    try {
      const data = await query("/api/bridge-agg", { tx: tx.trim(), protocol: protocol || "auto" });
      out.replaceChildren();
      const summary = element("p", `Matched ${data.matched_count} provider(s) for ${short(data.tx_hash)} (${data.chain_guess.toUpperCase()}).`, "desk-note");
      out.append(summary);
      const { container, body } = makeTable(["Bridge / Explorer", "Status", "Cross-Chain Details", "Link"]);
      for (const p of data.providers || []) {
        const tr = element("tr");
        cell(tr, p.protocol);
        const st = p.status || "unknown";
        cell(tr, badge(st, st === "matched" || st === "onchain_deposit_decoded" ? "ok" : (st === "api_key_required" ? "warn" : "neutral")));
        let detail = p.note || p.error || "—";
        if (p.order_id) {
          detail = `${p.from_amount} ${p.from_token} (${p.source_chain}) → ${p.to_amount} ${p.to_token} (${p.dest_chain}) · Dest: ${p.dest_address} · Fulfill: ${short(p.fulfill_tx || "")}`;
        } else if (p.deposit) {
          detail = `Relay ${p.deposit.instruction} (${p.deposit.amount_atomic} atomic) · requestId: ${short(p.request_id || "")}`;
        } else if (p.messages?.length) {
          detail = `CCTP domain ${p.messages[0].destination_domain} · attestation ${p.messages[0].attestation_status}`;
        }
        cell(tr, detail, "small mono wrap");
        const url = p.explorer || p.range_explorer || p.source;
        cell(tr, url ? sourceLink(url, "Open ↗") : "—");
        body.append(tr);
      }
      out.append(container);
      out.hidden = false;
      showStatus("#bridge-agg-status", "");
    } catch (err) { showStatus("#bridge-agg-status", err.message); }
  }

  el("bridge-agg-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    runBridgeAgg(fd.get("tx"), fd.get("protocol"));
  });
  document.querySelectorAll("[data-bridge-sample]").forEach(btn => {
    btn.addEventListener("click", () => {
      const form = el("bridge-agg-form");
      if (form) {
        form.elements.tx.value = btn.dataset.bridgeSample;
        form.elements.protocol.value = btn.dataset.bridgeProto || "auto";
      }
      runBridgeAgg(btn.dataset.bridgeSample, btn.dataset.bridgeProto || "auto");
    });
  });

  /* ========================================================================
     4. SQL & DUNE ANALYTICS STUDIO
     ======================================================================== */
  let lastSqlResult = null;

  async function loadSqlPresets() {
    if (!localServer) return;
    const bar = el("sql-presets-bar");
    if (!bar || bar.dataset.loaded) return;
    try {
      const data = await query("/api/sql/presets");
      bar.dataset.loaded = "1";
      bar.replaceChildren(element("span", "Forensic Presets:", "chip-label"));
      for (const p of data.presets || []) {
        const chip = element("button", p.title, "chip");
        chip.type = "button"; chip.title = p.description;
        chip.addEventListener("click", () => {
          const ed = el("sql-editor");
          if (ed) ed.value = p.sql;
          executeLocalSql(p.sql);
        });
        bar.append(chip);
      }
      const tblInfo = el("sql-tables-hint");
      if (tblInfo) tblInfo.textContent = "Tables: " + (data.tables || []).join(", ");
    } catch { /* ignore */ }
  }

  async function executeLocalSql(sqlText) {
    if (!localServer) return;
    showStatus("#sql-status", "Executing read-only SQL query…");
    const out = el("sql-result");
    try {
      const resp = await fetch("/api/sql/run", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ sql: sqlText, limit: 200 }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "SQL query failed.");
      lastSqlResult = data;
      out.replaceChildren();
      out.append(element("p", `${data.row_count} row(s) returned${data.truncated ? " (truncated at 200)" : ""} · ${data.engine}`, "desk-note"));
      if (data.columns?.length) {
        const { container, body } = makeTable(data.columns);
        for (const r of data.rows || []) {
          const tr = element("tr");
          for (const col of data.columns) cell(tr, r[col] == null ? "—" : String(r[col]), "mono xs");
          body.append(tr);
        }
        out.append(container);
      }
      out.hidden = false;
      showStatus("#sql-status", "");
    } catch (err) { showStatus("#sql-status", err.message); }
  }

  el("sql-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    executeLocalSql(el("sql-editor")?.value || "");
  });
  el("sql-export-csv")?.addEventListener("click", () => {
    if (!lastSqlResult?.columns?.length) { window.Casebook.toast("Run a query first"); return; }
    const esc = v => `"${String(v ?? "").replaceAll('"', '""')}"`;
    const lines = [lastSqlResult.columns.map(esc).join(","),
      ...lastSqlResult.rows.map(r => lastSqlResult.columns.map(c => esc(r[c])).join(","))];
    downloadText("casebook-sql-result.csv", lines.join("\n"), "text/csv;charset=utf-8");
  });

  el("dune-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const qid = new FormData(ev.currentTarget).get("query_id");
    showStatus("#dune-status", `Fetching Dune query #${qid}…`);
    const out = el("dune-result");
    try {
      const data = await query("/api/dune", { query_id: qid });
      out.replaceChildren();
      out.append(
        badge(data.status, data.status === "ok" ? "ok" : "warn"),
        element("p", data.note || data.error || `Returned ${data.row_count || 0} rows from Dune execution ${data.execution_id || "—"}.`, "desk-note"),
        sourceLink(data.query_url, `Open Dune Query #${data.query_id} ↗`),
      );
      if (data.columns?.length && data.rows?.length) {
        const { container, body } = makeTable(data.columns);
        for (const r of data.rows.slice(0, 50)) {
          const tr = element("tr");
          for (const c of data.columns) cell(tr, String(r[c] ?? "—"), "mono xs");
          body.append(tr);
        }
        out.append(container);
      }
      out.hidden = false;
      showStatus("#dune-status", "");
    } catch (err) { showStatus("#dune-status", err.message); }
  });

  /* ========================================================================
     5. OSINT, WEB ARCHIVES (Wayback / Archive.today), LABELS & WATCHLISTS
     ======================================================================== */
  el("web-archive-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    showStatus("#archive-web-status", "Querying Wayback Machine CDX & preparing archive.today provenance…");
    const out = el("web-archive-result");
    try {
      const data = await query("/api/web-archive", {
        url: fd.get("url"),
        ...(fd.get("timestamp") ? { timestamp: fd.get("timestamp") } : {}),
        check_archive_today: fd.get("check_at") ? "true" : "false",
      });
      out.replaceChildren();
      const wb = data.wayback || {};
      const at = data.archive_today || {};
      const top = element("div", undefined, "head-actions");
      top.style.flexWrap = "wrap";
      top.append(
        badge(`Wayback: ${wb.status}`, wb.status === "snapshots_found" ? "ok" : "warn"),
        badge(`archive.today: ${at.status}`, at.status === "accessible" ? "ok" : "neutral"),
        sourceLink(wb.save_page_now_url, "Wayback Save Now ↗"),
        sourceLink(at.full_url_index, "archive.ph Index ↗"),
        sourceLink(at.save_url, "Save on archive.ph ↗"),
      );
      out.append(top, element("p", `Record SHA-256: ${data.record_sha256}`, "mono xs muted wrap"));
      if (wb.captures?.length) {
        const { container, body } = makeTable(["Timestamp (UTC)", "HTTP", "MIME", "Digest", "Replay"]);
        for (const c of wb.captures) {
          const tr = element("tr");
          cell(tr, c.timestamp, "mono xs"); cell(tr, c.statuscode, "mono");
          cell(tr, c.mimetype, "xs"); cell(tr, (c.digest || "").slice(0, 12), "mono xs");
          cell(tr, sourceLink(c.replay_url, "Open Snapshot ↗"));
          body.append(tr);
        }
        out.append(container);
      }
      out.append(element("p", wb.provenance_note, "desk-note"));
      out.hidden = false;
      showStatus("#archive-web-status", "");
    } catch (err) { showStatus("#archive-web-status", err.message); }
  });

  async function loadOsintProviders() {
    if (!localServer) return;
    const grid = el("osint-providers-grid");
    if (!grid || grid.dataset.loaded) return;
    try {
      const data = await query("/api/osint/providers");
      grid.dataset.loaded = "1";
      grid.replaceChildren();
      for (const p of data.providers || []) {
        const card = element("div", undefined, "provider-card");
        const head = element("div", undefined, "provider-card-head");
        head.append(
          element("strong", p.name, "small"),
          badge(p.configured ? "API Key Active" : (p.keyless_supported ? "Keyless Ready" : `BYOK · ${p.key_env}`),
                p.configured || p.keyless_supported ? "ok" : "neutral"),
        );
        card.append(
          head,
          element("div", `${p.category} · Selectors: ${p.selectors.join(", ")}`, "muted xs"),
          element("p", p.caveat, "xs muted"),
          sourceLink(p.docs, "Documentation ↗"),
        );
        grid.append(card);
      }
    } catch { /* ignore */ }
  }

  el("osint-query-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    showStatus("#osint-status", `Querying ${fd.get("provider")}…`);
    const out = el("osint-query-result");
    try {
      const data = await query("/api/osint/query", {
        provider: fd.get("provider"), selector: fd.get("selector"),
        ...(fd.get("type") ? { type: fd.get("type") } : {}),
      });
      out.replaceChildren();
      out.append(
        badge(`${data.service || data.provider}: ${data.status}`, data.status === "decoded" || data.status === "ok" ? "ok" : "warn"),
        element("pre", JSON.stringify(data, null, 2), "code-block"),
      );
      out.hidden = false;
      showStatus("#osint-status", "");
    } catch (err) { showStatus("#osint-status", err.message); }
  });

  async function refreshOsintRecords() {
    if (!localServer) return;
    const box = el("osint-records-list");
    if (!box) return;
    try {
      const data = await query("/api/osint/records");
      box.replaceChildren();
      const rows = data.records || [];
      if (!rows.length) {
        box.append(element("p", "No OSINT observations pinned yet. Log redacted leads from external tools with SHA-256 provenance.", "desk-note"));
        return;
      }
      const { container, body } = makeTable(["Provider", "Selector", "Linked Address", "Tier", "Redacted Summary", "SHA-256"]);
      for (const r of rows) {
        const tr = element("tr");
        cell(tr, badge(r.provider, "info"));
        cell(tr, `${r.selector_type}: ${r.selector_value}`, "mono xs");
        cell(tr, r.linked_address ? short(r.linked_address) : "—", "mono xs");
        cell(tr, badge(r.corroboration_status, r.corroboration_status === "linked_onchain_proof" ? "ok" : "warn"));
        cell(tr, r.redacted_summary, "small");
        cell(tr, r.record_sha256.slice(0, 12) + "…", "mono xs");
        body.append(tr);
      }
      box.append(container);
    } catch { /* ignore */ }
  }

  el("osint-intake-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = Object.fromEntries(new FormData(ev.currentTarget).entries());
    try {
      const resp = await fetch("/api/osint/records", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(fd),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to save OSINT record.");
      ev.currentTarget.reset();
      window.Casebook.toast("Pinned OSINT record (SHA-256: " + data.record_sha256.slice(0, 10) + "…)");
      refreshOsintRecords();
    } catch (err) { showStatus("#osint-intake-status", err.message); }
  });

  /* Private Labels & Watchlists */
  async function refreshLabelsAndWatchlists() {
    if (!localServer) return;
    try {
      const [lbls, wls] = await Promise.all([query("/api/labels"), query("/api/watchlists")]);
      const lblBox = el("labels-table");
      if (lblBox) {
        lblBox.replaceChildren();
        const items = lbls.labels || [];
        if (!items.length) lblBox.append(element("p", "No custom entity labels saved yet.", "desk-note"));
        else {
          const { container, body } = makeTable(["Name", "Category", "Address", "Note", ""]);
          for (const l of items) {
            const tr = element("tr");
            cell(tr, element("strong", l.name));
            cell(tr, badge(l.category, "info"));
            cell(tr, short(l.address), "mono xs");
            cell(tr, l.note || "—", "small muted");
            const del = element("button", "×", "btn ghost xs"); del.type = "button";
            del.addEventListener("click", async () => {
              const hdrs = window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders({}) : {};
              await fetch("/api/labels?address=" + encodeURIComponent(l.address), { method: "DELETE", headers: hdrs });
              refreshLabelsAndWatchlists();
              window.CasebookGraph?.refreshWorkspaceDashboard?.();
            });
            cell(tr, del);
            body.append(tr);
          }
          lblBox.append(container);
        }
      }
      const wlBox = el("watchlists-table");
      if (wlBox) {
        wlBox.replaceChildren();
        const items = wls.watchlists || [];
        if (!items.length) wlBox.append(element("p", "No Solana watchlists saved yet.", "desk-note"));
        else {
          const { container, body } = makeTable(["List", "Label", "Address", "Min SOL", "Last Slot", ""]);
          for (const w of items) {
            const tr = element("tr");
            cell(tr, badge(w.list_name, "neutral"));
            cell(tr, w.label || "—");
            const open = element("button", short(w.address), "data-link mono xs"); open.type = "button";
            open.addEventListener("click", () => window.Casebook.openWallet(w.address));
            cell(tr, open);
            cell(tr, String(w.min_sol || 0), "mono numeric");
            cell(tr, w.last_slot ? integer.format(w.last_slot) : "Unchecked", "mono xs");
            const del = element("button", "×", "btn ghost xs"); del.type = "button";
            del.addEventListener("click", async () => {
              const hdrs = window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders({}) : {};
              await fetch("/api/watchlists?address=" + encodeURIComponent(w.address), { method: "DELETE", headers: hdrs });
              refreshLabelsAndWatchlists();
              window.CasebookGraph?.refreshWorkspaceDashboard?.();
            });
            cell(tr, del);
            body.append(tr);
          }
          wlBox.append(container);
        }
      }
    } catch { /* ignore */ }
  }

  el("label-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = Object.fromEntries(new FormData(ev.currentTarget).entries());
    try {
      const hdrs = (window.CasebookAuth?.authHeaders || (h => h))({ "Content-Type": "application/json", Accept: "application/json" });
      const resp = await fetch("/api/labels", {
        method: "POST", headers: hdrs,
        body: JSON.stringify(fd),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to save label.");
      ev.currentTarget.reset();
      window.Casebook.toast("Saved entity label: " + data.name);
      refreshLabelsAndWatchlists();
      window.CasebookGraph?.refreshWorkspaceDashboard?.();
    } catch (err) { showStatus("#labels-status", err.message); }
  });

  el("watchlist-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = Object.fromEntries(new FormData(ev.currentTarget).entries());
    try {
      const hdrs = (window.CasebookAuth?.authHeaders || (h => h))({ "Content-Type": "application/json", Accept: "application/json" });
      const resp = await fetch("/api/watchlists", {
        method: "POST", headers: hdrs,
        body: JSON.stringify(fd),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to add watch.");
      ev.currentTarget.reset();
      window.Casebook.toast("Added to watchlist: " + data.list_name);
      refreshLabelsAndWatchlists();
      window.CasebookGraph?.refreshWorkspaceDashboard?.();
    } catch (err) { showStatus("#watchlists-status", err.message); }
  });

  el("poll-watchlists-btn")?.addEventListener("click", async () => {
    showStatus("#watchlists-status", "Polling finalized mainnet mentions across saved watchlists…");
    try {
      const data = await query("/api/watchlists/check");
      const total = (data.results || []).reduce((acc, r) => acc + (r.new_count || 0), 0);
      showStatus("#watchlists-status", `Checked ${data.results?.length || 0} address(es) at ${data.checked_at.slice(11, 19)} UTC · ${total} new event(s).`);
      refreshLabelsAndWatchlists();
    } catch (err) { showStatus("#watchlists-status", err.message); }
  });

  /* ========================================================================
     6. NATIVE IDENTITY (.sol/.eth/GitHub/Discord), IP/DNS/RDAP, LOCAL SNAPSHOTS & MULTI-WALLET FEED
     ======================================================================== */
  async function runNativeId(q, kind) {
    showStatus("#native-id-status", `Resolving ${q}…`);
    const out = el("native-id-result");
    try {
      const data = await query("/api/native-osint/identity", { q, kind: kind || "auto" });
      out.replaceChildren();
      out.append(badge(`${data.kind || data.provider}: ${data.status}`, data.status === "resolved" || data.status === "decoded" ? "ok" : "warn"));
      if (data.solana_owner) {
        const b = element("button", "Open Solana Owner " + short(data.solana_owner) + " ↗", "btn secondary xs");
        b.type = "button"; b.style.marginLeft = "8px";
        b.addEventListener("click", () => window.Casebook.openWallet(data.solana_owner));
        out.append(b);
      } else if (data.ethereum_address) {
        const b = element("button", "Open ETH Address " + short(data.ethereum_address) + " ↗", "btn secondary xs");
        b.type = "button"; b.style.marginLeft = "8px";
        b.addEventListener("click", () => window.Casebook.openMultichain(data.ethereum_address, "ethereum"));
        out.append(b);
      }
      out.append(element("pre", JSON.stringify(data, null, 2), "code-block"));
      out.hidden = false;
      showStatus("#native-id-status", "");
    } catch (err) { showStatus("#native-id-status", err.message); }
  }

  el("native-id-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    runNativeId(fd.get("q"), fd.get("kind"));
  });
  document.querySelectorAll("[data-native-id]").forEach(btn => {
    btn.addEventListener("click", () => {
      const f = el("native-id-form");
      if (f) { f.elements.q.value = btn.dataset.nativeId; f.elements.kind.value = "auto"; }
      runNativeId(btn.dataset.nativeId, "auto");
    });
  });

  async function runNativeNet(target) {
    showStatus("#native-net-status", `Querying native RDAP / DNS / ASN for ${target}…`);
    const out = el("native-net-result");
    try {
      const data = await query("/api/native-osint/net", { target });
      out.replaceChildren();
      out.append(
        badge(`${data.kind.toUpperCase()} · ${data.infrastructure_classification || data.corroboration_status}`, "info"),
        element("pre", JSON.stringify(data, null, 2), "code-block"),
      );
      out.hidden = false;
      showStatus("#native-net-status", "");
    } catch (err) { showStatus("#native-net-status", err.message); }
  }

  el("native-net-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    runNativeNet(new FormData(ev.currentTarget).get("target"));
  });
  document.querySelectorAll("[data-native-net]").forEach(btn => {
    btn.addEventListener("click", () => {
      const f = el("native-net-form");
      if (f) f.elements.target.value = btn.dataset.nativeNet;
      runNativeNet(btn.dataset.nativeNet);
    });
  });

  async function refreshLocalSnapshots() {
    if (!localServer) return;
    const box = el("local-snap-list");
    if (!box) return;
    try {
      const data = await query("/api/native-osint/snapshots");
      box.replaceChildren();
      const snaps = data.snapshots || [];
      if (!snaps.length) {
        box.append(element("p", "No local snapshots captured yet.", "desk-note"));
        return;
      }
      const { container, body } = makeTable(["Captured UTC", "Title / URL", "HTTP", "Raw SHA-256"]);
      for (const s of snaps.slice(0, 12)) {
        const tr = element("tr");
        cell(tr, (s.captured_at || "").slice(0, 19), "mono xs");
        cell(tr, s.title || s.url, "small");
        cell(tr, badge(String(s.http_status), s.http_status === 200 ? "ok" : "warn"));
        cell(tr, (s.raw_sha256 || "").slice(0, 14) + "…", "mono xs");
        body.append(tr);
      }
      box.append(container);
    } catch { /* ignore */ }
  }

  el("local-snap-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const url = new FormData(ev.currentTarget).get("url");
    showStatus("#local-snap-status", `Capturing immutable local snapshot of ${url}…`);
    try {
      const resp = await fetch("/api/native-osint/snapshot", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ url }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Snapshot failed.");
      showStatus("#local-snap-status", `Captured (${data.byte_length} bytes) · Raw SHA-256: ${data.raw_sha256.slice(0, 16)}…`);
      refreshLocalSnapshots();
    } catch (err) { showStatus("#local-snap-status", err.message); }
  });

  el("wallet-feed-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = new FormData(ev.currentTarget);
    showStatus("#feed-status", "Fetching & classifying finalized activity across wallets…");
    const out = el("wallet-feed-result");
    try {
      const data = await query("/api/feed", {
        ...(fd.get("addresses") ? { addresses: fd.get("addresses") } : {}),
        action: fd.get("action") || "all",
        min_sol: fd.get("min_sol") || "0",
      });
      out.replaceChildren();
      const evs = data.events || [];
      if (!evs.length) {
        out.append(element("p", `Scanned ${data.wallets_scanned} wallet(s) — no matching '${data.action_filter}' events.`, "desk-note"));
      } else {
        const { container, body } = makeTable(["Slot", "Wallet", "Class", "Protocol", "SOL Vol", "Receipt"]);
        for (const row of evs) {
          const tr = element("tr");
          cell(tr, integer.format(row.slot), "mono numeric");
          const wBtn = element("button", row.wallet_label, "data-link mono xs"); wBtn.type = "button";
          wBtn.addEventListener("click", () => window.Casebook.openWallet(row.wallet));
          cell(tr, wBtn);
          cell(tr, badge(row.action_type, row.action_type === "bridge" ? "warn" : (row.action_type === "defi" ? "info" : "neutral")));
          cell(tr, row.protocol, "small");
          cell(tr, row.sol_volume ? row.sol_volume.toFixed(4) : "—", "mono numeric");
          const txBtn = element("button", short(row.signature) + " ↗", "data-link mono xs"); txBtn.type = "button";
          txBtn.addEventListener("click", () => window.Casebook.openTrace(row.signature));
          cell(tr, txBtn);
          body.append(tr);
        }
        out.append(container);
      }
      showStatus("#feed-status", `Loaded ${evs.length} classified event(s) across ${data.wallets_scanned} wallet(s).`);
    } catch (err) { showStatus("#feed-status", err.message); }
  });

  /* ========================================================================
     7. PHASE 2 UI: EXPLOIT SCORECARD (LEAN 4), WALLET CLUSTERING & BREAKOUT MONITORS
     ======================================================================== */
  async function runScorecard(sigsRaw) {
    if (!localServer) { showStatus("#scorecard-status", "Start scripts/serve.py locally."); return; }
    showStatus("#scorecard-status", "Aggregating atomic SOL/SPL deltas and verifying sums in Lean 4…");
    const out = el("scorecard-result");
    try {
      const resp = await fetch("/api/exploit-scorecard", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ signatures: sigsRaw }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Scorecard failed.");
      out.replaceChildren();
      const kpis = element("div", undefined, "kpi-strip");
      kpis.append(
        metricCard("Transactions", String(data.transaction_count), data.slot_range ? `Slots ${data.slot_range[0]}–${data.slot_range[1]}` : "—"),
        metricCard("Flash-Loan Lenders", (data.flash_loan_protocols_detected || []).join(", ") || "None detected", "Observed programs"),
        metricCard("Jito MEV Tips", `${data.totals?.jito_mev_tips_sol || "0"} SOL`, `Fees: ${data.totals?.network_fees_sol || "0"} SOL`),
        metricCard("Lean 4 Proofs", `${(data.lean_proofs || []).filter(p => p.status === "verified").length} / ${(data.lean_proofs || []).length}`, "Casebook.signedSumVerifiedIff"),
      );
      out.append(kpis);
      if (data.lean_proofs?.length) {
        const sealRow = element("div", undefined, "step-timeline");
        for (const p of data.lean_proofs) {
          sealRow.append(element("span", `${p.status === "verified" ? "✓" : "?"} ${p.claim}: ${p.verified_value_ui}`, "step-pill " + (p.status === "verified" ? "proof" : "")));
        }
        out.append(sealRow);
      }
      if (data.mint_supply_breakdowns?.length) {
        const { container, body } = makeTable(["Asset", "Supply Event", "Net Supply Delta", "Gross Debits", "Gross Credits"]);
        for (const m of data.mint_supply_breakdowns) {
          const tr = element("tr");
          cell(tr, m.symbol);
          cell(tr, badge(m.supply_event, m.supply_event === "net_burn" ? "bad" : (m.supply_event === "conserved_transfer" ? "ok" : "info")));
          cell(tr, m.net_supply_delta_ui, "mono numeric");
          cell(tr, m.gross_debits_ui, "mono numeric");
          cell(tr, m.gross_credits_ui, "mono numeric");
          body.append(tr);
        }
        out.append(element("h4", "Token Supply Conservation & Burns", "small-heading"), container);
      }
      if (data.participants?.length) {
        const { container, body } = makeTable(["Role", "Participant", "Net SOL", "Net Token Deltas"]);
        for (const p of data.participants.slice(0, 12)) {
          const tr = element("tr");
          cell(tr, badge(p.role, p.role === "initiator_or_extractor" ? "bad" : (p.role === "drained_pool_or_vault" ? "warn" : "neutral")));
          const btn = element("button", p.label ? `${p.label} (${short(p.address)})` : short(p.address), "data-link mono xs");
          btn.type = "button";
          btn.addEventListener("click", () => window.Casebook.openWallet(p.address));
          cell(tr, btn);
          cell(tr, p.sol_delta, "mono numeric");
          const toks = Object.values(p.token_deltas || {}).map(t => `${t.delta_ui} ${t.symbol}`).join(" · ") || "—";
          cell(tr, toks, "mono xs wrap");
          body.append(tr);
        }
        out.append(element("h4", "Ranked Participant Net Flows", "small-heading"), container);
      }
      out.hidden = false;
      showStatus("#scorecard-status", "");
    } catch (err) { showStatus("#scorecard-status", err.message); }
  }

  el("scorecard-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    runScorecard(new FormData(ev.currentTarget).get("signatures"));
  });

  async function runCluster(addrsRaw) {
    if (!localServer) { showStatus("#cluster-status", "Start scripts/serve.py locally."); return; }
    showStatus("#cluster-status", "Analyzing upgrade authorities, SOL funders, fee payers & cohorts…");
    const out = el("cluster-result");
    try {
      const resp = await fetch("/api/cluster", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ addresses: addrsRaw }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Cluster analysis failed.");
      out.replaceChildren();
      const topBar = element("div", undefined, "head-actions");
      topBar.style.marginBottom = "10px";
      topBar.append(badge(`${data.clusters?.length || 0} Cluster(s)`, "info"), badge(`${data.links?.length || 0} Link(s)`, "neutral"));
      if (data.graph?.nodes?.length) {
        const openG = element("button", "Open Cluster on Investigate Canvas ↗", "btn secondary xs");
        openG.type = "button";
        openG.addEventListener("click", () => {
          window.Casebook.openGraph();
          window.CasebookGraph?.loadCaseObject({
            id: "cluster-" + Date.now(), title: `Entity Cluster (${data.cohort_size} addresses)`,
            summary: data.methodology_note, status: "open", graph: data.graph, items: [],
          });
        });
        topBar.append(openG);
      }
      out.append(topBar);
      if (data.clusters?.length) {
        const { container, body } = makeTable(["Cluster", "Highest Proof Tier", "Size", "Members"]);
        for (const c of data.clusters) {
          const tr = element("tr");
          cell(tr, c.cluster_id, "mono");
          cell(tr, badge(c.highest_evidence_tier, c.highest_evidence_tier === "cryptographic_proof" ? "ok" : (c.highest_evidence_tier === "strong_lead" ? "warn" : "neutral")));
          cell(tr, String(c.size), "mono numeric");
          cell(tr, (c.members || []).map(short).join(" · "), "mono xs wrap");
          body.append(tr);
        }
        out.append(container);
      }
      if (data.links?.length) {
        const { container, body } = makeTable(["Signal", "Tier", "Score", "Detail"]);
        for (const l of data.links) {
          const tr = element("tr");
          cell(tr, l.signal, "mono xs");
          cell(tr, badge(l.tier, l.tier === "cryptographic_proof" ? "ok" : (l.cluster_eligible ? "warn" : "neutral")));
          cell(tr, String(l.confidence), "mono numeric");
          cell(tr, l.detail, "small");
          body.append(tr);
        }
        out.append(element("h4", "Observed Evidence Links", "small-heading"), container);
      }
      out.append(element("p", data.methodology_note || "", "desk-note"));
      out.hidden = false;
      showStatus("#cluster-status", "");
    } catch (err) { showStatus("#cluster-status", err.message); }
  }

  el("cluster-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    runCluster(new FormData(ev.currentTarget).get("addresses"));
  });

  let daemonRunning = false;

  async function refreshMonitors() {
    if (!localServer) return;
    try {
      const [mData, aData] = await Promise.all([query("/api/monitors"), query("/api/monitors/alerts")]);
      const d = mData.daemon || {};
      daemonRunning = Boolean(d.running);
      const badgeEl = el("daemon-status-badge");
      const toggleBtn = el("daemon-toggle-btn");
      if (badgeEl) {
        badgeEl.textContent = daemonRunning ? `Daemon: Running (${d.interval_seconds}s)` : "Daemon: Stopped";
        badgeEl.className = "badge " + (daemonRunning ? "ok" : "neutral");
      }
      if (toggleBtn) toggleBtn.textContent = daemonRunning ? "Stop Daemon" : "Start Daemon";

      const mBox = el("monitors-table");
      if (mBox) {
        mBox.replaceChildren();
        const rows = mData.monitors || [];
        if (!rows.length) mBox.append(element("p", "No active monitors yet. Add a Solana wallet/program or EVM wallet above to watch for breakouts or upgrades.", "desk-note"));
        else {
          const { container, body } = makeTable(["Chain", "Kind", "Label", "Address", "Last Checked", ""]);
          for (const m of rows) {
            const tr = element("tr");
            cell(tr, badge(m.chain.toUpperCase(), m.chain === "solana" ? "info" : "warn"));
            cell(tr, m.kind, "xs");
            cell(tr, m.label || "—", "small");
            cell(tr, short(m.address), "mono xs");
            cell(tr, m.last_checked_at ? m.last_checked_at.slice(0, 19) : "Pending", "mono xs");
            const del = element("button", "×", "btn ghost xs"); del.type = "button";
            del.addEventListener("click", async () => {
              await fetch("/api/monitors?id=" + encodeURIComponent(m.id), { method: "DELETE" });
              refreshMonitors();
            });
            cell(tr, del);
            body.append(tr);
          }
          mBox.append(container);
        }
      }

      const aBox = el("monitor-alerts-table");
      if (aBox) {
        aBox.replaceChildren();
        const alerts = aData.alerts || [];
        if (!alerts.length) aBox.append(element("p", "No alerts triggered yet.", "desk-note"));
        else {
          const { container, body } = makeTable(["Time UTC", "Severity", "Type", "Entity", "Summary"]);
          for (const a of alerts) {
            const tr = element("tr");
            cell(tr, (a.detected_at || "").slice(0, 19), "mono xs");
            cell(tr, badge(a.severity, a.severity === "high" ? "bad" : "warn"));
            cell(tr, a.alert_type, "mono xs");
            cell(tr, a.label || short(a.address), "small");
            cell(tr, a.summary, "small");
            body.append(tr);
          }
          aBox.append(container);
        }
      }
    } catch { /* ignore */ }
  }

  el("monitor-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    const fd = Object.fromEntries(new FormData(ev.currentTarget).entries());
    try {
      const resp = await fetch("/api/monitors", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(fd),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to save monitor.");
      ev.currentTarget.reset();
      window.Casebook.toast(`Monitoring ${short(data.address)} (${data.chain})`);
      refreshMonitors();
    } catch (err) { showStatus("#monitors-status", err.message); }
  });

  el("monitors-poll-btn")?.addEventListener("click", async () => {
    showStatus("#monitors-status", "Polling all active Solana & EVM monitors…");
    try {
      const resp = await fetch("/api/monitors/poll", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({}),
      });
      const data = await resp.json();
      showStatus("#monitors-status", `Checked ${data.monitors_checked} monitor(s) · ${data.new_alerts_count} new alert(s).`);
      refreshMonitors();
    } catch (err) { showStatus("#monitors-status", err.message); }
  });

  el("daemon-toggle-btn")?.addEventListener("click", async () => {
    try {
      await fetch("/api/monitors/daemon", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ action: daemonRunning ? "stop" : "start", interval: 60 }),
      });
      refreshMonitors();
    } catch (err) { showStatus("#monitors-status", err.message); }
  });

  /* ========================================================================
     8. STANDALONE ANALYST PANELS: TX SIMULATOR, PROTOCOL DISCOVERY, SOCIAL POST INTAKE
     ======================================================================== */
  function kvCard(label, value) {
    const box = element("div", undefined, "kpi-card");
    box.append(element("span", label, "kpi-label"), element("strong", value == null || value === "" ? "—" : String(value), "mono small wrap"));
    return box;
  }

  function rawDetails(data) {
    const d = element("details");
    d.append(element("summary", "Raw JSON", "small muted"), element("pre", JSON.stringify(data, null, 2), "code-block"));
    return d;
  }

  function addressChip(addr, chain) {
    const b = element("button", short(addr), "chip mono");
    b.type = "button";
    b.title = addr;
    b.addEventListener("click", () => {
      if (chain === "evm") window.Casebook.openMultichain(addr, "ethereum");
      else window.Casebook.smartInspect(addr);
    });
    return b;
  }

  el("simulate-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (!localServer) { showStatus("#simulate-status", "Start scripts/serve.py locally."); return; }
    const out = el("simulate-result");
    out.hidden = true;
    const tx = String(new FormData(ev.currentTarget).get("tx_base64") || "").trim();
    showStatus("#simulate-status", "Simulating against Solana mainnet (no broadcast)…");
    try {
      const resp = await fetch("/api/simulate", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ tx_base64: tx }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Simulation failed.");
      out.replaceChildren();
      const grid = element("div", undefined, "intel-kv-grid");
      grid.append(
        kvCard("Result", data.success ? "Success" : "Error"),
        kvCard("Slot", data.slot != null ? integer.format(data.slot) : "—"),
        kvCard("Compute Units", data.units_consumed != null ? integer.format(data.units_consumed) : "—"),
      );
      out.append(badge(data.success ? "Simulation succeeded" : "Simulation returned an error", data.success ? "ok" : "bad"), grid);
      if (data.err) out.append(element("pre", JSON.stringify(data.err, null, 2), "code-block"));
      if (data.logs?.length) out.append(element("div", "Program logs", "small-heading"), element("pre", data.logs.join("\n"), "code-block"));
      out.hidden = false;
      showStatus("#simulate-status", "");
    } catch (err) { showStatus("#simulate-status", err.message); }
  });

  el("protocol-disc-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (!localServer) { showStatus("#protocol-disc-status", "Start scripts/serve.py locally."); return; }
    const q = String(new FormData(ev.currentTarget).get("query") || "").trim();
    if (!q) return;
    const out = el("protocol-disc-result");
    out.hidden = true;
    showStatus("#protocol-disc-status", `Searching DefiLlama and GitHub for ${q}…`);
    try {
      const data = await query("/api/incident/protocol", { query: q });
      out.replaceChildren();
      const matches = data.matches || [];
      if (!matches.length && !(data.github_repos || []).length) {
        out.append(element("p", `No protocol matches for "${q}".`, "desk-note"));
      }
      for (const m of matches.slice(0, 3)) {
        const head = element("div", undefined, "panel-head");
        head.style.padding = "8px 0";
        head.style.background = "transparent";
        head.append(element("strong", m.name || m.slug || "Protocol", "small"), m.url ? sourceLink(m.url, "Site ↗") : element("span"));
        const tvl7 = (m.recent_tvl_7d || []).map(p => (p && typeof p === "object") ? p.totalLiquidityUSD : p).filter(v => typeof v === "number");
        const first = tvl7[0], last = tvl7[tvl7.length - 1];
        const delta = first && last ? (((last - first) / first) * 100).toFixed(1) + "%" : "—";
        const grid = element("div", undefined, "intel-kv-grid");
        grid.append(
          kvCard("Latest TVL", typeof m.latest_tvl_usd === "number" ? fmtUsd(m.latest_tvl_usd) : "—"),
          kvCard("7d TVL change", delta),
          kvCard("Chains", (m.chains || []).join(", ")),
          kvCard("X handle", m.twitter ? "@" + m.twitter : "—"),
        );
        out.append(head, grid);
      }
      const sol = data.candidate_solana_addresses || [];
      const evm = data.candidate_evm_addresses || [];
      if (sol.length || evm.length) {
        out.append(element("div", "Candidate addresses (verify on-chain before relying on them)", "small-heading"));
        const row = element("div", undefined, "intel-chip-row");
        for (const c of sol) row.append(addressChip(c.address, "solana"));
        for (const c of evm) row.append(addressChip(c.address, "evm"));
        out.append(row);
      }
      if ((data.github_repos || []).length) {
        out.append(element("div", "GitHub repositories", "small-heading"));
        const row = element("div", undefined, "intel-chip-row");
        for (const r of data.github_repos) row.append(sourceLink(r.html_url, `${r.full_name}${r.stars != null ? " ★" + r.stars : ""} ↗`));
        out.append(row);
      }
      const ask = element("button", "Ask Anadu to investigate", "btn secondary xs");
      ask.type = "button";
      ask.addEventListener("click", () => window.Casebook.askAnadu(`Investigate the protocol ${q}: verify its programs and vaults on-chain and check for recent abnormal outflows.`));
      out.append(element("p", data.caveat || "", "muted xs"), ask, rawDetails(data));
      out.hidden = false;
      showStatus("#protocol-disc-status", data.errors?.length ? `Partial coverage: ${data.errors.join("; ")}` : "");
    } catch (err) { showStatus("#protocol-disc-status", err.message); }
  });

  el("social-post-form")?.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (!localServer) { showStatus("#social-post-status", "Start scripts/serve.py locally."); return; }
    const url = String(new FormData(ev.currentTarget).get("url") || "").trim();
    if (!url) return;
    const out = el("social-post-result");
    out.hidden = true;
    showStatus("#social-post-status", "Fetching public post…");
    try {
      const data = await query("/api/incident/social", { url });
      const leads = data.leads || {};
      out.replaceChildren();
      const grid = element("div", undefined, "intel-kv-grid");
      grid.append(
        kvCard("Author", `${data.author || ""} ${data.handle || ""}`.trim()),
        kvCard("Posted", data.created_at || "—"),
        kvCard("Incident time (UTC)", leads.around_utc_guess || "—"),
        kvCard("Record SHA-256", (data.record_sha256 || "").slice(0, 16) + "…"),
      );
      out.append(grid, element("p", data.text || "", "intel-post-text"));
      const addrs = [...(leads.solana_addresses || []), ...(leads.solana_signatures || []), ...(leads.evm_addresses || []), ...(leads.evm_txs || [])];
      if (addrs.length) {
        out.append(element("div", "Addresses and transactions in the post", "small-heading"));
        const row = element("div", undefined, "intel-chip-row");
        for (const a of addrs) row.append(addressChip(a, a.startsWith("0x") ? "evm" : "solana"));
        out.append(row);
      }
      if ((leads.handles || []).length || (leads.candidate_protocols || []).length) {
        const row = element("div", undefined, "intel-chip-row");
        for (const h of leads.handles || []) row.append(badge(h, "neutral"));
        for (const p of leads.candidate_protocols || []) {
          const b = element("button", `Discover ${p}`, "chip");
          b.type = "button";
          b.addEventListener("click", () => {
            const f = el("protocol-disc-form");
            if (f) { f.elements.query.value = p; f.requestSubmit(); }
          });
          row.append(b);
        }
        out.append(row);
      }
      const ask = element("button", "Open in Anadu", "btn secondary xs");
      ask.type = "button";
      ask.addEventListener("click", () => window.Casebook.askAnadu(`Investigate this incident post: ${url}`));
      out.append(element("p", data.caveat || "", "muted xs"), ask, rawDetails(data));
      out.hidden = false;
      showStatus("#social-post-status", "");
    } catch (err) { showStatus("#social-post-status", err.message); }
  });

  /* ========================================================================
     10. SOLANA TRENCH & TEAM-BUNDLE SCANNER (/api/trench-scan)
     ======================================================================== */
  async function runTrenchScan(mint) {
    const clean = String(mint || "").trim();
    if (!clean) return;
    const inp = el("trench-mint-input");
    if (inp) inp.value = clean;
    if (!localServer) { showStatus("#trench-status", "Start scripts/serve.py locally."); return; }
    const out = el("trench-result");
    out.hidden = true;
    showStatus("#trench-status", "Scanning mint authorities, bonding curve, slot-0 team bundles, shared SOL funders, CEX links, and Lean 4 sum proof…");
    try {
      const data = await query("/api/trench-scan", { mint: clean });
      out.replaceChildren();
      const v = data.verdict || {};
      const s = data.safety || {};
      const l = data.launch || {};
      const b = data.bundling || {};
      const tone = v.risk_level === "CRITICAL" ? "bad" : (v.risk_level === "HIGH" ? "bad" : (v.risk_level === "MODERATE" ? "warn" : "ok"));

      const head = element("div", undefined, "panel-head");
      head.style.padding = "0 0 12px 0";
      const left = element("div");
      const titleRow = element("div", undefined, "head-actions");
      titleRow.append(
        badge(`${v.risk_level || "CHECKED"} · ${v.risk_score ?? 0}/100`, tone),
        badge(data.venue || "Solana", "info"),
        badge(data.token_program || "SPL Token", data.token_program === "Token-2022" ? "warn" : "neutral"),
      );
      left.append(titleRow, element("p", v.plain_summary || "", "small"));
      const actions = element("div", undefined, "head-actions");
      const graphBtn = element("button", "Load onto Flow Canvas", "btn secondary xs");
      graphBtn.type = "button";
      graphBtn.addEventListener("click", () => {
        if (window.CasebookGraph?.loadCase) {
          window.CasebookGraph.loadCase({
            title: `Trench Scan · ${short(clean)}`,
            graph: data.graph || { nodes: [], edges: [], memos: [] },
            items: [],
          });
          selectView("investigate");
          window.Casebook?.toast?.("Loaded Trench bundle graph onto Live Flow Canvas");
        }
      });
      const askBtn = element("button", "Ask Anadu", "btn primary xs");
      askBtn.type = "button";
      askBtn.addEventListener("click", () => window.Casebook.askAnadu(
        `Analyze Solana token CA ${clean}: explain whether team wallets bundled slot-0 buys, trace the deployer and shared SOL funders, check CEX links, and verify bundled supply in Lean 4.`
      ));
      actions.append(graphBtn, askBtn);
      head.append(left, actions);
      out.append(head);

      const kpis = element("div", undefined, "kpi-strip");
      kpis.append(
        metricCard("Bundled Supply", `${b.bundled_supply_pct ?? 0}%`, `${b.bundled_wallet_count ?? 0} bundled · ${b.slot_0_buyer_count ?? 0} slot-0`),
        metricCard("Top-10 Non-Curve", `${s.top10_non_curve_supply_pct ?? 0}%`, s.mint_authority ? "Mint Active ⚠" : "Mint Revoked"),
        metricCard("Shared Funder Rings", String((b.shared_funder_rings || []).length), `${l.jito_tipped_early_txs ?? 0} Jito early tx(s)`),
        metricCard("Lean 4 Bundle Sum", b.lean_sum_proof?.status || "none", b.lean_sum_proof?.theorem || "Casebook.signedSumVerifiedIff"),
      );
      out.append(kpis);

      const cg = data.coingecko_market;
      if (cg && cg.status === "ok") {
        const fmtUsd = n => {
          if (n == null || !Number.isFinite(Number(n))) return "—";
          const v = Number(n);
          if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
          if (v >= 1e6) return `$${(v / 1e6).toFixed(2)}M`;
          if (v >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
          if (v >= 1) return `$${v.toFixed(2)}`;
          return `$${v.toPrecision(4)}`;
        };
        const cgHead = element("div", undefined, "head-actions");
        cgHead.style.justifyContent = "space-between";
        cgHead.style.marginTop = "10px";
        cgHead.append(
          element("h4", `CoinGecko Onchain Market · ${cg.symbol || cg.name || short(clean)}`, "small-heading"),
          sourceLink("https://www.coingecko.com/en/api", "Powered by CoinGecko API ↗"),
        );
        const cgGrid = element("div", undefined, "kpi-strip");
        const topPool = (cg.top_pools || [])[0];
        cgGrid.append(
          metricCard("Price (USD)", fmtUsd(cg.price_usd), cg.symbol || "Solana SPL"),
          metricCard("DEX Pool Liquidity", fmtUsd(cg.total_reserve_usd), cg.liquidity_to_fdv_pct != null ? `${cg.liquidity_to_fdv_pct}% of FDV` : "CoinGecko Onchain"),
          metricCard("FDV / Market Cap", fmtUsd(cg.fdv_usd || cg.market_cap_usd), topPool?.dex ? `Top DEX: ${topPool.dex}` : "Live valuation"),
          metricCard("24h DEX Volume", fmtUsd(cg.volume_24h_usd), topPool?.price_change_24h_pct != null ? `24h: ${topPool.price_change_24h_pct >= 0 ? "+" : ""}${topPool.price_change_24h_pct.toFixed(1)}%` : "Onchain pools"),
        );
        out.append(cgHead, cgGrid);
      }

      const safetyGrid = element("div", undefined, "intel-kv-grid");
      safetyGrid.append(
        kvCard("Mint Authority", s.mint_authority ? short(s.mint_authority) + " (ACTIVE)" : "Revoked"),
        kvCard("Freeze Authority", s.freeze_authority ? short(s.freeze_authority) + " (ACTIVE)" : "Revoked"),
        kvCard("Token-2022 Traps", (s.risky_token2022_extensions || []).length ? s.risky_token2022_extensions.join(", ") : "None detected"),
        kvCard("Deployer", l.deployer ? short(l.deployer) : "Not in scanned window"),
        kvCard("Creation Slot / UTC", l.creation_slot ? `${l.creation_slot} · ${l.creation_time_utc || ""}` : "—"),
        kvCard("Bonding Curve", data.bonding_curve ? short(data.bonding_curve) : "None / Non-Pump.fun"),
      );
      out.append(safetyGrid);

      if ((v.red_flags || []).length) {
        out.append(element("h4", `Detected Risk Signals (${v.red_flags.length})`, "small-heading"));
        const ul = element("ul", undefined, "bullet-list");
        for (const rf of v.red_flags) ul.append(element("li", rf, "small"));
        out.append(ul);
      }

      if ((b.bundled_wallets || []).length) {
        const { container, body } = makeTable(["Wallet", "Slot +", "Supply %", "SOL Spent", "Jito", "Signals"]);
        for (const bw of b.bundled_wallets) {
          const tr = element("tr");
          cell(tr, addressChip(bw.wallet, "solana"));
          cell(tr, `+${bw.slot_offset}`, "mono numeric");
          cell(tr, `${bw.supply_pct}%`, "mono numeric");
          cell(tr, `${bw.sol_spent} SOL`, "mono numeric");
          cell(tr, bw.jito_tipped ? badge("Jito", "warn") : "—");
          cell(tr, (bw.reasons || []).join(", "), "mono xs");
          body.append(tr);
        }
        out.append(element("h4", `Bundled / Early Coordinated Wallets (${b.bundled_wallets.length})`, "small-heading"), container);
      }

      if ((b.shared_funder_rings || []).length) {
        const { container, body } = makeTable(["Shared SOL Funder", "Funded Wallets", "Count"]);
        for (const r of b.shared_funder_rings) {
          const tr = element("tr");
          cell(tr, addressChip(r.funder, "solana"));
          const wrap = element("div", undefined, "intel-chip-row");
          for (const fw of r.funded_wallets || []) wrap.append(addressChip(fw, "solana"));
          cell(tr, wrap);
          cell(tr, String(r.count), "mono numeric");
          body.append(tr);
        }
        out.append(element("h4", "Shared SOL Funder Rings", "small-heading"), container);
      }

      const cexFunding = data.cex_links?.funding_sources || [];
      if (cexFunding.length) {
        const { container, body } = makeTable(["Exchange", "Role", "Funded Wallet", "Funder Address"]);
        for (const cf of cexFunding) {
          const tr = element("tr");
          cell(tr, badge(cf.exchange, "info"));
          cell(tr, cf.is_deployer ? "Deployer Funding" : (cf.role || "Hot Wallet"));
          cell(tr, addressChip(cf.wallet, "solana"));
          cell(tr, addressChip(cf.funder, "solana"));
          body.append(tr);
        }
        out.append(element("h4", "CEX Funding Links", "small-heading"), container);
      }

      out.append(element("p", data.evidence_note || "", "muted xs"), rawDetails(data));
      out.hidden = false;
      showStatus("#trench-status", "");
    } catch (err) {
      showStatus("#trench-status", err.message);
    }
  }

  el("trench-form")?.addEventListener("submit", ev => {
    ev.preventDefault();
    const mint = String(new FormData(ev.currentTarget).get("mint") || "").trim();
    runTrenchScan(mint);
  });

  /* ========================================================================
     11. SOLANA ON-CHAIN INSCRIPTION (SPL Memo v2 + Arweave/Irys)
     ======================================================================== */
  async function loadInscriptionManifest() {
    if (!localServer) { showStatus("#inscribe-status", "Start scripts/serve.py locally."); return; }
    const out = el("inscribe-result");
    showStatus("#inscribe-status", "Computing SHA-256 digests, Arweave/Irys manifest, and Solana SPL Memo v2 chunks…");
    try {
      const data = await query("/api/agent/inscription-manifest");
      out.replaceChildren();
      const irys = data.arweave_irys || {};
      const memoRaw = data.solana_memo_raw || {};
      const arts = data.artifacts || {};

      const kpis = element("div", undefined, "kpi-strip");
      kpis.append(
        metricCard("Arweave / Irys (SOL)", `~$${irys.estimated_storage_usd ?? 1.8}`, "LoRA weights + Lean kernel + Memo pointer"),
        metricCard("SPL Memo v2 · Raw Bytes", `${memoRaw.total_transactions ?? 0} txs`, `~${memoRaw.estimated_base_fee_sol ?? 0} SOL base fees`),
        metricCard("Lossless Round-Trip", memoRaw.roundtrip_verified ? "VERIFIED ✓" : "CHECK", "zlib + Base64 + SHA-256"),
        metricCard("Lean 4 Kernel", `${arts.lean_kernel?.size_bytes ?? 0} B`, `sha256:${String(arts.lean_kernel?.sha256 || "").slice(0, 12)}…`),
      );
      out.append(kpis);

      const kvGrid = element("div", undefined, "intel-kv-grid");
      const memoProgCard = kvCard("SPL Memo v2 Program (Mainnet)", "");
      const memoProgVal = memoProgCard.querySelector(".intel-kv-value") || memoProgCard.lastElementChild;
      if (memoProgVal) {
        memoProgVal.replaceChildren(
          sourceLink(
            data.memo_program_url || `https://explorer.solana.com/address/${data.memo_program}`,
            `${short(data.memo_program || "")} ↗`,
          ),
        );
      }
      kvGrid.append(
        kvCard("Manifest SHA-256", short(data.manifest_sha256 || "")),
        memoProgCard,
        kvCard("Lean Kernel Chunks", `${memoRaw.lean_kernel?.chunk_count ?? 0} tx (${memoRaw.lean_kernel?.compressed_bytes ?? 0} B zlib)`),
        kvCard("Anadu Brain Spec Chunks", `${memoRaw.brain_spec?.chunk_count ?? 0} tx (${arts.brain_spec?.tool_count ?? 0} tools)`),
      );
      out.append(kvGrid);

      const actions = element("div", undefined, "head-actions");
      actions.style.marginTop = "10px";
      const txLogWrap = element("div", undefined, "stack");
      txLogWrap.id = "inscribe-tx-log";
      txLogWrap.style.marginTop = "10px";

      async function inscribeFrames(frames, label) {
        const wallet = window.CasebookAuth?.getWallet?.();
        if (!wallet) {
          window.CasebookAuth?.openWalletModal?.();
          showStatus("#inscribe-status", "Connect your Solana wallet first, then click Sign & Inscribe again.");
          return;
        }
        txLogWrap.replaceChildren();
        const { container, body } = makeTable(["Frame", "Status", "Solana Mainnet Receipt"]);
        txLogWrap.append(element("h4", `On-Chain Inscription Receipts (${label})`, "small-heading"), container);

        for (let i = 0; i < frames.length; i++) {
          const item = frames[i];
          const tr = element("tr");
          cell(tr, item.label, "mono xs");
          const stCell = element("td");
          stCell.append(badge("Building tx…", "info"));
          const linkCell = element("td", "—", "mono xs");
          tr.append(stCell, linkCell);
          body.append(tr);
          try {
            showStatus("#inscribe-status", `Preparing ${item.label} (${i + 1}/${frames.length}) — approve in your wallet…`);
            const txResp = await fetch("/api/agent/inscription-tx", {
              method: "POST",
              headers: (window.CasebookAuth?.authHeaders || (h => h))({ "Content-Type": "application/json", Accept: "application/json" }),
              body: JSON.stringify({ payer: wallet, memo_utf8: item.memo }),
            });
            const txData = await txResp.json();
            if (!txResp.ok) throw new Error(txData.error || "Failed to build unsigned Memo tx.");
            stCell.replaceChildren(badge("Awaiting wallet…", "warn"));
            const sent = await window.CasebookAuth.signAndSendMemoTx(txData.unsigned_tx_base64);
            stCell.replaceChildren(badge("Inscribed ✓", "ok"));
            linkCell.replaceChildren(sourceLink(sent.explorer_url, `${short(sent.signature)} ↗`));
            window.Casebook?.toast?.(`Inscribed ${item.label} on Solana mainnet!`);
          } catch (err) {
            stCell.replaceChildren(badge("Stopped", "bad"));
            linkCell.textContent = err?.message || "Cancelled";
            showStatus("#inscribe-status", err?.message || "Inscription stopped.");
            return;
          }
        }
        showStatus("#inscribe-status", `Successfully inscribed ${frames.length} SPL Memo v2 transaction(s) on Solana mainnet.`);
      }

      const anchorBtn = element("button", "Sign & Inscribe Anchor Memo (1 tx)", "btn primary xs");
      anchorBtn.type = "button";
      anchorBtn.setAttribute("data-tip", "Sign 1 Solana SPL Memo v2 tx (~0.000005 SOL) anchoring Anadu's SHA-256 manifest + Lean 4 digest on mainnet");
      anchorBtn.addEventListener("click", async () => {
        anchorBtn.disabled = true;
        try {
          const anchorMemo = `CB2|anadu|${String(data.manifest_sha256 || "").slice(0, 16)}|lean:${String(arts.lean_kernel?.sha256 || "").slice(0, 12)}|tools:${arts.brain_spec?.tool_count || 29}|txs:${memoRaw.total_transactions || 17}`;
          await inscribeFrames([{ label: "Anchor 1/1", memo: anchorMemo }], "Manifest Anchor");
        } finally {
          anchorBtn.disabled = false;
        }
      });

      const leanChunks = memoRaw.lean_kernel?.chunks || [];
      const leanBtn = element("button", `Inscribe Lean 4 Kernel (${leanChunks.length} txs)`, "btn secondary xs");
      leanBtn.type = "button";
      leanBtn.setAttribute("data-tip", "Inscribe the full compressed proofs/Casebook.lean source directly onto Solana mainnet via SPL Memo v2");
      leanBtn.addEventListener("click", async () => {
        leanBtn.disabled = true;
        try {
          await inscribeFrames(
            leanChunks.map(c => ({ label: `Lean ${c.index}/${c.total}`, memo: c.memo_utf8 })),
            "Lean 4 Kernel Raw Bytes",
          );
        } finally {
          leanBtn.disabled = false;
        }
      });

      const dlIrys = element("button", "Download Arweave Manifest (.json)", "btn ghost xs");
      dlIrys.type = "button";
      dlIrys.addEventListener("click", () => {
        const blob = new Blob([JSON.stringify(irys, null, 2)], { type: "application/json;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "anadu-arweave-irys-manifest.json";
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        window.Casebook?.toast?.("Downloaded Arweave/Irys manifest");
      });
      const cpMemo = element("button", "Copy SPL Memo v2 Frames", "btn ghost xs");
      cpMemo.type = "button";
      cpMemo.addEventListener("click", () => {
        const allFrames = [
          ...(memoRaw.lean_kernel?.chunks || []).map(c => c.memo_utf8),
          ...(memoRaw.brain_spec?.chunks || []).map(c => c.memo_utf8),
        ].join("\n");
        window.Casebook?.copyText?.(allFrames, `Copied ${memoRaw.total_transactions} Solana SPL Memo v2 frames`);
      });
      actions.append(anchorBtn, leanBtn, dlIrys, cpMemo);
      out.append(actions, txLogWrap);

      // Live Solana Mainnet Inscription Verifier (zero simulation — queries finalized RPC directly)
      const verifyBox = element("form", undefined, "inline-form");
      verifyBox.style.marginTop = "14px";
      const sigInput = document.createElement("input");
      sigInput.type = "text";
      sigInput.placeholder = "Verify on-chain: paste finalized Solana tx signature(s), comma-separated…";
      sigInput.setAttribute("aria-label", "Solana transaction signature(s) to verify");
      sigInput.style.flex = "1";
      const verifyBtn = element("button", "Verify On-Chain", "btn secondary xs");
      verifyBtn.type = "submit";
      verifyBox.append(sigInput, verifyBtn);
      const verifyOut = element("div", undefined, "stack");
      verifyOut.style.marginTop = "8px";

      verifyBox.addEventListener("submit", async ev => {
        ev.preventDefault();
        const sigs = sigInput.value.trim();
        if (!sigs) { showStatus("#inscribe-status", "Paste one or more finalized Solana mainnet tx signatures."); return; }
        verifyBtn.disabled = true;
        showStatus("#inscribe-status", "Fetching finalized SPL Memo v2 transaction(s) directly from Solana mainnet RPC…");
        try {
          const res = await query("/api/agent/inscription-verify", { signatures: sigs });
          verifyOut.replaceChildren();
          const summary = element("div", undefined, "head-actions");
          summary.append(
            badge(res.verified ? "ON-CHAIN MATCH VERIFIED ✓" : "ON-CHAIN MEMO DECODED", res.verified ? "ok" : "warn"),
            element("span", `${res.transactions_checked} finalized Solana tx(s) checked`, "muted xs"),
          );
          const { container, body } = makeTable(["Signature", "Slot", "Signer", "On-Chain SPL Memo v2"]);
          for (const tx of res.transactions || []) {
            const tr = element("tr");
            cell(tr, sourceLink(tx.explorer_url, `${short(tx.signature)} ↗`), "mono xs");
            cell(tr, String(tx.slot ?? "—"), "mono numeric");
            cell(tr, short(tx.signer || "—"), "mono xs");
            cell(tr, (tx.memos || []).join(" · ").slice(0, 88), "mono xs");
            body.append(tr);
          }
          verifyOut.append(summary, container);
          showStatus("#inscribe-status", res.verified ? "On-chain Solana inscription matches local Lean 4 & manifest digests." : "Decoded finalized SPL Memo v2 transaction(s) from Solana mainnet.");
        } catch (err) {
          showStatus("#inscribe-status", err.message);
        } finally {
          verifyBtn.disabled = false;
        }
      });
      out.append(element("h4", "Verify Finalized Solana Inscription (Live Mainnet RPC)", "small-heading"), verifyBox, verifyOut);

      const previewFrames = (memoRaw.lean_kernel?.chunks || []).slice(0, 3);
      if (previewFrames.length) {
        const { container, body } = makeTable(["Frame", "Kind", "Bytes", "Memo UTF-8 Preview"]);
        for (const fr of previewFrames) {
          const tr = element("tr");
          cell(tr, `${fr.index}/${fr.total}`, "mono numeric");
          cell(tr, badge(fr.kind, "info"));
          cell(tr, `${fr.bytes} B`, "mono numeric");
          cell(tr, String(fr.memo_utf8 || "").slice(0, 76) + "…", "mono xs");
          body.append(tr);
        }
        out.append(element("h4", "SPL Memo v2 Frame Preview (Lean 4 Kernel)", "small-heading"), container);
      }

      out.append(element("p", data.note || "", "muted xs"), rawDetails(data));
      out.hidden = false;
      showStatus("#inscribe-status", "");
    } catch (err) {
      showStatus("#inscribe-status", err.message);
    }
  }

  el("inscribe-build-btn")?.addEventListener("click", () => loadInscriptionManifest());

  window.CasebookIntel = {
    runMultichain,
    runBridgeAgg,
    runScorecard,
    runCluster,
    runTrenchScan,
    loadInscriptionManifest,
    ensureMonitorsLoaded: refreshMonitors,
    ensureSqlLoaded: loadSqlPresets,
    ensureOsintLoaded() {
      loadOsintProviders();
      refreshLocalSnapshots();
      refreshOsintRecords();
      refreshLabelsAndWatchlists();
    },
  };
})();
