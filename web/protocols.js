"use strict";

(() => {
  const el = id => document.getElementById(id);
  const { monoNode, badge, copyButton, fmtUsd } = window.Casebook;

  function kv(title, valueNodeOrText) {
    const box = element("div", undefined, "kv-box");
    box.append(element("span", title));
    const strong = element("strong");
    if (valueNodeOrText instanceof Node) strong.append(valueNodeOrText);
    else strong.textContent = valueNodeOrText ?? "—";
    strong.setAttribute("translate", "no");
    box.append(strong);
    return box;
  }

  /* ========================================================================
     1. TRANSACTION & CPI TRACER (/api/trace + offline fallback)
     ======================================================================== */
  let traceReq = 0;

  async function runTrace(signature, program = "", useCaptured = false) {
    const req = ++traceReq;
    el("trace-sig-input").value = signature || "";
    el("trace-prog-input").value = program || "";
    const out = el("trace-result");
    out.hidden = true;
    showStatus("#trace-status", useCaptured ? "Loading captured PumpSwap receipt…" : "Tracing outer instructions, CPI stack, program IDLs, and Lean 4 lamport totals…");
    try {
      const data = useCaptured
        ? reference
        : await query("/api/trace", { signature, program });
      if (req !== traceReq) return;
      if (!data) throw new Error("Receipt data is unavailable.");
      paintTrace(data, useCaptured);
      showStatus("#trace-status", "");
      out.hidden = false;
    } catch (err) {
      if (req === traceReq) showStatus("#trace-status", err.message);
    }
  }

  function paintTrace(data, isLegacyReceipt = false) {
    const out = el("trace-result");
    out.replaceChildren();

    // Top summary strip
    const headerPanel = element("section", undefined, "panel");
    const headActions = element("div", undefined, "head-actions");
    const askBtn = element("button", "Ask Anadu", "btn primary compact");
    askBtn.type = "button";
    askBtn.addEventListener("click", () => window.Casebook.askAnadu(`Explain this Solana transaction, its CPI execution path, balance changes, and Lean 4 checks: ${data.signature}`));
    headActions.append(
      askBtn,
      badge(data.success ? "Finalized · Success" : "Finalized · Failed", data.success ? "ok" : "bad"),
      copyButton(data.signature, "Copy Sig"),
      sourceLink(data.source, "Explorer ↗"),
    );
    headerPanel.append(panelTitle(
      short(data.signature),
      `Slot ${integer.format(data.slot)} · ${fmtTime(data.time)}${data.transaction_version != null ? ` · tx ${typeof data.transaction_version === "number" ? "v" + data.transaction_version : data.transaction_version}` : ""}`,
      headActions,
    ));

    const strip = element("div", undefined, "kpi-strip");
    strip.style.padding = "12px 16px";
    strip.style.margin = "0";
    const bc = data.balance_check || { status: "unavailable" };
    const bcTone = bc.status === "reconciled" ? "ok" : bc.status === "different" ? "bad" : "warn";
    const feeCard = element("div", undefined, "kpi-card");
    feeCard.append(
      element("span", "Network Fee", "kpi-label"),
      monoNode("strong", data.fee_lamports ? `${integer.format(BigInt(data.fee_lamports))} lamports` : (data.balance_totals?.fee ? `${integer.format(BigInt(data.balance_totals.fee))} lamports` : "—"), "kpi-value"),
      element("span", "Paid by account #0", "kpi-sub"),
    );
    const leanCard = element("div", undefined, "kpi-card");
    leanCard.append(
      element("span", "Lean 4 Balance Proof", "kpi-label"),
      badge(bc.status === "reconciled" ? "Reconciled" : bc.status === "different" ? "Mismatch" : "Unavailable", bcTone),
      element("span", bc.theorem || bc.reason || "Casebook.nativeBalancesReconcileIff", "kpi-sub mono"),
    );
    const ixCard = element("div", undefined, "kpi-card");
    const ixCount = (data.instructions || data.transfers || []).length;
    ixCard.append(
      element("span", isLegacyReceipt ? "Decoded Transfers" : "Instructions (Outer + CPI)", "kpi-label"),
      monoNode("strong", String(ixCount), "kpi-value"),
      element("span", `${(data.invoked_programs || []).length || "—"} invoked programs`, "kpi-sub"),
    );
    const covCard = element("div", undefined, "kpi-card");
    const cov = data.coverage || {};
    covCard.append(
      element("span", "Trace Coverage", "kpi-label"),
      badge(cov.lookup_addresses === "resolved" ? "ALT Resolved" : isLegacyReceipt ? "Captured" : (cov.lookup_addresses || "Basic"), cov.lookup_addresses === "resolved" ? "ok" : "neutral"),
      element("span", cov.inner_instructions ? `CPI: ${cov.inner_instructions} · Logs: ${(data.logs || []).length}` : "Captured receipt", "kpi-sub"),
    );
    strip.append(feeCard, leanCard, ixCard, covCard);
    headerPanel.append(strip);
    out.append(headerPanel);

    if (isLegacyReceipt) {
      const panel = element("section", undefined, "panel");
      panel.append(panelTitle("Captured Transfers", "Offline PumpSwap example receipt."));
      const { container, body } = makeTable(["Path", "From", "To", "Asset", "Amount"]);
      for (const t of data.transfers || []) {
        const tr = element("tr");
        cell(tr, t.path, "mono");
        cell(tr, short(t.source), "mono");
        cell(tr, short(t.destination), "mono");
        cell(tr, short(t.asset), "mono");
        cell(tr, amount(t), "mono numeric");
        body.append(tr);
      }
      panel.append(container);
      out.append(panel);
      return;
    }

    // Invoked programs bar
    if (data.invoked_programs?.length) {
      const progPanel = element("section", undefined, "panel");
      progPanel.append(panelTitle("Invoked Programs & Interface Binding", "Click any program to inspect its deployment, Anchor IDL, and verified source in Program Lab."));
      const { container, body } = makeTable(["Program", "Interface @ Tx Slot", "Deployment Slot", "Revision", "Action"]);
      for (const pid of data.invoked_programs) {
        const prof = data.programs?.[pid] || {};
        const tr = element("tr");
        const pBtn = monoNode("button", short(pid), "data-link");
        pBtn.type = "button";
        pBtn.title = pid;
        pBtn.addEventListener("click", () => window.Casebook.openProgram(pid));
        cell(tr, pBtn);
        const status = prof.trace_interface || "unavailable";
        const tone = status === "published" ? "ok" : status.includes("predates") || status.includes("shares") ? "warn" : "neutral";
        cell(tr, badge(status, tone));
        cell(tr, prof.deployment?.slot != null ? integer.format(prof.deployment.slot) : "Native / N/A", "mono numeric");
        cell(tr, prof.revision || "—", "mono");
        cell(tr, copyButton(pid, "Copy"));
        body.append(tr);
      }
      progPanel.append(container);
      out.append(progPanel);
    }

    // Nested CPI Execution Tree
    const cpiPanel = element("section", undefined, "panel");
    cpiPanel.append(panelTitle("CPI Execution Tree", "Expand any instruction to inspect decoded Anchor roles, arguments, raw base58 data, and RPC parsed fields."));
    const list = element("div", undefined, "cpi-list");
    for (const ix of data.instructions || []) {
      const depth = Math.max(1, ix.stack_height || (ix.path.includes(".") ? 2 : 1));
      const item = element("details", undefined, "cpi-item" + (depth > 1 ? " cpi-nested" : ""));
      item.style.setProperty("--depth", String(depth - 1));
      const summary = element("summary", undefined, "cpi-summary");
      const left = element("div", undefined, "cpi-left");
      left.append(element("span", "#" + ix.path, "cpi-path"));
      const progBadge = monoNode("button", short(ix.program), "data-link");
      progBadge.type = "button";
      progBadge.title = ix.program;
      progBadge.addEventListener("click", e => { e.preventDefault(); e.stopPropagation(); window.Casebook.openProgram(ix.program); });
      left.append(progBadge);
      if (ix.decoded?.instruction) left.append(element("span", ix.decoded.instruction, "cpi-action"));
      else if (ix.rpc_parsed?.type) left.append(element("span", ix.rpc_parsed.type, "cpi-action"));
      else left.append(element("span", "raw instruction", "muted small mono"));
      summary.append(left);

      const right = element("div", undefined, "head-actions");
      if (ix.parent) right.append(badge("parent #" + ix.parent, "neutral"));
      const iface = data.programs?.[ix.program]?.trace_interface;
      if (iface === "receipt_predates_deployment") right.append(badge("Pre-upgrade receipt", "warn"));
      if (ix.decoded) right.append(badge("Anchor IDL", "ok"));
      else if (ix.rpc_parsed) right.append(badge("RPC parsed", "info"));
      summary.append(right);
      item.append(summary);

      const body = element("div", undefined, "cpi-body");
      if (ix.decoded?.roles?.length) {
        const { container, body: tbody } = makeTable(["#", "Declared Role", "Account Address", "Optional"]);
        for (const r of ix.decoded.roles) {
          const tr = element("tr");
          cell(tr, String(r.index), "mono");
          cell(tr, r.role, "mono");
          cell(tr, r.address ? monoNode("button", r.address, "data-link wrap") : "—");
          if (r.address) tr.querySelector("button").addEventListener("click", () => window.Casebook.openWallet(r.address));
          cell(tr, r.optional ? "Yes" : "No");
          tbody.append(tr);
        }
        body.append(element("h3", "Decoded Account Roles", "small-heading"), container);
      } else if (ix.accounts?.length) {
        const { container, body: tbody } = makeTable(["Index", "Account", "Signer", "Writable", "Origin"]);
        for (const a of ix.accounts) {
          const tr = element("tr");
          cell(tr, String(a.index), "mono");
          const aBtn = a.address ? monoNode("button", short(a.address), "data-link") : element("span", "Unresolved", "muted");
          if (a.address) { aBtn.type = "button"; aBtn.title = a.address; aBtn.addEventListener("click", () => window.Casebook.openWallet(a.address)); }
          cell(tr, aBtn);
          cell(tr, a.signer ? badge("Signer", "ok") : "—");
          cell(tr, a.writable ? badge("Writable", "info") : "Readonly");
          cell(tr, a.origin || "—", "mono");
          tbody.append(tr);
        }
        body.append(element("h3", "Instruction Accounts", "small-heading"), container);
      }
      if (ix.decoded?.arguments) {
        body.append(element("h3", "Decoded Arguments", "small-heading"), element("pre", JSON.stringify(ix.decoded.arguments, null, 2), "code-block"));
      }
      if (ix.rpc_parsed) {
        body.append(element("h3", "RPC Parsed Payload", "small-heading"), element("pre", JSON.stringify(ix.rpc_parsed, null, 2), "code-block"));
      }
      if (ix.data_base58) {
        body.append(element("h3", "Raw Base58 Data", "small-heading"), element("pre", ix.data_base58, "code-block"));
      }
      item.append(body);
      list.append(item);
    }
    cpiPanel.append(list);
    out.append(cpiPanel);

    // Balance Changes (SOL + Tokens)
    const balGrid = element("div", undefined, "two-col-grid");
    const nativePanel = element("section", undefined, "panel");
    nativePanel.append(panelTitle("Native SOL Balance Deltas", `${(data.balance_changes?.native || []).length} accounts changed`));
    if (data.balance_changes?.native?.length) {
      const { container, body } = makeTable(["#", "Account", "Delta (lamports)", "After (lamports)"]);
      for (const n of data.balance_changes.native) {
        const tr = element("tr");
        cell(tr, String(n.index), "mono");
        const b = monoNode("button", short(n.address), "data-link");
        b.type = "button"; b.title = n.address;
        b.addEventListener("click", () => window.Casebook.openWallet(n.address));
        cell(tr, b);
        const deltaBig = BigInt(n.delta_lamports);
        cell(tr, (deltaBig > 0n ? "+" : "") + integer.format(deltaBig), "mono numeric " + (deltaBig >= 0n ? "pos" : "neg"));
        cell(tr, integer.format(BigInt(n.after_lamports)), "mono numeric");
        body.append(tr);
      }
      nativePanel.append(container);
    } else {
      nativePanel.append(element("p", "No native lamport changes recorded.", "desk-note"));
    }

    const tokPanel = element("section", undefined, "panel");
    tokPanel.append(panelTitle("SPL & Token-2022 Balance Deltas", `${(data.balance_changes?.tokens || []).length} token account changes`));
    if (data.balance_changes?.tokens?.length) {
      const { container, body } = makeTable(["Owner / Account", "Mint", "Delta (atomic)", "Decimals"]);
      for (const t of data.balance_changes.tokens) {
        const tr = element("tr");
        const owner = t.owner_after || t.owner_before || t.address;
        const b = monoNode("button", short(owner), "data-link");
        b.type = "button"; b.title = owner;
        b.addEventListener("click", () => window.Casebook.openWallet(owner));
        cell(tr, b);
        cell(tr, short(t.mint), "mono").title = t.mint;
        const deltaStr = t.delta_atomic ?? "—";
        const cls = deltaStr.startsWith("-") ? "neg" : deltaStr !== "—" ? "pos" : "muted";
        cell(tr, (deltaStr !== "—" && !deltaStr.startsWith("-") ? "+" : "") + deltaStr, "mono numeric " + cls);
        cell(tr, String(t.decimals_after ?? t.decimals_before ?? "—"), "mono numeric");
        body.append(tr);
      }
      tokPanel.append(container);
    } else {
      tokPanel.append(element("p", "No SPL or Token-2022 balance changes recorded.", "desk-note"));
    }
    balGrid.append(nativePanel, tokPanel);
    out.append(balGrid);

    // Program Logs
    if (data.logs?.length) {
      const logPanel = element("section", undefined, "panel");
      const det = element("details");
      const sum = element("summary", `Program Execution Logs (${data.logs.length} lines)`, "panel-head");
      sum.style.cursor = "pointer";
      det.append(sum, element("pre", data.logs.join("\n"), "code-block"));
      logPanel.append(det);
      out.append(logPanel);
    }
  }

  el("trace-form")?.addEventListener("submit", e => {
    e.preventDefault();
    const sig = el("trace-sig-input").value.trim();
    const prog = (el("trace-prog-input")?.value || "").trim();
    window.Casebook.openTrace(sig, prog);
  });
  el("trace-ex-pumpswap")?.addEventListener("click", () => {
    if (reference) runTrace(reference.signature, "", !localServer);
  });
  document.querySelectorAll("[data-trace-sig]").forEach(b => {
    b.addEventListener("click", () => window.Casebook.openTrace(b.dataset.traceSig));
  });

  /* ========================================================================
     2. PROGRAM & PROTOCOL LAB (/api/program)
     ======================================================================== */
  let programReq = 0;

  async function runProgram(programId) {
    const req = ++programReq;
    el("program-input").value = programId;
    const out = el("program-result");
    out.hidden = true;
    showStatus("#program-status", "Reading deployment metadata, executable hash, OtterSec verified build, and on-chain Anchor IDL…");
    try {
      const [profile, attr] = await Promise.all([
        query("/api/program", { program: programId }),
        query("/api/attribution", { address: programId }).catch(() => null),
      ]);
      if (req !== programReq) return;
      paintProgram(profile, attr);
      showStatus("#program-status", "");
      out.hidden = false;
    } catch (err) {
      if (req === programReq) showStatus("#program-status", err.message);
    }
  }

  function paintProgram(profile, attr) {
    const out = el("program-result");
    out.replaceChildren();
    const dep = profile.deployment || {};
    const vs = profile.verified_source || {};
    const iface = profile.interface || {};

    const top = element("section", undefined, "panel");
    const badges = element("div", undefined, "head-actions");
    const askProg = element("button", "Ask Anadu", "btn primary compact");
    askProg.type = "button";
    askProg.addEventListener("click", () => window.Casebook.askAnadu(`Audit this Solana program's deployment, upgrade authority, Anchor IDL, and verified build: ${profile.program}`));
    badges.append(askProg);
    if (attr?.label) badges.append(badge(`${attr.label.entity} · ${attr.label.role}`, "info"));
    badges.append(
      badge(profile.revision || "observed", profile.revision === "deployment_changed" ? "warn" : "ok"),
      badge(vs.status === "verified" ? "OtterSec Verified Build" : `Source: ${vs.status || "unverified"}`, vs.status === "verified" ? "ok" : "warn"),
      copyButton(profile.program, "Copy Program ID"),
      sourceLink(profile.source, "Explorer ↗"),
    );
    top.append(panelTitle(short(profile.program), `Finalized snapshot @ slot ${integer.format(profile.context_slot)}`, badges));

    const grid = element("div", undefined, "kv-grid");
    grid.style.padding = "14px 16px";
    const authNode = dep.upgrade_authority
      ? (() => { const b = monoNode("button", dep.upgrade_authority, "data-link wrap"); b.type = "button"; b.addEventListener("click", () => window.Casebook.openWallet(dep.upgrade_authority)); return b; })()
      : "Immutable / None";
    grid.append(
      kv("Loader", dep.loader || "—"),
      kv("Deployment State & Slot", `${dep.state || "—"} ${dep.slot != null ? "@ slot " + integer.format(dep.slot) : ""}`),
      kv("Upgrade Authority", authNode),
      kv("ProgramData Account", dep.programdata || "—"),
      kv("Executable SHA-256", dep.executable_sha256 || "—"),
      kv("Verified Commit", vs.pinned_source ? sourceLink(vs.pinned_source, (vs.commit || "").slice(0, 12) + " ↗") : (vs.reason || "Not matched")),
    );
    top.append(grid);
    out.append(top);

    // Anchor IDL Explorer
    const idlPanel = element("section", undefined, "panel");
    const instructions = iface.definition?.instructions || [];
    idlPanel.append(panelTitle(
      `Anchor IDL Explorer (${instructions.length} instructions)`,
      iface.reason || `Status: ${iface.status} · Binding: ${iface.binding}${iface.sha256 ? " · SHA-256 " + iface.sha256.slice(0, 12) : ""}`,
      badge(iface.status, iface.status === "published" ? "ok" : iface.status === "needs_review" ? "warn" : "neutral"),
    ));
    if (instructions.length) {
      const searchBar = element("div", undefined, "idl-search");
      const searchInput = element("input");
      searchInput.type = "search";
      searchInput.placeholder = "Filter instructions by name or account role…";
      searchBar.append(searchInput);
      const gridWrap = element("div", undefined, "idl-grid");

      function drawIdl(term = "") {
        gridWrap.replaceChildren();
        const q = term.trim().toLowerCase();
        const matched = instructions.filter(ix => !q || ix.name?.toLowerCase().includes(q)
          || JSON.stringify(ix.accounts || []).toLowerCase().includes(q));
        if (!matched.length) { gridWrap.append(element("p", "No instructions match that filter.", "muted small")); return; }
        for (const ix of matched) {
          const card = element("details", undefined, "idl-card");
          const sum = element("summary");
          sum.append(monoNode("span", ix.name), badge(`${(ix.accounts || []).length} accounts · ${(ix.args || []).length} args`, "neutral"));
          card.append(sum);
          const body = element("div", undefined, "idl-card-body");
          if (ix.discriminator) body.append(element("div", "Discriminator: [" + ix.discriminator.join(", ") + "]", "mono xs muted"));
          if (ix.accounts?.length) {
            body.append(element("h3", "Accounts", "small-heading"), element("pre", JSON.stringify(ix.accounts, null, 2), "code-block"));
          }
          if (ix.args?.length) {
            body.append(element("h3", "Arguments", "small-heading"), element("pre", JSON.stringify(ix.args, null, 2), "code-block"));
          }
          card.append(body);
          gridWrap.append(card);
        }
      }
      searchInput.addEventListener("input", () => drawIdl(searchInput.value));
      drawIdl();
      idlPanel.append(searchBar, gridWrap);
    } else {
      idlPanel.append(element("p", "No on-chain Anchor IDL account found (non-Anchor or native program). Verified source or raw bytecode is required for decoding.", "desk-note"));
    }
    out.append(idlPanel);

    // Upgrade & IDL diffs
    if (profile.upgrade_diffs?.length) {
      const diffPanel = element("section", undefined, "panel");
      diffPanel.append(panelTitle("Observed Upgrade & IDL Diffs", `${profile.upgrade_diffs.length} transition(s) detected across recorded snapshots`));
      const { container, body } = makeTable(["Slots", "Code Changed", "Authority Changed", "IDL Diff"]);
      for (const d of profile.upgrade_diffs) {
        const tr = element("tr");
        cell(tr, `${integer.format(d.from_slot)} → ${integer.format(d.to_slot)}`, "mono");
        cell(tr, badge(d.code_changed ? "Binary Upgraded" : "Same Binary", d.code_changed ? "warn" : "neutral"));
        cell(tr, badge(d.authority_changed ? "Authority Changed" : "Unchanged", d.authority_changed ? "bad" : "neutral"));
        const idlSummary = d.interface_diff
          ? `+${d.interface_diff.added_instructions.length} / -${d.interface_diff.removed_instructions.length} / ~${d.interface_diff.changed_instructions.length} ix`
          : d.interface_changed ? "IDL hash changed" : "Unchanged";
        cell(tr, badge(idlSummary, d.interface_changed ? "info" : "neutral"));
        body.append(tr);
      }
      diffPanel.append(container);
      out.append(diffPanel);
    }

    // Upgrade observation history
    if (profile.history?.length) {
      const histPanel = element("section", undefined, "panel");
      histPanel.append(panelTitle("Recorded Deployment Observations (SQLite)", `${profile.history.length} recorded snapshots in ~/.casebook/programs.sqlite3`));
      const { container, body } = makeTable(["First Observed Slot", "Last Observed Slot", "Deploy Slot", "Executable SHA-256", "IDL Status"]);
      for (const h of profile.history) {
        const tr = element("tr");
        cell(tr, integer.format(h.first_observed_slot), "mono numeric");
        cell(tr, integer.format(h.last_observed_slot), "mono numeric");
        cell(tr, h.deployment?.slot != null ? integer.format(h.deployment.slot) : "—", "mono numeric");
        cell(tr, short(h.deployment?.executable_sha256 || "—"), "mono");
        cell(tr, badge(h.interface?.status || "—", h.interface?.status === "published" ? "ok" : "neutral"));
        body.append(tr);
      }
      histPanel.append(container);
      out.append(histPanel);
    }
  }

  el("program-form").addEventListener("submit", e => {
    e.preventDefault();
    const pid = el("program-input").value.trim();
    if (pid) window.Casebook.openProgram(pid);
  });
  document.querySelectorAll("[data-program-id]").forEach(b => {
    b.addEventListener("click", () => window.Casebook.openProgram(b.dataset.programId));
  });

  /* ========================================================================
     2B. UNIVERSAL ACCOUNT & PDA STATE DECODER (/api/account)
     ======================================================================== */
  let accountReq = 0;

  async function runAccountDecode(address) {
    const req = ++accountReq;
    el("account-input").value = address;
    const out = el("account-result");
    out.hidden = true;
    showStatus("#account-status", "Fetching finalized account bytes and decoding native, Token-2022, or Anchor PDA state…");
    try {
      const data = await query("/api/account", { address });
      if (req !== accountReq) return;
      paintAccountDecode(data);
      showStatus("#account-status", "");
      out.hidden = false;
    } catch (err) {
      if (req === accountReq) showStatus("#account-status", err.message);
    }
  }

  function paintAccountDecode(data) {
    const out = el("account-result");
    out.replaceChildren();
    if (!data.exists) {
      out.append(element("p", `Account ${data.address} does not exist at finalized slot ${integer.format(data.slot)}.`, "muted small"));
      return;
    }
    const grid = element("div", undefined, "kv-grid");
    const ownerNode = data.owner ? (() => {
      const b = monoNode("button", short(data.owner), "data-link");
      b.type = "button"; b.title = data.owner;
      b.addEventListener("click", () => window.Casebook.openProgram(data.owner));
      return b;
    })() : "—";
    grid.append(
      kv("Account", short(data.address)),
      kv("Owner Program", ownerNode),
      kv("Finalized Slot", integer.format(data.slot)),
      kv("Lamports", integer.format(BigInt(data.lamports))),
      kv("Data Size", `${integer.format(data.data_length)} bytes`),
      kv("Executable", data.executable ? "Yes (Program)" : "No (State / Data)"),
    );
    out.append(grid);

    if (data.builtin) {
      const b = data.builtin;
      const head = element("div", undefined, "head-actions");
      head.append(badge(`Built-in Decoder · ${b.kind}`, "ok"));
      if (b.extensions?.length) head.append(badge(`${b.extensions.length} Token-2022 extension(s)`, "info"));
      out.append(head, element("pre", JSON.stringify(b, null, 2), "code-block"));
    }
    if (data.decoded_account) {
      const d = data.decoded_account;
      const head = element("div", undefined, "head-actions");
      const tone = d.status === "decoded" ? "ok" : "warn";
      head.append(
        badge(`Anchor PDA · ${d.account || d.status}`, tone),
        d.discriminator ? badge(`disc ${d.discriminator}`, "neutral") : element("span"),
        d.trailing_bytes ? badge(`${d.trailing_bytes} trailing bytes`, "neutral") : element("span"),
      );
      out.append(head, element("pre", JSON.stringify(d.fields ?? d, null, 2), "code-block"));
    }
    if (!data.builtin && !data.decoded_account) {
      out.append(element("p", "System-owned or raw unparsed account with no Anchor PDA match.", "muted small"));
    }
  }

  el("account-form").addEventListener("submit", e => {
    e.preventDefault();
    const addr = el("account-input").value.trim();
    if (addr) runAccountDecode(addr);
  });
  document.querySelectorAll("[data-account-id]").forEach(b => {
    b.addEventListener("click", () => runAccountDecode(b.dataset.accountId));
  });

  /* ========================================================================
     3. BRIDGE & LAUNCH FORENSICS (/api/bridge & /api/launch)
     ======================================================================== */
  el("bridge-ex-cctp").addEventListener("click", () => {
    const f = el("bridge-form");
    f.elements.signature.value = "3GeJZJuhF4Gmm2vxuZNvAtN9hcneimAvuLQ6wDa934WA4YQZSg5HkJeWG1BTVATiVQWs8vFhk5hDD4B9MGeaBj89";
    f.elements.destination.value = "";
    f.elements.first.value = "";
    f.elements.last.value = "";
  });

  el("bridge-form").addEventListener("submit", async e => {
    e.preventDefault();
    const form = e.currentTarget;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    const out = el("bridge-result");
    out.hidden = true;
    showStatus("#bridge-status", "Verifying Solana CCTP V2 transmitter receipt and Circle Iris attestation…");
    try {
      const fd = Object.fromEntries(new FormData(form).entries());
      const data = await query("/api/bridge", fd);
      out.replaceChildren(panelTitle(
        `${data.protocol} · ${data.status}`,
        `Source slot ${integer.format(data.source_slot)} · Transmitter paths: ${(data.transmitter_paths || []).join(", ")}`,
        sourceLink(data.source, "Solana Tx ↗"),
      ));
      const { container, body } = makeTable(["Domain", "Attestation", "Status", "Nonce", "Destination"]);
      for (const m of data.messages || []) {
        const tr = element("tr");
        cell(tr, m.destination_domain != null ? String(m.destination_domain) : "—", "mono");
        cell(tr, badge(m.attestation_status || "unknown", m.attestation_status === "complete" ? "ok" : "warn"));
        cell(tr, badge(m.status, m.status === "paired" ? "ok" : m.status === "source_message" ? "info" : "warn"));
        cell(tr, short(m.nonce || "—"), "mono");
        cell(tr, m.destination ? sourceLink(m.destination.source, `${m.destination.chain} #${m.destination.block} ↗`) : "Not paired");
        body.append(tr);
      }
      if (data.messages?.length) out.append(container);
      else out.append(element("p", "No Circle Iris V2 messages returned for this signature yet.", "desk-note"));
      showStatus("#bridge-status", "");
      out.hidden = false;
    } catch (err) {
      showStatus("#bridge-status", err.message);
    } finally {
      submit.disabled = false;
    }
  });

  el("launch-form").addEventListener("submit", async e => {
    e.preventDefault();
    const form = e.currentTarget;
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    const out = el("launch-result");
    out.hidden = true;
    showStatus("#launch-status", "Scanning finalized launch window and computing coordination signals…");
    try {
      const fd = Object.fromEntries(new FormData(form).entries());
      const data = await query("/api/launch", fd);
      out.replaceChildren(panelTitle(
        `${data.acquisitions.length} acquisitions · ${data.coordination_signals.length} signals`,
        `Slots ${integer.format(data.start_slot)}–${integer.format(data.end_slot)} · Anchor: ${data.anchor_kind} · Bundle membership: ${data.coverage.bundle_membership}`,
        sourceLink(data.anchor, "Anchor Tx ↗"),
      ));
      if (data.coordination_signals.length) {
        const { container, body } = makeTable(["Signal", "Shared Value", "Owners", "Evidence"]);
        for (const s of data.coordination_signals) {
          const tr = element("tr");
          cell(tr, badge(s.signal, "warn"));
          cell(tr, short(String(s.value)), "mono");
          cell(tr, `${s.owners.length} wallets`, "mono");
          cell(tr, `${s.evidence.length} receipts`, "mono");
          body.append(tr);
        }
        out.append(element("h3", "Observed Coordination Signals (Leads Only)", "small-heading desk-note"), container);
      }
      if (data.acquisitions.length) {
        const { container, body } = makeTable(["Slot", "Owner", "Gain (atomic)", "Fee Payer", "Receipt"]);
        for (const a of data.acquisitions) {
          const tr = element("tr");
          cell(tr, integer.format(a.slot), "mono numeric");
          cell(tr, monoNode("button", short(a.owner), "data-link")).querySelector("button").addEventListener("click", () => window.Casebook.openWallet(a.owner));
          cell(tr, a.gain_atomic, "mono numeric pos");
          cell(tr, short(a.payer), "mono");
          cell(tr, monoNode("button", "Trace ↗", "data-link")).querySelector("button").addEventListener("click", () => window.Casebook.openTrace(a.signature));
          body.append(tr);
        }
        out.append(container);
      } else {
        out.append(element("p", "No net token acquisitions found in the scanned window.", "desk-note"));
      }
      showStatus("#launch-status", "");
      out.hidden = false;
    } catch (err) {
      showStatus("#launch-status", err.message);
    } finally {
      submit.disabled = false;
    }
  });

  /* ========================================================================
     4. ANADU INVESTIGATOR CHAT & EVIDENCE LAB
     ======================================================================== */
  const sessionEvidence = [];
  const chatHistory = [];
  let activeThreadId = null;
  let savedThreads = [];
  let savedCasesCache = [];
  let attachedCaseFile = null;
  let attachedImageLead = null;
  const DRAFT_KEY_PREFIX = "casebook-anadu-active-thread-v1:";
  const VISITED_KEY = "casebook-visited-v1";

  const TOOL_META = {
    trace: { label: "Solana CPI", tone: "cyan", icon: "layers" },
    program: { label: "Program IDL", tone: "violet", icon: "cpu" },
    source: { label: "Verified Source", tone: "violet", icon: "code" },
    account: { label: "Anchor PDA", tone: "violet", icon: "box" },
    history: { label: "Wallet History", tone: "cyan", icon: "clock" },
    archive: { label: "Token Archive", tone: "cyan", icon: "archive" },
    portfolio: { label: "Portfolio", tone: "emerald", icon: "wallet" },
    attribution: { label: "Attribution", tone: "amber", icon: "tag" },
    bridge: { label: "CCTP Bridge", tone: "amber", icon: "bridge" },
    bridge_agg: { label: "5-Bridge Agg", tone: "amber", icon: "bridge" },
    launch: { label: "Launch Cohort", tone: "rose", icon: "rocket" },
    trench_scan: { label: "Trench Scanner", tone: "rose", icon: "radar" },
    multichain: { label: "Multi-Chain", tone: "cyan", icon: "globe" },
    pnl: { label: "Cost-Basis PnL", tone: "emerald", icon: "chart" },
    auto_trace: { label: "Auto-Trace BFS", tone: "cyan", icon: "git" },
    graph: { label: "Flow Graph", tone: "cyan", icon: "git" },
    cluster: { label: "Clustering", tone: "violet", icon: "cluster" },
    scorecard: { label: "Scorecard", tone: "rose", icon: "shield" },
    feed: { label: "Wallet Feed", tone: "cyan", icon: "pulse" },
    impersonator: { label: "Spoof & Delegate", tone: "rose", icon: "alert" },
    web_archive: { label: "Wayback CDX", tone: "amber", icon: "globe" },
    web_snapshot: { label: "Web Snapshot", tone: "amber", icon: "globe" },
    social_post: { label: "Social Post", tone: "cyan", icon: "pulse" },
    protocol_discovery: { label: "Protocol Lookup", tone: "violet", icon: "radar" },
    net_intel: { label: "RDAP / ASN", tone: "amber", icon: "radar" },
    identity: { label: "SNS / ENS ID", tone: "emerald", icon: "user" },
    sql: { label: "SQL Studio", tone: "violet", icon: "db" },
    osint: { label: "OSINT Hub", tone: "amber", icon: "radar" },
    lean4: { label: "Lean 4 Proof", tone: "emerald", icon: "check" },
    _default: { label: "Live Tool", tone: "cyan", icon: "spark" },
  };

  function getToolMeta(toolName) {
    const key = String(toolName || "").toLowerCase().trim();
    return TOOL_META[key] || { ...TOOL_META._default, label: key || "Tool" };
  }

  function createToolIcon(toolName, size = 14) {
    const meta = getToolMeta(toolName);
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("fill", "none");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("tool-ico");
    svg.dataset.tone = meta.tone;

    const add = (tag, attrs) => {
      const node = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      if (!attrs.fill) {
        node.setAttribute("stroke", "currentColor");
        node.setAttribute("stroke-width", "1.4");
        node.setAttribute("stroke-linecap", "round");
        node.setAttribute("stroke-linejoin", "round");
      }
      svg.append(node);
    };

    switch (meta.icon) {
      case "layers":
        add("path", { d: "M8 2L14 5.2L8 8.4L2 5.2L8 2Z" });
        add("path", { d: "M2 8.2L8 11.4L14 8.2" });
        add("path", { d: "M2 11.2L8 14.4L14 11.2" });
        break;
      case "cpu":
        add("rect", { x: 4, y: 4, width: 8, height: 8, rx: 1.5 });
        add("path", { d: "M6 1.8V4M10 1.8V4M6 12v2.2M10 12v2.2M1.8 6H4M1.8 10H4M12 6h2.2M12 10h2.2" });
        break;
      case "code":
        add("path", { d: "M5.5 4.5L2 8l3.5 3.5M10.5 4.5L14 8l-3.5 3.5M9 3.5L7 12.5" });
        break;
      case "box":
        add("path", { d: "M8 1.8L13.5 4.9v6.2L8 14.2L2.5 11.1V4.9L8 1.8Z" });
        add("path", { d: "M2.5 4.9L8 8l5.5-3.1M8 8v6.2" });
        break;
      case "clock":
        add("circle", { cx: 8, cy: 8, r: 6 });
        add("path", { d: "M8 4.6V8l2.4 1.6" });
        break;
      case "archive":
        add("rect", { x: 2, y: 2.5, width: 12, height: 3, rx: 1 });
        add("path", { d: "M3 5.5v7.5a1 1 0 001 1h8a1 1 0 001-1V5.5M6.2 8.8h3.6" });
        break;
      case "wallet":
        add("rect", { x: 2, y: 3.5, width: 12, height: 9.5, rx: 1.8 });
        add("path", { d: "M10.5 8.2h3.5M11 8.2h.1" });
        break;
      case "tag":
        add("path", { d: "M2.5 8.2V3a.8.8 0 01.8-.8h5.2L14 7.7 8.3 13.4 2.5 8.2Z" });
        add("circle", { cx: 5.5, cy: 5.5, r: 0.9, fill: "currentColor" });
        break;
      case "bridge":
        add("path", { d: "M2 11.5h12M3.5 11.5V8a4.5 4.5 0 019 0v3.5M6 11.5V9.2M10 11.5V9.2" });
        break;
      case "rocket":
        add("path", { d: "M9.8 2.2c2.2 0 4 1.8 4 4-1 2.2-2.6 4.1-4.8 5.2L6.6 9C7.7 6.8 9.6 5.2 9.8 2.2Z" });
        add("path", { d: "M6.6 9L4 11.6l.4 2.4 2.4.4L9.4 11.8" });
        break;
      case "globe":
        add("circle", { cx: 8, cy: 8, r: 6 });
        add("path", { d: "M2.2 8h11.6M8 2a8.5 8.5 0 010 12M8 2a8.5 8.5 0 000 12" });
        break;
      case "chart":
        add("path", { d: "M2.2 13.5h11.6M3.5 10.5l3-3 2.5 2 3.8-4.8" });
        add("path", { d: "M10.5 4.7h2.3V7" });
        break;
      case "git":
        add("circle", { cx: 4, cy: 3.8, r: 1.6 });
        add("circle", { cx: 12, cy: 5.5, r: 1.6 });
        add("circle", { cx: 5, cy: 12.2, r: 1.6 });
        add("path", { d: "M4 5.4v5.2M5.6 4.4c3 0 4.2.5 5.2 1.1" });
        break;
      case "cluster":
        add("circle", { cx: 8, cy: 8, r: 2 });
        add("circle", { cx: 3.2, cy: 4, r: 1.3 });
        add("circle", { cx: 12.8, cy: 4, r: 1.3 });
        add("circle", { cx: 8, cy: 13.2, r: 1.3 });
        add("path", { d: "M4.3 4.9L6.4 6.7M11.7 4.9L9.6 6.7M8 10v1.9" });
        break;
      case "shield":
        add("path", { d: "M8 1.8l5.2 2v4.3c0 3.1-2.2 5.2-5.2 6.1-3-.9-5.2-3-5.2-6.1V3.8L8 1.8Z" });
        add("path", { d: "M5.8 8.2l1.6 1.6 3-3.2" });
        break;
      case "pulse":
        add("path", { d: "M1.8 8h2.6l1.7-3.8 2.4 7.6 1.9-3.8h3.8" });
        break;
      case "alert":
        add("path", { d: "M8 2.2L14 13H2L8 2.2Z" });
        add("path", { d: "M8 6.5v3.2" });
        add("circle", { cx: 8, cy: 11.3, r: 0.7, fill: "currentColor" });
        break;
      case "radar":
        add("circle", { cx: 8, cy: 8, r: 5.8 });
        add("circle", { cx: 8, cy: 8, r: 2.6 });
        add("path", { d: "M8 8l3.8-3.8" });
        break;
      case "user":
        add("circle", { cx: 8, cy: 5.2, r: 2.4 });
        add("path", { d: "M3 13.5c.8-2.4 2.7-3.5 5-3.5s4.2 1.1 5 3.5" });
        break;
      case "db":
        add("ellipse", { cx: 8, cy: 4, rx: 5, ry: 1.8 });
        add("path", { d: "M3 4v8c0 1 2.2 1.8 5 1.8s5-.8 5-1.8V4M3 8c0 1 2.2 1.8 5 1.8s5-.8 5-1.8" });
        break;
      case "check":
        add("path", { d: "M8 1.8l5.2 2v4.3c0 3.1-2.2 5.2-5.2 6.1-3-.9-5.2-3-5.2-6.1V3.8L8 1.8Z" });
        add("path", { d: "M5.7 8l1.6 1.7 3.1-3.3" });
        break;
      default:
        add("path", { d: "M8 2l1.4 4.2L13.5 8l-4.1 1.8L8 14l-1.4-4.2L2.5 8l4.1-1.8L8 2Z" });
        break;
    }
    return svg;
  }

  function currentOwnerKey() {
    return window.CasebookAuth?.getWallet?.() || "local";
  }

  function draftStorageKey() {
    return DRAFT_KEY_PREFIX + currentOwnerKey();
  }

  function serializeMessagesForStorage(list) {
    return (list || []).slice(-60).map(m => ({
      role: m.role,
      question: m.question || "",
      text: m.text || "",
      model: m.model || "",
      mode: m.mode || "",
      attachment: m.attachment || null,
      observations: m.observations || [],
      proofs: m.proofs || [],
      thoughts: m.thoughts || [],
      assembled_case: m.assembled_case || null,
      report: m.report || null,
      publishedBundle: m.publishedBundle || null,
    }));
  }

  function writeLocalDraft() {
    try {
      if (!chatHistory.length && !sessionEvidence.length) {
        localStorage.removeItem(draftStorageKey());
        return;
      }
      const snap = window.CasebookGraph?.getSnapshot?.() || { title: "", graph: { nodes: [], edges: [], memos: [] } };
      localStorage.setItem(draftStorageKey(), JSON.stringify({
        id: activeThreadId,
        title: snap.title || "",
        seed: activeCaseSeed || {},
        messages: serializeMessagesForStorage(chatHistory),
        evidence: sessionEvidence.slice(-120),
        graph: snap.graph || { nodes: [], edges: [], memos: [] },
        updated_at: new Date().toISOString(),
      }));
    } catch {}
  }

  async function saveActiveThread() {
    writeLocalDraft();
    if (!chatHistory.length && !sessionEvidence.length) return;
    if (!localServer) return;
    try {
      const snap = window.CasebookGraph?.getSnapshot?.() || { title: "", graph: { nodes: [], edges: [], memos: [] } };
      const resp = await fetch("/api/threads", {
        method: "POST",
        headers: (window.CasebookAuth?.authHeaders || (h => h))({ "Content-Type": "application/json", Accept: "application/json" }),
        body: JSON.stringify({
          id: activeThreadId,
          title: snap.title || "",
          seed: activeCaseSeed || {},
          messages: serializeMessagesForStorage(chatHistory),
          evidence: sessionEvidence.slice(-120),
          graph: snap.graph || { nodes: [], edges: [], memos: [] },
        }),
      });
      if (resp.ok) {
        const saved = await resp.json();
        if (saved?.id) {
          activeThreadId = saved.id;
          writeLocalDraft();
        }
        refreshThreadList();
      }
    } catch {}
  }

  function renderHistoryDrawer() {
    const list = el("anadu-history-list");
    const countEl = el("anadu-history-count");
    const noteEl = el("anadu-history-sync-note");
    const walletCta = el("anadu-history-wallet-cta");
    const wallet = window.CasebookAuth?.getWallet?.();

    if (countEl) countEl.textContent = savedThreads.length ? `(${savedThreads.length})` : "";
    if (noteEl) {
      noteEl.textContent = wallet
        ? `Synced to Solana wallet ${wallet.slice(0, 4)}…${wallet.slice(-4)} · Persists across refresh`
        : "Auto-saved locally · Connect Solana wallet to bind history to your address";
    }
    if (walletCta) walletCta.hidden = Boolean(wallet);
    if (!list) return;

    list.replaceChildren();
    if (!savedThreads.length) {
      list.append(element("div", "No saved investigations yet. Every Anadu prompt auto-saves here.", "muted xs anadu-history-empty"));
      return;
    }
    for (const t of savedThreads) {
      const row = element("div", undefined, "anadu-history-row" + (t.id === activeThreadId ? " is-active" : ""));
      const mainBtn = element("button", undefined, "anadu-history-open");
      mainBtn.type = "button";
      const metaParts = [`${t.message_count || 0} msgs`];
      if (t.node_count) metaParts.push(`${t.node_count} nodes`);
      if (t.updated_at) metaParts.push(new Date(t.updated_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }));
      mainBtn.append(
        element("strong", t.title || "Untitled investigation", "small"),
        element("span", metaParts.join(" · "), "mono xs muted"),
      );
      mainBtn.addEventListener("click", () => loadThreadById(t.id));

      const delBtn = element("button", "✕", "btn ghost xs anadu-history-del");
      delBtn.type = "button";
      delBtn.setAttribute("aria-label", "Delete thread");
      delBtn.addEventListener("click", async e => {
        e.stopPropagation();
        try {
          const resp = await fetch(`/api/threads/${encodeURIComponent(t.id)}`, {
            method: "DELETE",
            headers: (window.CasebookAuth?.authHeaders || (h => h))({ Accept: "application/json" }),
          });
          if (resp.ok) {
            if (activeThreadId === t.id) {
              activeThreadId = null;
              writeLocalDraft();
            }
            await refreshThreadList();
            window.Casebook.toast("Deleted investigation thread");
          }
        } catch {}
      });

      row.append(mainBtn, delBtn);
      list.append(row);
    }
  }

  async function refreshThreadList() {
    if (!localServer) {
      renderHistoryDrawer();
      if (!chatHistory.length) renderChatLog();
      return;
    }
    const hdrs = (window.CasebookAuth?.authHeaders || (h => h))({ Accept: "application/json" });
    try {
      const [thrResp, caseResp] = await Promise.all([
        fetch("/api/threads", { headers: hdrs }),
        fetch("/api/cases", { headers: hdrs }),
      ]);
      if (thrResp.ok) {
        const data = await thrResp.json();
        savedThreads = data.threads || [];
      }
      if (caseResp.ok) {
        const cData = await caseResp.json();
        savedCasesCache = cData.cases || [];
      }
    } catch {}
    renderHistoryDrawer();
    if (!chatHistory.length) renderChatLog();
  }

  function applyThreadPayload(t) {
    if (!t || typeof t !== "object") return;
    activeThreadId = t.id || null;
    activeCaseSeed = t.seed && Object.keys(t.seed).length ? t.seed : null;
    chatHistory.length = 0;
    for (const m of t.messages || []) chatHistory.push(m);
    sessionEvidence.length = 0;
    for (const ev of t.evidence || []) sessionEvidence.push(ev);
    renderChatLog();
    renderEvidenceFeed();
    if (t.graph?.nodes?.length) {
      window.CasebookGraph?.loadCaseObject({
        id: t.id || "thread-canvas",
        title: t.title || "Restored investigation",
        graph: t.graph,
        items: [],
      });
    } else {
      window.CasebookGraph?.clearGraph("");
    }
    writeLocalDraft();
    renderHistoryDrawer();
  }

  async function loadThreadById(id) {
    if (!id) return;
    try {
      const resp = await fetch(`/api/threads/${encodeURIComponent(id)}`, {
        headers: (window.CasebookAuth?.authHeaders || (h => h))({ Accept: "application/json" }),
      });
      if (!resp.ok) throw new Error("Could not load thread.");
      const data = await resp.json();
      applyThreadPayload(data);
      const drawer = el("anadu-history-drawer");
      if (drawer) drawer.hidden = true;
      window.Casebook.toast(`Restored "${data.title}"`);
    } catch (err) {
      showStatus("#anadu-status", err.message);
    }
  }

  async function restoreInitialThread() {
    // 1. Instant restore from localStorage draft so refresh never loses work
    try {
      const raw = localStorage.getItem(draftStorageKey());
      if (raw) {
        const draft = JSON.parse(raw);
        if (draft && ((draft.messages && draft.messages.length) || (draft.graph?.nodes?.length))) {
          applyThreadPayload(draft);
        }
      }
    } catch {}
    // 2. Refresh server thread list; if authenticated wallet has history and canvas is empty, restore most recent
    await refreshThreadList();
    if (!chatHistory.length && savedThreads.length && window.CasebookAuth?.isAuthenticated?.()) {
      await loadThreadById(savedThreads[0].id);
    }
  }

  const STARTERS = [
    {
      tool: "identity",
      title: "Wallet · .sol / .eth",
      desc: "Balances, outflows & spoof scan",
      prefill: "Investigate vitalik.eth: resolve its address, check balance, recent activity, and flag any address-poisoning dust.",
    },
    {
      tool: "trace",
      title: "Tx & CPI Tree",
      desc: "Nested CPI calls & Lean 4 check",
      prefill: "Trace transaction ",
    },
    {
      tool: "program",
      title: "Program · PDA",
      desc: "Upgrade authority & Anchor IDL",
      prefill: "Audit Solana program ",
    },
    {
      tool: "trench_scan",
      title: "Trench · Rug & Bundle",
      desc: "Slot-0 team bundles, mint traps & CEX links",
      prefill: "Scan Solana token CA for team-wallet bundling, deployer history, mint traps, and CEX links: ",
    },
    {
      tool: "bridge_agg",
      title: "Cross-Chain Bridge",
      desc: "CCTP, Relay, Mayan, deBridge, Socket",
      prefill: "Trace cross-chain bridge transaction ",
    },
  ];

  const TOOL_DOCK_KEYS = [
    "trace", "multichain", "auto_trace", "trench_scan", "bridge_agg", "program",
    "cluster", "scorecard", "identity", "pnl", "lean4",
  ];

  function buildGreetingHeading() {
    let hasVisited = false;
    try { hasVisited = Boolean(localStorage.getItem(VISITED_KEY)); } catch {}
    const hasSaved = savedThreads.length > 0 || savedCasesCache.length > 0;
    const wallet = window.CasebookAuth?.getWallet?.();
    if (hasVisited || hasSaved || wallet) {
      return wallet ? `Welcome back, ${short(wallet)}` : "Welcome back";
    }
    const hour = new Date().getHours();
    if (hour < 12) return "Good morning. What are we tracing?";
    if (hour < 18) return "Good afternoon. What are we tracing?";
    return "Good evening. What are we tracing?";
  }

  function renderAttachmentStrip() {
    const strip = el("anadu-attached-files");
    if (!strip) return;
    strip.replaceChildren();
    if (!attachedCaseFile && !attachedImageLead) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    if (attachedCaseFile) {
      const chip = element("div", undefined, "attach-chip");
      chip.append(
        createToolIcon("archive", 13),
        element("span", attachedCaseFile.name, "mono xs"),
        element("span", attachedCaseFile.summary, "xs muted"),
      );
      const rem = element("button", "✕", "attach-remove");
      rem.type = "button";
      rem.setAttribute("aria-label", "Remove attached case file");
      rem.addEventListener("click", () => {
        attachedCaseFile = null;
        renderAttachmentStrip();
      });
      chip.append(rem);
      strip.append(chip);
    }
    if (attachedImageLead) {
      const chip = element("div", undefined, "attach-chip");
      if (attachedImageLead.previewUrl) {
        const img = document.createElement("img");
        img.src = attachedImageLead.previewUrl;
        img.alt = attachedImageLead.filename || "Screenshot";
        img.className = "attach-thumb";
        chip.append(img);
      }
      chip.append(
        element("span", attachedImageLead.filename || "screenshot", "mono xs"),
        element("span", attachedImageLead.summary || "OCR extracted", "xs muted"),
      );
      const rem = element("button", "✕", "attach-remove");
      rem.type = "button";
      rem.setAttribute("aria-label", "Remove attached screenshot");
      rem.addEventListener("click", () => {
        attachedImageLead = null;
        renderAttachmentStrip();
      });
      chip.append(rem);
      strip.append(chip);
    }
  }

  async function handleImageFileSelected(file) {
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      showStatus("#anadu-status", "Screenshot exceeds 8 MB upload limit.");
      return;
    }
    showStatus("#anadu-status", `Extracting leads from ${file.name || "screenshot"}…`);
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const fr = new FileReader();
        fr.onload = () => resolve(String(fr.result || ""));
        fr.onerror = () => reject(new Error("Could not read image."));
        fr.readAsDataURL(file);
      });
      const resp = await fetch("/api/anadu-intake-image", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ data_url: dataUrl, filename: file.name || "screenshot.png" }),
      });
      const intake = await resp.json();
      if (!resp.ok) throw new Error(intake.error || "Screenshot intake failed.");
      const leads = intake.leads || {};
      const parts = [];
      if (leads.candidate_protocols?.length) parts.push(leads.candidate_protocols[0]);
      if (leads.around_utc_guess) parts.push(leads.around_utc_guess);
      else if (leads.handles?.length) parts.push(leads.handles[0]);
      attachedImageLead = {
        ...intake,
        previewUrl: dataUrl,
        summary: parts.length ? parts.join(" · ") : (intake.ocr_status === "ok" ? "OCR ready" : intake.ocr_status),
      };
      renderAttachmentStrip();
      showStatus("#anadu-status", "");
      try { localStorage.setItem(VISITED_KEY, "1"); } catch {}
      window.Casebook?.toast?.(`Extracted screenshot leads (${attachedImageLead.summary})`);
      el("anadu-chat-input")?.focus();
    } catch (err) {
      showStatus("#anadu-status", err.message);
    }
  }

  async function handleCaseFileSelected(file) {
    if (!file) return;
    const lowName = (file.name || "").toLowerCase();
    if (/\.(png|jpe?g|webp)$/i.test(lowName) || (file.type || "").startsWith("image/")) {
      return handleImageFileSelected(file);
    }
    if (file.size > 10 * 1024 * 1024) {
      showStatus("#anadu-status", "Case file exceeds 10 MB upload limit.");
      return;
    }
    showStatus("#anadu-status", `Parsing ${file.name}…`);
    try {
      let summary = "";
      let promptContext = "";
      let graph = null;

      if (localServer) {
        const dataUrl = await new Promise((resolve, reject) => {
          const fr = new FileReader();
          fr.onload = () => resolve(String(fr.result || ""));
          fr.onerror = () => reject(new Error("Could not read file."));
          fr.readAsDataURL(file);
        });
        const resp = await fetch("/api/anadu-intake-file", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ data_url: dataUrl, filename: file.name }),
        });
        const intake = await resp.json();
        if (!resp.ok) throw new Error(intake.error || "Could not parse case file.");
        graph = intake.graph || null;
        if (graph?.nodes?.length) {
          window.CasebookGraph?.loadCaseObject({ title: file.name, graph, items: [] });
        }
        summary = intake.summary || intake.format || "Attached";
        const leads = intake.leads || {};
        const leadParts = [];
        if (leads.solana_addresses?.length) leadParts.push(`Solana addresses: ${leads.solana_addresses.join(", ")}`);
        if (leads.solana_signatures?.length) leadParts.push(`Solana txs: ${leads.solana_signatures.join(", ")}`);
        if (leads.evm_addresses?.length) leadParts.push(`EVM addresses: ${leads.evm_addresses.join(", ")}`);
        if (leads.evm_txs?.length) leadParts.push(`EVM txs: ${leads.evm_txs.join(", ")}`);
        if (leads.around_utc_guess) leadParts.push(`UTC time: ${leads.around_utc_guess}`);
        if (leads.candidate_protocols?.length) leadParts.push(`Protocols: ${leads.candidate_protocols.join(", ")}`);
        promptContext = [
          `[Attached case file: ${intake.filename} (${intake.format.toUpperCase()}, SHA-256 ${intake.file_sha256.slice(0, 16)}…) | ${summary}]`,
          leadParts.length ? `Extracted leads: ${leadParts.join(" | ")}` : "",
          intake.text_excerpt ? `Excerpt:\n${intake.text_excerpt.slice(0, 1800)}` : "",
        ].filter(Boolean).join("\n");
      } else {
        const rawText = await file.text();
        const lineCount = rawText.split(/\r?\n/).filter(Boolean).length;
        summary = `${lineCount} lines`;
        promptContext = `[Attached case notes (${file.name}, ${lineCount} lines):\n${rawText.slice(0, 1400).trim()}]`;
      }

      attachedCaseFile = { name: file.name, summary, promptContext, graph };
      renderAttachmentStrip();
      showStatus("#anadu-status", "");
      try { localStorage.setItem(VISITED_KEY, "1"); } catch {}
      window.Casebook?.toast?.(`Added ${file.name} (${summary}) to environment`);
      el("anadu-chat-input")?.focus();
    } catch (err) {
      showStatus("#anadu-status", `Could not read ${file.name}: ${err.message}`);
    }
  }

  async function loadHyloCaseIntoEnvironment() {
    if (!localServer) return;
    try {
      const data = await query("/api/cases/hylo");
      if (data?.graph?.nodes?.length) {
        window.CasebookGraph?.loadCaseObject(data);
        attachedCaseFile = {
          name: "hylo-exploit.case",
          summary: `${data.graph.nodes.length} nodes · ${data.graph.edges?.length || 0} edges`,
          promptContext: `[Loaded case file: ${data.title || "Hylo Flash-Loan Exploit"} | Nodes: ${(data.graph.nodes || []).slice(0, 8).map(n => n.id).join(", ")}]`,
          graph: data.graph,
        };
        renderAttachmentStrip();
        const box = el("anadu-chat-input");
        if (box && !box.value.trim()) {
          box.value = "Review the loaded Hylo exploit case graph, verify the Mayan/Relay cross-chain legs, and summarize key attacker entities.";
          box.focus();
        }
        window.Casebook?.toast?.("Loaded Hylo exploit case onto Live Flow Canvas");
      }
    } catch (err) {
      showStatus("#anadu-status", err.message);
    }
  }

  async function generateThreadReport(msg, container) {
    const btn = container.querySelector(".gen-report-btn");
    if (btn) btn.disabled = true;
    try {
      const snap = window.CasebookGraph?.getSnapshot?.();
      const assembled = msg.assembled_case || (snap?.graph?.nodes?.length ? { title: snap.title, graph: snap.graph } : null);
      const resp = await fetch("/api/anadu-report", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          question: msg.question || "",
          answer: msg.text || "",
          observations: msg.observations || [],
          assembled_case: assembled,
          proofs: msg.proofs || [],
          messages: serializeMessagesForStorage(chatHistory),
          model: msg.model || "Anadu",
        }),
      });
      const rep = await resp.json();
      if (!resp.ok) throw new Error(rep.error || "Report generation failed.");
      msg.report = rep;
      msg.reportView = "sections";
      renderChatLog();
      saveActiveThread();
      window.Casebook.toast(`Generated ${rep.post_count}-section dossier & ${rep.social_post_count || 0}-post social thread`);
    } catch (err) {
      showStatus("#anadu-status", err.message);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  const ANADU_STANCES = [
    { key: "idle", label: "Ready", src: "anadu-avatar.png?v=20261215j" },
    { key: "thinking", label: "Thinking", src: "anadu-stance-thinking.png?v=20261215j" },
    { key: "reasoning", label: "Reasoning", src: "anadu-stance-reasoning.png?v=20261215j" },
    { key: "searching", label: "Searching Onchain", src: "anadu-stance-searching.png?v=20261215j" },
    { key: "tools", label: "Calling Tools", src: "anadu-stance-tools.png?v=20261215j" },
    { key: "lean", label: "Implementing Lean 4", src: "anadu-stance-lean.png?v=20261215j" },
  ];

  function buildStanceStack(parent) {
    for (const st of ANADU_STANCES) {
      const img = document.createElement("img");
      img.src = st.src;
      img.alt = st.key === "idle" ? "Anadu" : `Anadu ${st.label}`;
      img.className = "anadu-stance-img";
      img.dataset.stance = st.key;
      img.decoding = "async";
      parent.append(img);
    }
  }

  function renderChatLog() {
    const log = el("anadu-chat-log");
    if (!log) return;
    log.replaceChildren();
    if (!chatHistory.length) {
      const wrap = element("div", undefined, "anadu-empty");

      const hero = element("div", undefined, "anadu-welcome");
      const logoWrap = element("div", undefined, "anadu-welcome-logo-wrap");
      const logoImg = document.createElement("img");
      logoImg.src = "anadu-avatar.png?v=20261215j";
      logoImg.alt = "Anadu";
      logoImg.className = "anadu-welcome-logo";
      logoWrap.append(logoImg);

      const copy = element("div", undefined, "anadu-welcome-copy");
      copy.append(
        element("span", "ANADU · AUTONOMOUS INVESTIGATOR", "overline"),
        element("h2", buildGreetingHeading()),
        element("p", "Paste a screenshot, tweet link, wallet, or tx hash — or attach a case file below.", "muted small"),
      );
      hero.append(logoWrap, copy);

      let resumeRow = null;
      if (savedCasesCache.length || savedThreads.length) {
        resumeRow = element("div", undefined, "case-suggest-row");
        for (const sc of savedCasesCache.slice(0, 2)) {
          const chip = element("button", undefined, "case-suggest-chip");
          chip.type = "button";
          chip.append(createToolIcon("graph", 14), element("span", `${sc.title} (${sc.node_count || 0}n)`));
          chip.addEventListener("click", async () => {
            try {
              const resp = await fetch(`/api/cases/${encodeURIComponent(sc.id)}`, {
                headers: (window.CasebookAuth?.authHeaders || (h => h))({ Accept: "application/json" }),
              });
              if (!resp.ok) throw new Error("Could not load saved case.");
              const full = await resp.json();
              window.CasebookGraph?.loadCaseObject(full);
              attachedCaseFile = {
                name: `${full.title || sc.id}.case`,
                summary: `${full.graph?.nodes?.length || 0} nodes · ${full.graph?.edges?.length || 0} edges`,
                promptContext: `[Loaded saved case "${full.title}": ${(full.graph?.nodes || []).slice(0, 10).map(n => n.id).join(", ")}]`,
                graph: full.graph,
              };
              renderAttachmentStrip();
              el("anadu-chat-input")?.focus();
              window.Casebook?.toast?.(`Loaded "${full.title}" into environment`);
            } catch (err) {
              showStatus("#anadu-status", err.message);
            }
          });
          resumeRow.append(chip);
        }

        for (const thr of savedThreads.slice(0, 2)) {
          const chip = element("button", undefined, "case-suggest-chip");
          chip.type = "button";
          chip.append(createToolIcon("history", 14), element("span", `Resume: ${thr.title}`));
          chip.addEventListener("click", () => loadThreadById(thr.id));
          resumeRow.append(chip);
        }
      }

      // Tool logo dock
      const dock = element("div", undefined, "anadu-tool-dock");
      for (const tk of TOOL_DOCK_KEYS) {
        const meta = getToolMeta(tk);
        const pill = element("span", undefined, "tool-dock-chip");
        pill.append(createToolIcon(tk, 13), element("span", meta.label));
        dock.append(pill);
      }

      const grid = element("div", undefined, "starter-grid");
      for (const s of STARTERS) {
        const card = element("button", undefined, "starter-card");
        card.type = "button";
        const top = element("div", undefined, "starter-card-head");
        top.append(createToolIcon(s.tool, 15), element("strong", s.title));
        card.append(top, element("span", s.desc));
        card.addEventListener("click", () => {
          const box = el("anadu-chat-input");
          if (box) { box.value = s.prefill; autoSizeComposer(box); box.focus(); }
        });
        grid.append(card);
      }

      wrap.append(hero);
      if (resumeRow) wrap.append(resumeRow);
      wrap.append(dock, grid);
      log.append(wrap);
      return;
    }
    for (const msg of chatHistory) {
      const box = element("article", undefined, "chat-msg " + msg.role);
      const head = element("div", undefined, "chat-msg-head");
      const author = element("div", undefined, "chat-author");
      if (msg.role === "assistant") {
        const av = document.createElement("img");
        av.src = "anadu-avatar.png?v=20261215j";
        av.alt = "Anadu";
        av.className = "anadu-msg-avatar";
        author.append(av);
      }
      author.append(element("strong", msg.role === "user" ? "You" : "Anadu", "small"));
      head.append(author);
      const right = element("div", undefined, "head-actions");
      if (msg.role === "assistant") {
        right.append(badge(msg.mode === "remote_model" ? "Anadu" : "Anadu · Direct", msg.mode === "remote_model" ? "ok" : "info"));
      }
      for (const proof of msg.proofs || []) {
        right.append(badge(`Lean 4 · ${proof.status}`, proof.status === "verified" ? "ok" : proof.status === "contradicted" ? "bad" : "warn"));
      }
      head.append(right);
      box.append(head);

      if (msg.role === "assistant" && msg.thoughts?.length) {
        const joined = msg.thoughts.map(t => t.text).filter(Boolean).join("\n\n---\n\n");
        const hasFindings = Boolean((msg.observations && msg.observations.length) || (msg.evidence && msg.evidence.length));
        if (joined && (hasFindings || joined.length > 140)) {
          const td = element("details", undefined, "thought-details");
          td.append(element("summary", "Thought process"));
          td.append(element("pre", joined));
          box.append(td);
        }
      }

      if (msg.attachment?.name) {
        const attChip = element("div", undefined, "attach-chip is-inline");
        attChip.append(createToolIcon("archive", 12), element("span", msg.attachment.name, "mono xs"));
        if (msg.attachment.summary) attChip.append(element("span", msg.attachment.summary, "xs muted"));
        box.append(attChip);
      }
      box.append(element("div", msg.text, "chat-msg-body"));

      if (msg.role === "assistant") {
        const timeline = element("div", undefined, "step-timeline");
        for (const obs of msg.observations || []) {
          if (obs.proof) {
            const pEl = element("span", undefined, "step-pill proof");
            pEl.append(createToolIcon("lean4", 13), element("span", `Lean 4 · ${obs.proof.kind || "proof"} (${obs.proof.status})`));
            timeline.append(pEl);
          } else if (obs.evidence && obs.request) {
            const t = obs.request.tool, k = obs.request.key || "";
            const labelTxt = `${obs.evidence} · ${t}${obs.request.path ? " #" + obs.request.path : ""}${k ? " · " + short(k) : ""}`;
            const pill = element("button", undefined, "step-pill");
            pill.type = "button";
            pill.append(createToolIcon(t, 13), element("span", labelTxt));
            pill.title = JSON.stringify(obs.request);
            pill.addEventListener("click", () => {
              if (t === "trace") window.Casebook.openTrace(k);
              else if (t === "program") window.Casebook.openProgram(k);
              else if (t === "account") { window.Casebook.openProgram(); runAccountDecode(k); }
              else if (t === "bridge" || t === "bridge_agg") window.Casebook.openBridge(k);
              else if (t === "trench_scan") {
                selectView("explorer", new URLSearchParams({ section: "trench" }));
                window.CasebookIntel?.runTrenchScan?.(k);
              }
              else if (t === "multichain") window.Casebook.openMultichain(k, obs.request.chain || "ethereum");
              else if (k && k.length >= 32) window.Casebook.openWallet(k);
            });
            timeline.append(pill);
          } else if (obs.error) {
            timeline.append(element("span", `✗ ${obs.request?.tool || "step"} error`, "step-pill err"));
          }
        }
        const hasInvestigationData = Boolean(
          (msg.observations && msg.observations.length)
          || (msg.evidence && msg.evidence.length)
          || (msg.assembled_case?.graph?.nodes?.length)
          || msg.report
        );
        const actions = element("div", undefined, "head-actions");
        if (hasInvestigationData) {
          const repBtn = element("button", msg.report ? "Refresh Report" : "Write Full Report", "btn primary xs gen-report-btn");
          repBtn.type = "button";
          repBtn.addEventListener("click", () => generateThreadReport(msg, box));
          actions.append(repBtn);
        }

        if (msg.assembled_case?.graph?.nodes?.length) {
          const syncBtn = element(
            "button",
            `Focus Graph (${msg.assembled_case.graph.nodes.length} nodes · ${msg.assembled_case.graph.edges.length} edges)`,
            "btn secondary xs",
          );
          syncBtn.type = "button";
          syncBtn.addEventListener("click", () => {
            window.CasebookGraph?.loadCaseObject(msg.assembled_case);
            window.Casebook.toast("Centered investigation graph");
          });
          actions.append(syncBtn);
        }
        if (timeline.childNodes.length) box.append(timeline);
        if (actions.childNodes.length) box.append(actions);

        if (msg.report?.posts?.length) {
          const rep = msg.report;
          const repCard = element("div", undefined, "report-card");
          const repHead = element("div", undefined, "chat-msg-head");
          const m = rep.metrics || {};
          const headTitle = element("div", undefined, "report-head-meta");
          headTitle.append(element("strong", `Forensic Dossier (${rep.post_count} sections · ${rep.receipt_count} receipts)`, "small"));
          const chips = element("div", undefined, "report-metric-chips");
          if (m.total_usd > 0) chips.append(badge(`~$${Number(m.total_usd).toLocaleString()}`, "info"));
          if (m.hop_count) chips.append(badge(`${m.hop_count} hops`, "neutral"));
          if (m.proof_count) chips.append(badge(`${m.proof_count} Lean 4`, "ok"));
          if (m.freeze_target_count) chips.append(badge(`${m.freeze_target_count} CEX freeze lead${m.freeze_target_count > 1 ? "s" : ""}`, "warn"));
          if (m.spoof_count) chips.append(badge(`${m.spoof_count} spoofs filtered`, "bad"));
          if (chips.childNodes.length) headTitle.append(chips);
          repHead.append(headTitle);

          const repActs = element("div", undefined, "head-actions");
          const viewMode = msg.reportView || "sections";
          if (rep.social_posts?.length) {
            const toggleBtn = element("button", viewMode === "social" ? "View Dossier" : `280-Char Thread (${rep.social_posts.length})`, "btn ghost xs");
            toggleBtn.type = "button";
            toggleBtn.addEventListener("click", () => {
              msg.reportView = viewMode === "social" ? "sections" : "social";
              renderChatLog();
            });
            const cpSocialBtn = element("button", "Copy 280-Char", "btn primary xs");
            cpSocialBtn.type = "button";
            cpSocialBtn.addEventListener("click", () => window.Casebook.copyText(rep.social_thread_text, `Copied ${rep.social_posts.length}-post 280-char thread`));
            repActs.append(toggleBtn, cpSocialBtn);
          }
          if (rep.law_enforcement_brief) {
            const leBtn = element("button", viewMode === "le" ? "View Dossier" : "LE / Freeze Brief", "btn secondary xs");
            leBtn.type = "button";
            leBtn.addEventListener("click", () => {
              msg.reportView = viewMode === "le" ? "sections" : "le";
              renderChatLog();
            });
            const dlLeBtn = element("button", "Download LE .md", "btn ghost xs");
            dlLeBtn.type = "button";
            dlLeBtn.addEventListener("click", () => downloadText("casebook-le-freeze-dossier.md", rep.law_enforcement_brief, "text/markdown;charset=utf-8"));
            repActs.append(leBtn, dlLeBtn);
          }
          const cpBtn = element("button", "Copy Full", "btn secondary xs"); cpBtn.type = "button";
          cpBtn.addEventListener("click", () => window.Casebook.copyText(rep.thread_text, "Copied full investigative thread"));
          const dlBtn = element("button", "Download .md", "btn ghost xs"); dlBtn.type = "button";
          dlBtn.addEventListener("click", () => downloadText("casebook-investigation-dossier.md", rep.markdown, "text/markdown;charset=utf-8"));
          const pdfBtn = element("button", "Print / PDF Brief", "btn ghost xs"); pdfBtn.type = "button";
          pdfBtn.addEventListener("click", () => openPrintableBrief(rep, msg));
          const jsonBtn = element("button", "Bundle .json", "btn ghost xs"); jsonBtn.type = "button";
          jsonBtn.addEventListener("click", async () => {
            jsonBtn.disabled = true;
            try {
              await window.CasebookBundles?.exportFromReport?.(rep, msg);
            } catch (err) {
              showStatus("#anadu-status", err.message);
            } finally {
              jsonBtn.disabled = false;
            }
          });
          const pubBtn = element("button", msg.publishedBundle ? "Republish Bundle" : "Publish Proof Bundle", "btn primary xs"); pubBtn.type = "button";
          pubBtn.addEventListener("click", async () => {
            pubBtn.disabled = true;
            try {
              const pub = await window.CasebookBundles?.publishFromReport?.(rep, msg);
              if (pub) {
                msg.publishedBundle = pub;
                renderChatLog();
                saveActiveThread();
              }
            } catch (err) {
              if (!/reject|cancel/i.test(err?.message || "")) showStatus("#anadu-status", err.message);
              else window.Casebook?.toast?.("Bundle signing cancelled");
            } finally {
              pubBtn.disabled = false;
            }
          });
          repActs.append(cpBtn, dlBtn, pdfBtn, jsonBtn, pubBtn);
          repHead.append(repActs);
          repCard.append(repHead);

          if (msg.publishedBundle?.bundle) {
            const pb = msg.publishedBundle.bundle;
            const pv = msg.publishedBundle.verification || {};
            const shareBar = element("div", undefined, "bundle-share-bar");
            const shareMeta = element("div", undefined, "head-actions");
            shareMeta.append(
              badge(pv.signed ? "Ed25519 Signed" : "SHA-256 Verified", pv.signed ? "ok" : "info"),
              element("span", `sha256:${(pb.digests?.bundle_sha256 || "").slice(0, 12)}…`, "mono xs muted"),
            );
            const shareActs = element("div", undefined, "head-actions");
            const viewCaseBtn = element("button", "Open Public Case ↗", "btn secondary xs"); viewCaseBtn.type = "button";
            viewCaseBtn.addEventListener("click", () => window.Casebook?.openPublishedCase?.(pb.bundle_id));
            const cpShareBtn = element("button", "Copy Share Link", "btn ghost xs"); cpShareBtn.type = "button";
            cpShareBtn.addEventListener("click", () => window.Casebook?.copyText?.(window.CasebookBundles?.shareUrlFor?.(pb.bundle_id), "Copied public bundle link"));
            shareActs.append(viewCaseBtn, cpShareBtn);
            shareBar.append(shareMeta, shareActs);
            repCard.append(shareBar);
          }

          if (msg.reportView === "le" && rep.law_enforcement_brief) {
            const postEl = element("div", undefined, "report-post");
            postEl.append(element("div", rep.law_enforcement_brief, "report-post-body"));
            repCard.append(postEl);
          } else {
            const itemsToShow = (msg.reportView === "social" && rep.social_posts?.length) ? rep.social_posts : rep.posts;
            for (const post of itemsToShow) {
              const postEl = element("div", undefined, "report-post");
              postEl.append(element("div", post, "report-post-body"));
              if (msg.reportView === "social") {
                postEl.append(element("div", `${post.length}/280`, "mono xs muted report-char-count"));
              }
              repCard.append(postEl);
            }
          }
          box.append(repCard);
        }

        if (msg.observations?.length) {
          const details = element("details");
          details.append(element("summary", `Evidence trace (${msg.observations.length} steps)`, "xs muted"));
          details.append(element("pre", JSON.stringify(msg.observations, null, 2), "code-block"));
          box.append(details);
        }
      }
      log.append(box);
    }
    log.scrollTop = log.scrollHeight;
  }

  let activeRunController = null;
  let activeCaseSeed = null;

  function makeAnaduAnimStage() {
    const stage = element("div", undefined, "anadu-anim-stage");
    stage.setAttribute("aria-hidden", "true");
    buildStanceStack(stage);
    const toolBadge = element("span", undefined, "anadu-active-tool-badge");
    toolBadge.hidden = true;
    stage.append(toolBadge);
    return { stage, toolBadge };
  }

  function phaseForTool(tool) {
    const t = String(tool || "").toLowerCase();
    const meta = getToolMeta(t);
    if (t === "lean4") return { phase: "lean", pill: "Implementing Lean 4" };
    if (["trace", "history", "archive", "multichain", "auto_trace", "graph", "bridge", "bridge_agg", "feed", "launch"].includes(t)) {
      return { phase: "searching", pill: `Searching Onchain · ${meta.label}` };
    }
    if (["program", "source", "account", "portfolio", "attribution", "cluster", "scorecard", "pnl", "impersonator", "web_archive", "net_intel", "identity", "sql", "osint"].includes(t)) {
      return { phase: "tools", pill: `Calling Tool · ${meta.label}` };
    }
    return { phase: "tools", pill: meta.label || "Calling Tool" };
  }

  function makeThinkingCard(onStop, paneEl) {
    const card = element("article", undefined, "thinking-card");
    card.dataset.phase = "thinking";
    if (paneEl) paneEl.dataset.stance = "thinking";
    const head = element("div", undefined, "thinking-head");
    const status = element("div", undefined, "thinking-status");
    const copyWrap = element("div", undefined, "thinking-status-copy");
    const phaseRow = element("div", undefined, "thinking-phase-row");
    const phasePill = element("span", "Thinking", "thinking-phase-pill");
    phaseRow.append(phasePill);
    const labelSpan = element("span", "Connecting to Anadu…", "thinking-label-text");
    copyWrap.append(phaseRow, labelSpan);
    const anim = makeAnaduAnimStage();
    status.append(anim.stage, copyWrap);

    const meta = element("div", undefined, "thinking-meta");
    const timerSpan = element("span", "0.0s", "thinking-timer");
    const stopBtn = element("button", "Stop & Steer", "btn ghost xs");
    stopBtn.type = "button";
    stopBtn.addEventListener("click", onStop);
    meta.append(timerSpan, stopBtn);
    head.append(status, meta);

    const thoughtPanel = element("div", undefined, "thought-panel");
    const thoughtHead = element("div", undefined, "thought-panel-head");
    const thoughtTag = element("span", "Thought Process");
    const thoughtStepBadge = element("span", "Live");
    thoughtHead.append(thoughtTag, thoughtStepBadge);
    const thoughtBox = element("div", "Preparing investigation context…", "thought-stream-box");
    thoughtPanel.append(thoughtHead, thoughtBox);

    const stepLog = element("div", undefined, "live-activity-log");
    const liveAnswer = element("div", "", "live-answer-box");
    liveAnswer.hidden = true;

    card.append(head, thoughtPanel, stepLog, liveAnswer);

    const startedAt = performance.now();
    const timerId = setInterval(() => {
      timerSpan.textContent = ((performance.now() - startedAt) / 1000).toFixed(1) + "s";
    }, 100);

    return {
      card,
      labelSpan,
      thoughtBox,
      thoughtStepBadge,
      stepLog,
      liveAnswer,
      setPhase: (phase, pillText, toolName = "") => {
        const next = phase || "thinking";
        card.dataset.phase = next;
        if (paneEl) paneEl.dataset.stance = next === "writing" ? "idle" : next;
        phasePill.replaceChildren();
        if (toolName) phasePill.append(createToolIcon(toolName, 11));
        phasePill.append(document.createTextNode(pillText || "Thinking"));
      },
      setTool: toolName => {
        if (!toolName) {
          anim.toolBadge.hidden = true;
          return;
        }
        const m = getToolMeta(toolName);
        anim.toolBadge.replaceChildren(createToolIcon(toolName, 12));
        anim.toolBadge.dataset.tone = m.tone;
        anim.toolBadge.hidden = false;
      },
      stopTimer: () => clearInterval(timerId),
    };
  }

  async function submitAnaduChat(questionText) {
    if (!localServer) {
      showStatus("#anadu-status", "Start scripts/serve.py locally to run live Anadu investigations.");
      return;
    }
    const q = questionText.trim();
    if (!q && !attachedCaseFile && !attachedImageLead) return;
    const activeAttachment = attachedCaseFile;
    const activeImage = attachedImageLead;
    const displayQ = q || (
      activeImage
        ? `Investigate attached screenshot (${activeImage.filename || "incident.png"}) on-chain`
        : `Inspect attached case file ${activeAttachment.name}`
    );
    const apiQuestion = activeAttachment?.promptContext
      ? `${activeAttachment.promptContext}\n\n${displayQ}`
      : (q || "Investigate this attached incident screenshot from scratch: discover candidate on-chain program or vault addresses, inspect transactions around any reported UTC window, trace outflows, and verify findings with Lean 4.");
    let apiImageLeads = null;
    if (activeImage) {
      apiImageLeads = {
        filename: activeImage.filename,
        image_sha256: activeImage.image_sha256,
        ocr_status: activeImage.ocr_status,
        ocr_text: activeImage.ocr_text,
        leads: activeImage.leads,
      };
    }
    if (activeAttachment || activeImage) {
      attachedCaseFile = null;
      attachedImageLead = null;
      renderAttachmentStrip();
    }
    try { localStorage.setItem(VISITED_KEY, "1"); } catch {}

    if (activeRunController) {
      activeRunController.abort();
      activeRunController = null;
    }
    const anaduPane = document.querySelector(".anadu-pane");
    anaduPane?.classList.add("is-running");
    const form = el("anadu-chat-form");
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    chatHistory.push({
      role: "user",
      text: displayQ,
      attachment: activeAttachment ? { name: activeAttachment.name, summary: activeAttachment.summary } : null,
    });
    renderChatLog();
    if (chatHistory.length === 1) {
      activeThreadId = null;
      activeCaseSeed = null;
      if (!activeAttachment?.graph?.nodes?.length) {
        window.CasebookGraph?.clearGraph("");
      }
    }
    saveActiveThread();

    const logEl = el("anadu-chat-log");
    const controller = new AbortController();
    activeRunController = controller;
    const tc = makeThinkingCard(() => {
      controller.abort();
      window.Casebook.toast("Run stopped. Type a follow-up to redirect Anadu.");
      el("anadu-chat-input")?.focus();
    }, anaduPane);
    logEl?.append(tc.card);
    if (logEl) logEl.scrollTop = logEl.scrollHeight;

    let hasThoughtText = false;
    let lastThoughtStep = null;
    let pendingThought = "";
    let pendingAnswer = "";
    let streamFlushRaf = null;

    const flushStream = () => {
      streamFlushRaf = null;
      let scrolled = false;
      if (pendingThought) {
        tc.thoughtBox.textContent += pendingThought;
        pendingThought = "";
        tc.thoughtBox.scrollTop = tc.thoughtBox.scrollHeight;
        scrolled = true;
      }
      if (pendingAnswer) {
        tc.liveAnswer.hidden = false;
        tc.liveAnswer.textContent += pendingAnswer;
        pendingAnswer = "";
        scrolled = true;
      }
      if (scrolled && logEl) logEl.scrollTop = logEl.scrollHeight;
    };

    const scheduleFlush = () => {
      if (!streamFlushRaf) streamFlushRaf = requestAnimationFrame(flushStream);
    };

    const appendThought = (step, delta) => {
      if (!delta) return;
      if (!hasThoughtText) {
        tc.thoughtBox.textContent = "";
        pendingThought = "";
        hasThoughtText = true;
      }
      if (step && lastThoughtStep !== null && step !== lastThoughtStep) {
        pendingThought += "\n\n---\n\n";
      }
      lastThoughtStep = step || lastThoughtStep || 1;
      tc.thoughtStepBadge.textContent = "Reasoning";
      pendingThought += delta;
      scheduleFlush();
    };

    const addStepRow = (toolName, text, cls = "") => {
      const row = element("div", undefined, "live-step-row " + cls);
      if (toolName) row.append(createToolIcon(toolName, 13));
      row.append(element("span", text));
      tc.stepLog.append(row);
      tc.stepLog.scrollTop = tc.stepLog.scrollHeight;
      if (logEl) logEl.scrollTop = logEl.scrollHeight;
    };

    const deep = Boolean(el("anadu-deep-mode")?.checked);
    showStatus("#anadu-status", "");
    let finalData = null;

    try {
      const priorHistory = chatHistory.slice(0, -1).map(m => ({ role: m.role, text: m.text }));
      const response = await fetch("/api/anadu-stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ question: apiQuestion, seed: activeCaseSeed, history: priorHistory, deep, image_leads: apiImageLeads }),
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        const errBody = await response.json().catch(() => ({}));
        throw new Error(errBody.error || "Anadu stream failed.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() || "";
        for (const chunk of chunks) {
          const line = chunk.split("\n").find(l => l.startsWith("data: "));
          if (!line) continue;
          let ev;
          try { ev = JSON.parse(line.slice(6)); } catch { continue; }
          if (ev.type === "thinking") {
            tc.setTool(null);
            tc.setPhase("thinking", "Thinking");
            tc.labelSpan.textContent = ev.message || "Thinking…";
            if (!hasThoughtText && ev.message) tc.thoughtBox.textContent = ev.message;
          } else if (ev.type === "thought") {
            tc.setTool(null);
            tc.setPhase("reasoning", "Reasoning");
            tc.labelSpan.textContent = "Reasoning over evidence…";
            appendThought(ev.step, ev.delta);
          } else if (ev.type === "answer_delta") {
            tc.setTool(null);
            tc.setPhase("writing", "Writing");
            tc.labelSpan.textContent = "Writing forensic brief…";
            tc.thoughtStepBadge.textContent = "Done";
            pendingAnswer += ev.delta || "";
            scheduleFlush();
          } else if (ev.type === "tool_start") {
            if (streamFlushRaf) { cancelAnimationFrame(streamFlushRaf); flushStream(); }
            const p = phaseForTool(ev.tool);
            tc.setTool(ev.tool);
            tc.setPhase(p.phase, p.pill, ev.tool);
            tc.labelSpan.textContent = ev.message || `Running ${getToolMeta(ev.tool).label}…`;
            tc.thoughtStepBadge.textContent = p.pill;
            pendingAnswer = "";
            tc.liveAnswer.textContent = "";
            tc.liveAnswer.hidden = true;
            addStepRow(ev.tool, `${getToolMeta(ev.tool).label} · ${short(ev.key || "")}`);
          } else if (ev.type === "tool_done") {
            const doneTool = ev.request?.tool || "trace";
            addStepRow(doneTool, `✓ ${ev.evidence} · ${getToolMeta(doneTool).label} completed`, "done");
            if (ev.assembled_case?.graph?.nodes?.length) {
              if (chatHistory.length > 1) window.CasebookGraph?.mergeCaseObject?.(ev.assembled_case);
              else window.CasebookGraph?.loadCaseObject(ev.assembled_case);
            }
          } else if (ev.type === "proof") {
            tc.setTool("lean4");
            tc.setPhase("lean", "Implementing Lean 4", "lean4");
            addStepRow("lean4", `✓ Lean 4 (${ev.proof?.kind || "check"}): ${ev.proof?.status}`, "proof");
          } else if (ev.type === "tool_error") {
            addStepRow(ev.tool, `✗ ${ev.tool}: ${ev.error}`);
          } else if (ev.type === "error") {
            throw new Error(ev.error || "Investigation failed.");
          } else if (ev.type === "done") {
            finalData = ev.result;
          }
        }
      }

      tc.stopTimer();
      tc.card.remove();
      if (finalData) {
        if (finalData.seed && Object.keys(finalData.seed).length) {
          activeCaseSeed = finalData.seed;
        }
        chatHistory.push({
          role: "assistant", question: displayQ, text: finalData.answer, model: finalData.model, mode: finalData.mode,
          observations: finalData.observations || [], proofs: finalData.proofs || [],
          thoughts: finalData.thoughts || [],
          assembled_case: finalData.assembled_case || null, report: null,
        });
        if (finalData.assembled_case?.graph?.nodes?.length) {
          if (chatHistory.length > 2) window.CasebookGraph?.mergeCaseObject?.(finalData.assembled_case);
          else window.CasebookGraph?.loadCaseObject(finalData.assembled_case);
          showStatus("#graph-status", "");
        }
        for (const obs of finalData.observations || []) {
          if (obs.evidence && obs.request) {
            sessionEvidence.push({
              id: "E" + (sessionEvidence.length + 1), tool: obs.request.tool,
              key: obs.request.key, verdict: finalData.mode, summary: obs.result,
              observed_at: new Date().toISOString(),
            });
          }
        }
        renderChatLog();
        renderEvidenceFeed();
        saveActiveThread();
      }
    } catch (err) {
      tc.stopTimer();
      tc.card.remove();
      if (err.name === "AbortError") {
        chatHistory.push({
          role: "assistant", question: displayQ,
          text: "Paused on your request. Tell me which address, hop, or hypothesis you want me to focus on next.",
          model: "Anadu", mode: "conversational", observations: [], proofs: [], thoughts: [],
        });
        renderChatLog();
        saveActiveThread();
      } else {
        showStatus("#anadu-status", err.message);
      }
    } finally {
      if (streamFlushRaf) { cancelAnimationFrame(streamFlushRaf); streamFlushRaf = null; }
      activeRunController = null;
      anaduPane?.classList.remove("is-running");
      if (anaduPane) anaduPane.dataset.stance = "idle";
      submit.disabled = false;
    }
  }

  let lastWarmupPing = 0;
  function warmAnaduEngine() {
    if (!localServer) return;
    const now = Date.now();
    if (now - lastWarmupPing < 45000) return;
    lastWarmupPing = now;
    fetch("/api/anadu-warmup", { headers: { Accept: "application/json" } }).catch(() => {});
  }

  function autoSizeComposer(box = el("anadu-chat-input")) {
    if (!box) return;
    box.style.height = "auto";
    const maxH = 200;
    const nextH = Math.min(Math.max(box.scrollHeight, 40), maxH);
    box.style.height = nextH + "px";
    box.classList.toggle("is-scrollable", box.scrollHeight > maxH);
  }

  el("anadu-chat-input")?.addEventListener("focus", warmAnaduEngine);
  el("anadu-chat-input")?.addEventListener("input", () => autoSizeComposer());
  autoSizeComposer();
  window.Casebook?.onRoute?.(route => {
    if (route.view === "investigate") warmAnaduEngine();
  });

  el("anadu-attach-btn")?.addEventListener("click", () => {
    el("anadu-case-file-input")?.click();
  });
  el("anadu-case-file-input")?.addEventListener("change", e => {
    const file = e.target?.files?.[0];
    if (file) handleCaseFileSelected(file);
    e.target.value = "";
  });
  el("anadu-image-btn")?.addEventListener("click", () => {
    el("anadu-image-file-input")?.click();
  });
  el("anadu-image-file-input")?.addEventListener("change", e => {
    const file = e.target?.files?.[0];
    if (file) handleImageFileSelected(file);
    e.target.value = "";
  });
  el("anadu-chat-input")?.addEventListener("paste", e => {
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.kind === "file" && item.type?.startsWith("image/")) {
        e.preventDefault();
        const file = item.getAsFile();
        if (file) handleImageFileSelected(file);
        return;
      }
    }
  });

  el("anadu-chat-form").addEventListener("submit", e => {
    e.preventDefault();
    const box = el("anadu-chat-input");
    const text = box.value.trim();
    if (!text && !attachedCaseFile && !attachedImageLead) return;
    box.value = "";
    autoSizeComposer(box);
    submitAnaduChat(text);
  });
  el("anadu-chat-input").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      el("anadu-chat-form").requestSubmit();
    }
  });
  document.querySelectorAll("[data-anadu-prompt]").forEach(b => {
    b.addEventListener("click", () => submitAnaduChat(b.dataset.anaduPrompt));
  });

  el("anadu-tool-select")?.addEventListener("change", () => {
    const tool = el("anadu-tool-select").value;
    el("anadu-extra-row").hidden = tool !== "funding-timing";
    el("anadu-key-label").firstChild.textContent = tool === "funding-timing" ? "Proposed source signature" : "Primary key (address or signature)";
  });

  function renderEvidenceFeed() {
    const feed = el("anadu-evidence-list");
    if (!feed) return;
    feed.replaceChildren();
    if (!sessionEvidence.length) {
      feed.append(element("p", "No evidence cards recorded in this session yet. Select a tool above and run a live mainnet or Lean 4 check.", "muted small"));
      return;
    }
    for (const item of [...sessionEvidence].reverse()) {
      const card = element("article", undefined, "ev-card");
      const head = element("div", undefined, "ev-head");
      const left = element("div", undefined, "cpi-left");
      left.append(element("span", item.id, "ev-id"), badge(item.tool, "info"), monoNode("span", short(item.key), "small"));
      const right = element("div", undefined, "head-actions");
      if (item.verdict) right.append(badge(item.verdict, item.verdict.includes("verified") || item.verdict.includes("reconciled") ? "ok" : item.verdict.includes("contradicted") ? "bad" : "warn"));
      if (item.tool === "trace") {
        const jump = element("button", "Open CPI Tracer", "btn ghost xs");
        jump.type = "button";
        jump.addEventListener("click", () => window.Casebook.openTrace(item.key));
        right.append(jump);
      } else if (item.tool === "program") {
        const jump = element("button", "Open Program Lab", "btn ghost xs");
        jump.type = "button";
        jump.addEventListener("click", () => window.Casebook.openProgram(item.key));
        right.append(jump);
      } else if (["portfolio", "archive", "attribution"].includes(item.tool)) {
        const jump = element("button", "Open Wallet Desk", "btn ghost xs");
        jump.type = "button";
        jump.addEventListener("click", () => window.Casebook.openWallet(item.key));
        right.append(jump);
      }
      head.append(left, right);
      const body = element("div", undefined, "ev-body");
      body.append(element("pre", JSON.stringify(item.summary, null, 2), "code-block"));
      card.append(head, body);
      feed.append(card);
    }
  }

  el("anadu-tool-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const form = e.currentTarget;
    const tool = form.elements.tool.value;
    const key = form.elements.key.value.trim();
    const extra = form.elements.extra?.value.trim();
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    showStatus("#anadu-status", `Running ${tool} evidence read…`);
    try {
      let data, summary, verdict = "";
      if (tool === "trace") {
        data = await query("/api/trace", { signature: key });
        verdict = "Lean balance: " + (data.balance_check?.status || "unavailable");
        summary = { slot: data.slot, success: data.success, fee_lamports: data.fee_lamports, balance_check: data.balance_check, invoked_programs: data.invoked_programs, instructions: (data.instructions || []).length };
      } else if (tool === "program") {
        data = await query("/api/program", { program: key });
        verdict = data.verified_source?.status || data.revision;
        summary = { program: data.program, context_slot: data.context_slot, revision: data.revision, deployment: data.deployment, interface_status: data.interface?.status, upgrade_diffs: data.upgrade_diffs, verified_source: data.verified_source };
      } else if (tool === "account") {
        data = await query("/api/account", { address: key });
        verdict = data.decoded_account?.account || data.builtin?.kind || (data.exists ? "raw_account" : "missing");
        summary = data;
      } else if (tool === "portfolio") {
        data = await query("/api/portfolio", { address: key });
        verdict = data.valuation_status;
        summary = { address: data.address, priced_wallet_assets_usd: data.priced_wallet_assets_usd, asset_count: data.assets.length, unpriced_assets: data.unpriced_assets, balance_coverage: data.balance_coverage };
      } else if (tool === "archive") {
        data = await query("/api/address-archive", { address: key, offset: 0 });
        verdict = (data.counterparties || []).length + " counterparties";
        summary = { address: data.address, coverage: { receipt_counts: data.coverage?.receipt_counts, sources: (data.coverage?.sources || []).length }, counterparties: (data.counterparties || []).slice(0, 5) };
      } else if (tool === "attribution") {
        data = await query("/api/attribution", { address: key });
        verdict = data.status;
        summary = data;
      } else if (tool === "bridge") {
        data = await query("/api/bridge", { signature: key });
        verdict = data.status;
        summary = data;
      } else if (tool === "funding-timing") {
        data = await query("/api/funding-timing", { source: key, target: extra });
        verdict = "Lean timing: " + data.status;
        summary = data;
      }
      sessionEvidence.push({ id: "E" + (sessionEvidence.length + 1), tool, key, verdict, summary, observed_at: new Date().toISOString() });
      renderEvidenceFeed();
      showStatus("#anadu-status", `Captured ${sessionEvidence.at(-1).id} (${tool}).`);
    } catch (err) {
      showStatus("#anadu-status", err.message);
    } finally {
      submit.disabled = false;
    }
  });

  el("anadu-clear").addEventListener("click", () => {
    if (activeRunController) { activeRunController.abort(); activeRunController = null; }
    activeThreadId = null;
    activeCaseSeed = null;
    attachedCaseFile = null;
    attachedImageLead = null;
    renderAttachmentStrip();
    sessionEvidence.length = 0;
    chatHistory.length = 0;
    writeLocalDraft();
    renderChatLog();
    renderEvidenceFeed();
    renderHistoryDrawer();
    window.CasebookGraph?.clearGraph("");
    showStatus("#anadu-status", "");
  });

  el("anadu-history-btn")?.addEventListener("click", () => {
    const drawer = el("anadu-history-drawer");
    if (!drawer) return;
    drawer.hidden = !drawer.hidden;
    if (!drawer.hidden) refreshThreadList();
  });
  el("anadu-history-close")?.addEventListener("click", () => {
    const drawer = el("anadu-history-drawer");
    if (drawer) drawer.hidden = true;
  });
  el("anadu-history-wallet-cta")?.addEventListener("click", () => {
    window.CasebookAuth?.connectWallet?.();
  });
  window.addEventListener("casebook:auth", () => {
    refreshThreadList();
  });

  el("anadu-export-md").addEventListener("click", () => {
    if (!sessionEvidence.length && !chatHistory.length) { window.Casebook.toast("Run an Anadu investigation first"); return; }
    const lines = ["# Casebook Anadu Investigation Dossier", "", `Generated: ${new Date().toISOString()}`, ""];
    for (const msg of chatHistory) {
      lines.push(`### ${msg.role === "user" ? "Question" : "Anadu"}`, "", msg.text, "");
    }
    for (const item of sessionEvidence) {
      lines.push(`## ${item.id} · ${item.tool} (${item.key})`, "", `Verdict: **${item.verdict || "observed"}**`, "", "```json", JSON.stringify(item.summary, null, 2), "```", "");
    }
    downloadText("casebook-anadu-dossier.md", lines.join("\n"), "text/markdown;charset=utf-8");
  });

  function renderLedger() {
    const ledger = el("anadu-ledger");
    const rounds = [
      { title: "Round 1 · Market Pilot (T4 · 10 steps)", score: "12/16 vs 11/16 Base", tone: "ok", detail: "100% bare JSON formatting vs 0% base. SHA 4d55e5df…" },
      { title: "Round 2 · Extended Cards (T4 · 39 steps)", score: "53/77 vs 23/77 Base", tone: "ok", detail: "Investigation 37/51, Market 12/16, Case Replay 4/10. SHA dcbcffb6…" },
      { title: "Round 3–4 · Multi-Turn & Refinement (L40S)", score: "5/7 Transfer · 7/7 Holdouts", tone: "ok", detail: "48 Lean-verified tool demos + 28 refinement rows. ALT & DLMM 7/7. SHA ad820093…" },
      { title: "Round 5 · Corrective & Evidence Repair (L40S)", score: "5/5 Public Regressions", tone: "ok", detail: "Loss-masked repairs + dynamic context budget. 0 context limits. SHA 58ba2c9f…" },
      { title: "Round 6 · Live Solana Agent (L40S · 16 steps)", score: "5/6 Live vs 4/6 Base", tone: "ok", detail: "Passed upgrade safety, Token-2022 fee delta, Orca IDL, CCTP V2, and USDC metadata in 10 reads vs 15 Base. SHA f84f94e4…" },
      { title: "Round 7 · Protocol & PDA Mastery (L40S · 11 steps)", score: "7/8 Live vs 6/8 Base", tone: "ok", detail: "Passed live Orca Whirlpool Anchor PDA state + Token-2022 transfer-fee extension in 21 turns vs 39 Base. SHA 6d9fd8bf…" },
      { title: "Round 8 · Blind Hylo & Autonomous Investigator (L40S · 21 steps)", score: "14/14 Live · 4/5 Reg", tone: "ok", detail: "100% (14/14) grounded on blind live mainnet incl. 5/5 Hylo exploit cases & .sol/Discord/Wayback in 21 reads (vs Base 3/6 on new cases). SHA 4e0fe3d0…" },
    ];
    ledger.replaceChildren();
    for (const r of rounds) {
      const card = element("div", undefined, "ledger-row");
      const top = element("div", undefined, "ledger-top");
      top.append(element("strong", r.title, "small"), badge(r.score, r.tone));
      card.append(top, element("p", r.detail, "muted xs"));
      ledger.append(card);
    }
  }

  function openPrintableBrief(rep, msg) {
    const escHtml = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const svgObj = window.CasebookGraph?.getDiagramSvg?.();
    const wallet = window.CasebookAuth?.getWallet?.();
    const m = rep.metrics || {};
    const timelineRows = (rep.timeline || []).map((h, i) => `
      <tr>
        <td>${i + 1}</td>
        <td>${escHtml(h.time_label)}</td>
        <td>${escHtml(h.chain)}</td>
        <td><code>${escHtml(h.from)}</code> → <code>${escHtml(h.to)}</code></td>
        <td>${escHtml(h.amount)}</td>
        <td>${h.url ? `<a href="${escHtml(h.url)}" target="_blank" rel="noopener">${escHtml(h.tx)}</a>` : `<code>${escHtml(h.tx)}</code>`} (${escHtml(h.evidence)})</td>
      </tr>`).join("");

    const sectionBlocks = (rep.posts || []).map(p => `<section class="sec"><pre>${escHtml(p)}</pre></section>`).join("");
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Casebook Forensic Brief</title>
<style>
  body { font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #0f172a; background: #fff; margin: 0; padding: 32px 36px; line-height: 1.55; }
  header { border-bottom: 2px solid #0f172a; padding-bottom: 14px; margin-bottom: 22px; display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; }
  h1 { margin: 0; font-size: 22px; letter-spacing: -0.02em; }
  .meta { font-family: "IBM Plex Mono", Consolas, monospace; font-size: 11.5px; color: #475569; margin-top: 6px; }
  .kpis { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 20px; }
  .kpi { border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px 12px; min-width: 110px; }
  .kpi span { display: block; font: 600 10px "IBM Plex Mono", monospace; text-transform: uppercase; color: #64748b; }
  .kpi strong { font: 600 15px "IBM Plex Mono", monospace; color: #0f172a; }
  .diagram { margin: 18px 0 22px; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; background: #0b0d14; overflow: hidden; }
  .diagram svg { width: 100%; height: auto; display: block; }
  table { width: 100%; border-collapse: collapse; margin: 14px 0 22px; font-size: 12px; }
  th, td { border: 1px solid #cbd5e1; padding: 7px 9px; text-align: left; vertical-align: top; }
  th { background: #f1f5f9; font-weight: 600; }
  code { font-family: "IBM Plex Mono", Consolas, monospace; font-size: 11px; }
  .sec { margin-bottom: 14px; padding: 12px 14px; border: 1px solid #e2e8f0; border-radius: 6px; page-break-inside: avoid; }
  .sec pre { margin: 0; white-space: pre-wrap; font-family: inherit; font-size: 12.5px; line-height: 1.6; }
  .print-btn { padding: 8px 14px; border-radius: 6px; border: 1px solid #0f172a; background: #0f172a; color: #fff; font-size: 12.5px; cursor: pointer; }
  @media print { .print-btn { display: none; } body { padding: 12px; } }
</style></head><body>
  <header>
    <div>
      <h1>Casebook Forensic Investigation Brief</h1>
      <div class="meta">Generated ${escHtml(new Date().toUTCString())} · Engine: ${escHtml(msg?.model || "Anadu")}${wallet ? ` · Analyst: ${escHtml(wallet)}` : ""}</div>
    </div>
    <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
  </header>
  <div class="kpis">
    ${m.total_usd > 0 ? `<div class="kpi"><span>Traced Value</span><strong>~$${Number(m.total_usd).toLocaleString()}</strong></div>` : ""}
    <div class="kpi"><span>Receipts</span><strong>${escHtml(rep.receipt_count || 0)}</strong></div>
    <div class="kpi"><span>Lean 4 Proofs</span><strong>${escHtml(rep.proof_count || 0)}</strong></div>
    <div class="kpi"><span>Flow Hops</span><strong>${escHtml(m.hop_count || 0)}</strong></div>
    ${m.spoof_count ? `<div class="kpi"><span>Spoofs Filtered</span><strong>${escHtml(m.spoof_count)}</strong></div>` : ""}
  </div>
  ${svgObj?.svg ? `<h2 style="font-size:15px;margin:0 0 8px">Verified Flow Graph</h2><div class="diagram">${svgObj.svg}</div>` : ""}
  ${timelineRows ? `<h2 style="font-size:15px;margin:0 0 8px">Chronological Fund-Flow Table</h2><table><thead><tr><th>#</th><th>Time / Block</th><th>Chain</th><th>From → To</th><th>Amount</th><th>Tx / Receipt</th></tr></thead><tbody>${timelineRows}</tbody></table>` : ""}
  <h2 style="font-size:15px;margin:0 0 8px">Forensic Dossier</h2>
  ${sectionBlocks}
</body></html>`;

    const win = window.open("", "_blank", "noopener");
    if (win) {
      win.document.open();
      win.document.write(html);
      win.document.close();
      setTimeout(() => { try { win.focus(); } catch {} }, 150);
    } else {
      downloadText("casebook-forensic-brief.html", html, "text/html;charset=utf-8");
      window.Casebook.toast("Pop-up blocked — downloaded printable forensic brief (.html)");
    }
  }

  if (window.Casebook) {
    window.Casebook.loadAnaduThread = loadThreadById;
    window.Casebook.openThread = id => {
      window.Casebook.selectView("investigate");
      loadThreadById(id);
    };
  }

  renderChatLog();
  renderEvidenceFeed();
  renderLedger();
  restoreInitialThread();

  /* ---------- Route Deep-Link Handling ---------- */
  window.Casebook.onRoute(route => {
    const section = route.params.get("section") || "";
    if (route.view === "explorer" && (section === "traces" || route.legacy === "trace" || route.legacy === "receipts")) {
      const sig = route.params.get("signature");
      const prog = route.params.get("program") || "";
      if (sig && window.Casebook.keyBytes(sig) === 64) {
        runTrace(sig, prog, !localServer && sig === reference?.signature);
      }
    } else if (route.view === "explorer" && (section === "programs" || route.legacy === "program")) {
      const pid = route.params.get("program");
      if (pid && window.Casebook.keyBytes(pid) === 32) {
        runProgram(pid);
      }
    }
  });
})();
