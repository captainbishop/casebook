"use strict";

/* ==========================================================================
   Casebook Analyst Profile (#profile)
   Wallet-scoped profile identity, editable display name/handle/bio, KPI
   metrics, and tabbed past activity history (Anadu threads, Ed25519 proof
   bundles, saved Flow Canvases, private entity labels, and watchlists).
   ========================================================================== */

(() => {
  const el = id => document.getElementById(id);
  let activeTab = "all";
  let lastProfileData = null;

  function authHeaders(extra = {}) {
    return window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders(extra) : { ...extra };
  }

  function renderIdenticon(seedStr, host) {
    if (!host) return;
    host.replaceChildren();
    const s = String(seedStr || "casebook-local");
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    for (let row = 0; row < 5; row++) {
      for (let col = 0; col < 5; col++) {
        const mirror = col < 3 ? col : 4 - col;
        const bit = ((h >>> ((row * 3 + mirror) % 24)) ^ (s.charCodeAt((row * 5 + mirror) % s.length) || 0)) & 1;
        const cellDiv = document.createElement("span");
        if (bit) cellDiv.className = "on";
        host.append(cellDiv);
      }
    }
  }

  function fmtRelTime(iso) {
    if (!iso) return "—";
    try {
      return fmtTime(iso);
    } catch {
      return String(iso).slice(0, 19);
    }
  }

  function paintProfile(data) {
    lastProfileData = data;
    const isAuth = Boolean(data?.authenticated && data?.wallet && data.wallet !== "local");
    const wallet = data?.wallet || "local";
    const prof = data?.profile || {};
    const counts = data?.counts || {};
    const session = window.CasebookAuth?.getSession?.();

    renderIdenticon(wallet, el("profile-identicon"));

    const nameEl = el("profile-display-name");
    const handleEl = el("profile-handle");
    const bioEl = el("profile-bio");
    const walletEl = el("profile-wallet-addr");
    const badgesEl = el("profile-badges");
    const actionsEl = el("profile-header-actions");

    if (nameEl) {
      nameEl.textContent = prof.display_name || (isAuth ? `Analyst ${short(wallet)}` : "Local Workspace Analyst");
    }
    if (handleEl) {
      const bits = [];
      if (prof.handle) bits.push(`@${prof.handle}`);
      if (prof.focus) bits.push(prof.focus);
      handleEl.textContent = bits.join(" · ") || (isAuth ? "Solana Ed25519 verified profile" : "Connect a Solana wallet to sync across sessions");
    }
    if (bioEl) {
      bioEl.textContent = prof.bio || (isAuth
        ? "All Anadu threads, flow canvases, private labels, watchlists, and signed #case proof bundles tied to this wallet."
        : "Your local investigations are saved below. Connect Phantom, Solflare, Jupiter, Backpack, or OKX to claim them into your permanent wallet profile.");
    }
    if (walletEl) {
      walletEl.textContent = isAuth ? wallet : "Local browser workspace (not yet linked to a wallet)";
    }
    if (badgesEl) {
      badgesEl.replaceChildren();
      if (isAuth) {
        badgesEl.append(
          badge("Ed25519 Verified", "ok"),
          badge(session?.provider || "Solana Wallet", "info"),
        );
      } else {
        badgesEl.append(badge("Local Session", "warn"));
      }
      if (counts.signed_bundles > 0) {
        badgesEl.append(badge(`${counts.signed_bundles} Signed Proof${counts.signed_bundles > 1 ? "s" : ""}`, "ok"));
      }
    }
    if (actionsEl) {
      actionsEl.replaceChildren();
      if (isAuth) {
        const editBtn = element("button", "Edit Profile", "btn secondary xs");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => {
          const panel = el("profile-edit-panel");
          if (panel) panel.hidden = !panel.hidden;
        });
        const copyBtn = element("button", "Copy Address", "btn ghost xs");
        copyBtn.type = "button";
        copyBtn.addEventListener("click", () => window.Casebook?.copyText?.(wallet, "Copied Solana wallet address"));
        const expLink = sourceLink(`https://explorer.solana.com/address/${wallet}`, "Explorer ↗");
        expLink.className = "btn ghost xs";
        const discBtn = element("button", "Disconnect", "btn ghost xs");
        discBtn.type = "button";
        discBtn.addEventListener("click", () => window.CasebookAuth?.disconnectWallet?.());
        actionsEl.append(editBtn, copyBtn, expLink, discBtn);
      } else {
        const connBtn = element("button", "Connect Solana Wallet", "btn primary compact");
        connBtn.type = "button";
        connBtn.addEventListener("click", () => window.CasebookAuth?.openWalletModal?.());
        const editBtn = element("button", "Edit Local Profile", "btn ghost xs");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => {
          const panel = el("profile-edit-panel");
          if (panel) panel.hidden = !panel.hidden;
        });
        actionsEl.append(connBtn, editBtn);
      }
    }

    // Hydrate edit form fields
    const form = el("profile-edit-form");
    if (form) {
      form.elements.display_name.value = prof.display_name || "";
      form.elements.handle.value = prof.handle || "";
      form.elements.focus.value = prof.focus || "";
      form.elements.bio.value = prof.bio || "";
    }

    // 4 KPI Cards
    const kpiEl = el("profile-kpis");
    if (kpiEl) {
      kpiEl.replaceChildren();
      const mkKpi = (lbl, val, sub) => {
        const card = element("div", undefined, "kpi-card");
        card.append(
          element("span", lbl, "kpi-label"),
          element("strong", String(val), "kpi-value mono"),
          element("span", sub, "kpi-sub"),
        );
        return card;
      };
      kpiEl.append(
        mkKpi("Anadu Threads", counts.threads ?? 0, `${counts.total_messages ?? 0} messages · ${counts.total_evidence ?? 0} receipts`),
        mkKpi("Proof Bundles", counts.bundles ?? 0, `${counts.signed_bundles ?? 0} Ed25519 signed`),
        mkKpi("Saved Canvases & Labels", `${counts.cases ?? 0} / ${counts.labels ?? 0}`, "Flow graphs & private tags"),
        mkKpi("Watchlists", counts.watchlists ?? 0, "Monitored addresses"),
      );
    }

    renderActivityTab();
  }

  function renderActivityTab() {
    const out = el("profile-activity-list");
    if (!out || !lastProfileData) return;
    out.replaceChildren();

    document.querySelectorAll("[data-profile-tab]").forEach(btn => {
      btn.setAttribute("aria-selected", String(btn.dataset.profileTab === activeTab));
    });

    const addEmpty = msg => {
      out.append(element("p", msg, "desk-note"));
    };

    if (activeTab === "all") {
      const items = lastProfileData.activity || [];
      if (!items.length) {
        addEmpty("No activity recorded yet. Start an investigation in Anadu, save a Flow Canvas, or publish a proof bundle to populate your profile timeline.");
        return;
      }
      for (const item of items) {
        const row = element("div", undefined, "case-list-row");
        const left = element("div");
        const top = element("div", undefined, "head-actions");
        const tone = item.kind === "bundle" ? (item.signed ? "ok" : "info")
          : item.kind === "thread" ? "info"
          : item.kind === "case" ? "neutral"
          : item.kind === "watchlist" ? "warn" : "neutral";
        top.append(badge(item.badge || item.kind, tone), element("strong", item.title, "small"));
        left.append(top, element("div", `${item.subtitle} · ${fmtRelTime(item.timestamp)}`, "mono xs muted"));
        const act = element("button", item.kind === "bundle" ? "Verify ↗" : item.kind === "thread" ? "Resume →" : item.kind === "case" ? "Open Canvas →" : "Inspect →", "btn secondary xs");
        act.type = "button";
        act.addEventListener("click", () => {
          if (item.kind === "thread") {
            selectView("investigate");
            window.Casebook?.loadAnaduThread?.(item.id);
          } else if (item.kind === "bundle") {
            window.Casebook?.openPublishedCase?.(item.id);
          } else if (item.kind === "case") {
            selectView("investigate");
            window.CasebookGraph?.loadCase?.(item.id);
          } else {
            window.Casebook?.openWallet?.(item.id);
          }
        });
        row.append(left, act);
        out.append(row);
      }
      return;
    }

    if (activeTab === "threads") {
      const threads = lastProfileData.threads || [];
      if (!threads.length) { addEmpty("No saved Anadu threads yet. Prompt Anadu to begin your first investigation."); return; }
      for (const t of threads) {
        const row = element("div", undefined, "case-list-row");
        const left = element("div");
        left.append(
          element("strong", t.title, "small"),
          element("div", `${t.message_count} messages · ${t.evidence_count} receipts · ${t.node_count} nodes · ${fmtRelTime(t.updated_at)}`, "mono xs muted"),
        );
        const acts = element("div", undefined, "head-actions");
        const openBtn = element("button", "Resume in Anadu →", "btn primary xs");
        openBtn.type = "button";
        openBtn.addEventListener("click", () => {
          selectView("investigate");
          window.Casebook?.loadAnaduThread?.(t.id);
        });
        acts.append(openBtn);
        row.append(left, acts);
        out.append(row);
      }
      return;
    }

    if (activeTab === "bundles") {
      const bundles = lastProfileData.bundles || [];
      if (!bundles.length) { addEmpty("No published proof bundles yet. Generate a Forensic Dossier in Anadu and click Publish Proof Bundle."); return; }
      for (const b of bundles) {
        const row = element("div", undefined, "case-list-row");
        const left = element("div");
        const top = element("div", undefined, "head-actions");
        top.append(element("strong", b.title, "small"), badge(b.signed ? "Ed25519 Signed" : "SHA-256 Verified", b.signed ? "ok" : "info"));
        left.append(top, element("div", `${b.receipt_count} receipts · ${b.proof_count} Lean 4 · sha256:${String(b.bundle_sha256 || "").slice(0, 12)}… · ${fmtRelTime(b.created_at)}`, "mono xs muted"));
        const acts = element("div", undefined, "head-actions");
        const viewBtn = element("button", "Verify & View ↗", "btn primary xs");
        viewBtn.type = "button";
        viewBtn.addEventListener("click", () => window.Casebook?.openPublishedCase?.(b.bundle_id));
        const cpBtn = element("button", "Copy Link", "btn ghost xs");
        cpBtn.type = "button";
        cpBtn.addEventListener("click", () => window.Casebook?.copyText?.(window.CasebookBundles?.shareUrlFor?.(b.bundle_id), "Copied shareable proof bundle URL"));
        acts.append(viewBtn, cpBtn);
        row.append(left, acts);
        out.append(row);
      }
      return;
    }

    if (activeTab === "cases") {
      const cases = lastProfileData.cases || [];
      const labels = lastProfileData.labels || [];
      if (!cases.length && !labels.length) { addEmpty("No saved flow canvases or private entity labels yet."); return; }
      if (cases.length) {
        out.append(element("h4", `Saved Flow Canvases (${cases.length})`, "small-heading"));
        for (const c of cases) {
          const row = element("div", undefined, "case-list-row");
          const left = element("div");
          left.append(
            element("strong", c.title, "small"),
            element("div", `${c.node_count} nodes · ${c.edge_count} edges · ${c.item_count} evidence items · ${fmtRelTime(c.updated_at)}`, "mono xs muted"),
          );
          const openBtn = element("button", "Open Canvas →", "btn secondary xs");
          openBtn.type = "button";
          openBtn.addEventListener("click", () => {
            selectView("investigate");
            window.CasebookGraph?.loadCase?.(c.id);
          });
          row.append(left, openBtn);
          out.append(row);
        }
      }
      if (labels.length) {
        out.append(element("h4", `Private Entity Labels (${labels.length})`, "small-heading"));
        const { container, body } = makeTable(["Label", "Address", "Category", "Note"]);
        for (const lb of labels) {
          const tr = element("tr");
          cell(tr, lb.name);
          const aBtn = monoNode("button", short(lb.address), "data-link");
          aBtn.type = "button";
          aBtn.addEventListener("click", () => window.Casebook?.openWallet?.(lb.address));
          cell(tr, aBtn);
          cell(tr, badge(lb.category || "custom", "neutral"));
          cell(tr, lb.note || "—", "xs muted");
          body.append(tr);
        }
        out.append(container);
      }
      return;
    }

    if (activeTab === "watchlists") {
      const watchlists = lastProfileData.watchlists || [];
      if (!watchlists.length) { addEmpty("No addresses on your watchlist yet."); return; }
      const { container, body } = makeTable(["Label", "Address", "List", "Action"]);
      for (const w of watchlists) {
        const tr = element("tr");
        cell(tr, w.label || "—");
        cell(tr, short(w.address), "mono xs");
        cell(tr, badge(w.list_name || "Default", "info"));
        const btn = element("button", "Inspect →", "btn ghost xs");
        btn.type = "button";
        btn.addEventListener("click", () => window.Casebook?.openWallet?.(w.address));
        cell(tr, btn);
        body.append(tr);
      }
      out.append(container);
    }
  }

  async function refreshProfile() {
    if (!localServer) return;
    showStatus("#profile-status", "Loading analyst profile & activity…");
    try {
      const resp = await fetch("/api/profile", { headers: authHeaders({ Accept: "application/json" }) });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Could not load analyst profile.");
      paintProfile(data);
      showStatus("#profile-status", "");
    } catch (err) {
      showStatus("#profile-status", err.message);
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-profile-tab]").forEach(btn => {
      btn.addEventListener("click", () => {
        activeTab = btn.dataset.profileTab || "all";
        renderActivityTab();
      });
    });

    el("profile-edit-form")?.addEventListener("submit", async ev => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      showStatus("#profile-status", "Saving profile…");
      try {
        const resp = await fetch("/api/profile", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
          body: JSON.stringify({
            display_name: fd.get("display_name") || "",
            handle: fd.get("handle") || "",
            focus: fd.get("focus") || "",
            bio: fd.get("bio") || "",
          }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Could not save profile.");
        paintProfile(data);
        const panel = el("profile-edit-panel");
        if (panel) panel.hidden = true;
        showStatus("#profile-status", "");
        window.Casebook?.toast?.("Saved analyst profile");
      } catch (err) {
        showStatus("#profile-status", err.message);
      }
    });

    el("profile-refresh-btn")?.addEventListener("click", () => refreshProfile());

    if (typeof onRoute === "function") {
      onRoute(route => {
        if (route.view === "profile") refreshProfile();
      });
    }
    window.addEventListener("casebook:auth", () => {
      if (parseRoute().view === "profile") refreshProfile();
    });
  });

  window.CasebookProfile = { refreshProfile };
})();
