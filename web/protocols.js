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
  const DRAFT_KEY_PREFIX = "casebook-anadu-active-thread-v1:";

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
      observations: m.observations || [],
      proofs: m.proofs || [],
      thoughts: m.thoughts || [],
      assembled_case: m.assembled_case || null,
      report: m.report || null,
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
      return;
    }
    try {
      const resp = await fetch("/api/threads", {
        headers: (window.CasebookAuth?.authHeaders || (h => h))({ Accept: "application/json" }),
      });
      if (resp.ok) {
        const data = await resp.json();
        savedThreads = data.threads || [];
      }
    } catch {}
    renderHistoryDrawer();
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
      title: "Wallet · .sol / .eth",
      desc: "Balances, outflows & spoof scan",
      prefill: "Investigate vitalik.eth: resolve its address, check balance, recent activity, and flag any address-poisoning dust.",
    },
    {
      title: "Tx & CPI Tree",
      desc: "Nested CPI calls & Lean 4 check",
      prefill: "Trace transaction ",
    },
    {
      title: "Program · PDA",
      desc: "Upgrade authority & Anchor IDL",
      prefill: "Audit Solana program ",
    },
    {
      title: "Cross-Chain Bridge",
      desc: "CCTP, Relay, Mayan, deBridge, Socket",
      prefill: "Trace cross-chain bridge transaction ",
    },
  ];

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

  function renderChatLog() {
    const log = el("anadu-chat-log");
    if (!log) return;
    log.replaceChildren();
    if (!chatHistory.length) {
      const wrap = element("div", undefined, "anadu-empty");
      const hero = element("div", undefined, "anadu-empty-hero");
      hero.append(
        element("span", "ANADU · 20 LIVE TOOLS", "overline"),
        element("h2", "Start a case"),
      );
      const grid = element("div", undefined, "starter-grid");
      for (const s of STARTERS) {
        const card = element("button", undefined, "starter-card");
        card.type = "button";
        card.append(element("strong", s.title), element("span", s.desc));
        card.addEventListener("click", () => {
          const box = el("anadu-chat-input");
          if (box) { box.value = s.prefill; box.focus(); }
        });
        grid.append(card);
      }
      wrap.append(hero, grid);
      log.append(wrap);
      return;
    }
    for (const msg of chatHistory) {
      const box = element("article", undefined, "chat-msg " + msg.role);
      const head = element("div", undefined, "chat-msg-head");
      const author = element("div", undefined, "chat-author");
      if (msg.role === "assistant") {
        const av = document.createElement("img");
        av.src = "anadu-avatar.png";
        av.alt = "Anadu";
        av.className = "anadu-msg-avatar";
        author.append(av);
      }
      author.append(element("strong", msg.role === "user" ? "Investigator" : "Anadu", "small"));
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

      box.append(element("div", msg.text, "chat-msg-body"));

      if (msg.role === "assistant") {
        const timeline = element("div", undefined, "step-timeline");
        for (const obs of msg.observations || []) {
          if (obs.proof) {
            timeline.append(element("span", `✓ Lean 4 · ${obs.proof.kind || "proof"} (${obs.proof.status})`, "step-pill proof"));
          } else if (obs.evidence && obs.request) {
            const t = obs.request.tool, k = obs.request.key || "";
            const labelTxt = `${obs.evidence} · ${t}${obs.request.path ? " #" + obs.request.path : ""}${k ? " · " + short(k) : ""}`;
            const pill = element("button", labelTxt, "step-pill");
            pill.type = "button";
            pill.title = JSON.stringify(obs.request);
            pill.addEventListener("click", () => {
              if (t === "trace") window.Casebook.openTrace(k);
              else if (t === "program") window.Casebook.openProgram(k);
              else if (t === "account") { window.Casebook.openProgram(); runAccountDecode(k); }
              else if (t === "bridge" || t === "bridge_agg") window.Casebook.openBridge(k);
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
          if (m.spoof_count) chips.append(badge(`${m.spoof_count} spoofs filtered`, "bad"));
          if (chips.childNodes.length) headTitle.append(chips);
          repHead.append(headTitle);

          const repActs = element("div", undefined, "head-actions");
          if (rep.social_posts?.length) {
            const viewMode = msg.reportView || "sections";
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
          const cpBtn = element("button", "Copy Full", "btn secondary xs"); cpBtn.type = "button";
          cpBtn.addEventListener("click", () => window.Casebook.copyText(rep.thread_text, "Copied full investigative thread"));
          const dlBtn = element("button", "Download .md", "btn ghost xs"); dlBtn.type = "button";
          dlBtn.addEventListener("click", () => downloadText("casebook-investigation-dossier.md", rep.markdown, "text/markdown;charset=utf-8"));
          const pdfBtn = element("button", "Print / PDF Brief", "btn ghost xs"); pdfBtn.type = "button";
          pdfBtn.addEventListener("click", () => openPrintableBrief(rep, msg));
          repActs.append(cpBtn, dlBtn, pdfBtn);
          repHead.append(repActs);
          repCard.append(repHead);

          const itemsToShow = (msg.reportView === "social" && rep.social_posts?.length) ? rep.social_posts : rep.posts;
          for (const post of itemsToShow) {
            const postEl = element("div", undefined, "report-post");
            postEl.append(element("div", post, "report-post-body"));
            if (msg.reportView === "social") {
              postEl.append(element("div", `${post.length}/280`, "mono xs muted report-char-count"));
            }
            repCard.append(postEl);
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
    const pulse = element("span", undefined, "anadu-anim-pulse");
    const orbit = element("span", undefined, "anadu-anim-orbit");
    const corners = element("span", undefined, "anadu-anim-corners");
    const img = document.createElement("img");
    img.src = "anadu-avatar.png";
    img.alt = "Anadu";
    img.className = "anadu-anim-avatar";
    const scan = element("span", undefined, "anadu-anim-scan");
    stage.append(pulse, orbit, corners, img, scan);
    return stage;
  }

  function phaseForTool(tool) {
    const t = String(tool || "").toLowerCase();
    if (t === "lean4") return { phase: "verifying", pill: "Proving · Lean 4" };
    if (["auto_trace", "graph", "multichain", "bridge", "bridge_agg", "history", "archive", "feed"].includes(t)) {
      return { phase: "tracking", pill: "Tracking" };
    }
    if (["trace", "program", "source", "account", "cluster", "scorecard", "launch", "pnl", "impersonator", "portfolio"].includes(t)) {
      return { phase: "unbundling", pill: "Unbundling" };
    }
    if (["identity", "net_intel", "web_archive", "osint", "attribution", "sql"].includes(t)) {
      return { phase: "tracking", pill: "Scanning" };
    }
    return { phase: "thinking", pill: "Thinking" };
  }

  function makeThinkingCard(onStop) {
    const card = element("article", undefined, "thinking-card");
    card.dataset.phase = "thinking";
    const head = element("div", undefined, "thinking-head");
    const status = element("div", undefined, "thinking-status");
    const copyWrap = element("div", undefined, "thinking-status-copy");
    const phaseRow = element("div", undefined, "thinking-phase-row");
    const phasePill = element("span", "Thinking", "thinking-phase-pill");
    phaseRow.append(phasePill);
    const labelSpan = element("span", "Connecting to Anadu…", "thinking-label-text");
    copyWrap.append(phaseRow, labelSpan);
    status.append(makeAnaduAnimStage(), copyWrap);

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
      setPhase: (phase, pillText) => {
        card.dataset.phase = phase || "thinking";
        if (pillText) phasePill.textContent = pillText;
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
    if (!q) return;
    if (activeRunController) {
      activeRunController.abort();
      activeRunController = null;
    }
    const form = el("anadu-chat-form");
    const submit = form.querySelector("[type=submit]");
    submit.disabled = true;
    chatHistory.push({ role: "user", text: q });
    renderChatLog();
    if (chatHistory.length === 1) {
      activeThreadId = null;
      activeCaseSeed = null;
      window.CasebookGraph?.clearGraph("");
    }
    saveActiveThread();

    const logEl = el("anadu-chat-log");
    const controller = new AbortController();
    activeRunController = controller;
    const tc = makeThinkingCard(() => {
      controller.abort();
      window.Casebook.toast("Run stopped. Type a follow-up to redirect Anadu.");
      el("anadu-chat-input")?.focus();
    });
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

    const addStepRow = (text, cls = "") => {
      const row = element("div", text, "live-step-row " + cls);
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
        body: JSON.stringify({ question: q, seed: activeCaseSeed, history: priorHistory, deep }),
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
            tc.setPhase("thinking", "Thinking");
            tc.labelSpan.textContent = ev.message || "Thinking…";
            if (!hasThoughtText && ev.message) tc.thoughtBox.textContent = ev.message;
          } else if (ev.type === "thought") {
            tc.setPhase("thinking", "Thinking");
            tc.labelSpan.textContent = "Reasoning over evidence…";
            appendThought(ev.step, ev.delta);
          } else if (ev.type === "answer_delta") {
            tc.setPhase("writing", "Writing");
            tc.labelSpan.textContent = "Writing forensic brief…";
            tc.thoughtStepBadge.textContent = "Done";
            pendingAnswer += ev.delta || "";
            scheduleFlush();
          } else if (ev.type === "tool_start") {
            if (streamFlushRaf) { cancelAnimationFrame(streamFlushRaf); flushStream(); }
            const p = phaseForTool(ev.tool);
            tc.setPhase(p.phase, p.pill);
            tc.labelSpan.textContent = ev.message || `Running ${ev.tool}…`;
            tc.thoughtStepBadge.textContent = p.pill;
            pendingAnswer = "";
            tc.liveAnswer.textContent = "";
            tc.liveAnswer.hidden = true;
            addStepRow(`▸ ${ev.tool} · ${short(ev.key || "")}`);
          } else if (ev.type === "tool_done") {
            addStepRow(`✓ ${ev.evidence} · ${ev.request?.tool || "read"} completed`, "done");
            if (ev.assembled_case?.graph?.nodes?.length) {
              if (chatHistory.length > 1) window.CasebookGraph?.mergeCaseObject?.(ev.assembled_case);
              else window.CasebookGraph?.loadCaseObject(ev.assembled_case);
            }
          } else if (ev.type === "proof") {
            tc.setPhase("verifying", "Lean 4 Verified");
            addStepRow(`✓ Lean 4 (${ev.proof?.kind || "check"}): ${ev.proof?.status}`, "proof");
          } else if (ev.type === "tool_error") {
            addStepRow(`✗ ${ev.tool}: ${ev.error}`);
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
          role: "assistant", question: q, text: finalData.answer, model: finalData.model, mode: finalData.mode,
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
          role: "assistant", question: q,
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

  el("anadu-chat-input")?.addEventListener("focus", warmAnaduEngine);
  window.Casebook?.onRoute?.(route => {
    if (route.view === "investigate") warmAnaduEngine();
  });

  el("anadu-chat-form").addEventListener("submit", e => {
    e.preventDefault();
    const box = el("anadu-chat-input");
    const text = box.value.trim();
    if (!text) return;
    box.value = "";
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
