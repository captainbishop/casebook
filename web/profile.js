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
      nameEl.textContent = prof.display_name || (isAuth ? short(wallet) : "Local Workspace");
    }
    if (handleEl) {
      const bits = [];
      if (prof.handle) bits.push(`@${prof.handle}`);
      if (prof.focus) bits.push(prof.focus);
      if (isAuth) bits.push(short(wallet));
      handleEl.textContent = bits.join(" · ") || "Local session · Connect wallet to sync";
    }
    if (bioEl) {
      const bioText = String(prof.bio || "").trim();
      bioEl.textContent = bioText;
      bioEl.hidden = !bioText;
    }
    if (walletEl) {
      walletEl.textContent = isAuth ? wallet : "";
      walletEl.hidden = !isAuth;
    }
    if (badgesEl) {
      badgesEl.replaceChildren();
      if (isAuth) {
        badgesEl.append(badge(session?.provider || "Verified", "ok"));
      } else {
        badgesEl.append(badge("Local", "neutral"));
      }
    }
    if (actionsEl) {
      actionsEl.replaceChildren();
      if (isAuth) {
        const editBtn = element("button", "Edit", "btn ghost xs");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => {
          const panel = el("profile-edit-panel");
          if (panel) panel.hidden = !panel.hidden;
        });
        const copyBtn = element("button", "Copy", "btn ghost xs");
        copyBtn.type = "button";
        copyBtn.addEventListener("click", () => window.Casebook?.copyText?.(wallet, "Copied Solana wallet address"));
        const discBtn = element("button", "Disconnect", "btn ghost xs");
        discBtn.type = "button";
        discBtn.addEventListener("click", () => window.CasebookAuth?.disconnectWallet?.());
        actionsEl.append(editBtn, copyBtn, discBtn);
      } else {
        const editBtn = element("button", "Edit", "btn ghost xs");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => {
          const panel = el("profile-edit-panel");
          if (panel) panel.hidden = !panel.hidden;
        });
        const connBtn = element("button", "Connect Wallet", "btn primary xs");
        connBtn.type = "button";
        connBtn.addEventListener("click", () => window.CasebookAuth?.openWalletModal?.());
        actionsEl.append(editBtn, connBtn);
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

    // Minimalist hairline stat bar
    const kpiEl = el("profile-kpis");
    if (kpiEl) {
      kpiEl.replaceChildren();
      const mkStat = (lbl, val) => {
        const item = element("div", undefined, "profile-stat-item");
        item.append(
          element("span", String(val), "profile-stat-num"),
          element("span", lbl, "profile-stat-label"),
        );
        return item;
      };
      kpiEl.append(
        mkStat("Threads", counts.threads ?? 0),
        mkStat("Proofs", counts.bundles ?? 0),
        mkStat("Canvases", counts.cases ?? 0),
        mkStat("Watchlists", counts.watchlists ?? 0),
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

    const makeRow = (tone, title, meta, actionLabel, onClick) => {
      const row = element("div", undefined, "profile-row");
      const main = element("div", undefined, "profile-row-main");
      const titleWrap = element("div", undefined, "profile-row-title");
      titleWrap.append(element("span", undefined, `profile-dot ${tone}`), element("strong", title));
      main.append(titleWrap, element("div", meta, "mono xs muted"));
      const btn = element("button", actionLabel, "btn ghost xs");
      btn.type = "button";
      btn.addEventListener("click", onClick);
      row.append(main, btn);
      return row;
    };

    if (activeTab === "all") {
      const items = lastProfileData.activity || [];
      if (!items.length) {
        addEmpty("No past activity yet.");
        return;
      }
      for (const item of items) {
        const tone = item.kind === "bundle" ? (item.signed ? "ok" : "info")
          : item.kind === "thread" ? "info"
          : item.kind === "watchlist" ? "warn" : "";
        const label = item.kind === "bundle" ? "Verify →" : item.kind === "thread" ? "Resume →" : item.kind === "case" ? "Open →" : "Inspect →";
        out.append(makeRow(
          tone,
          item.title,
          `${item.badge || item.kind} · ${item.subtitle} · ${fmtRelTime(item.timestamp)}`,
          label,
          () => {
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
          },
        ));
      }
      return;
    }

    if (activeTab === "threads") {
      const threads = lastProfileData.threads || [];
      if (!threads.length) { addEmpty("No saved Anadu threads yet."); return; }
      for (const t of threads) {
        out.append(makeRow(
          "info",
          t.title,
          `${t.message_count} msgs · ${t.evidence_count} receipts · ${t.node_count} nodes · ${fmtRelTime(t.updated_at)}`,
          "Resume →",
          () => {
            selectView("investigate");
            window.Casebook?.loadAnaduThread?.(t.id);
          },
        ));
      }
      return;
    }

    if (activeTab === "bundles") {
      const bundles = lastProfileData.bundles || [];
      if (!bundles.length) { addEmpty("No published proof bundles yet."); return; }
      for (const b of bundles) {
        out.append(makeRow(
          b.signed ? "ok" : "info",
          b.title,
          `${b.signed ? "Ed25519 Signed" : "SHA-256"} · ${b.receipt_count} receipts · ${b.proof_count} Lean 4 · ${fmtRelTime(b.created_at)}`,
          "Verify →",
          () => window.Casebook?.openPublishedCase?.(b.bundle_id),
        ));
      }
      return;
    }

    if (activeTab === "cases") {
      const cases = lastProfileData.cases || [];
      const labels = lastProfileData.labels || [];
      if (!cases.length && !labels.length) { addEmpty("No saved canvases or labels yet."); return; }
      for (const c of cases) {
        out.append(makeRow(
          "",
          c.title,
          `${c.node_count} nodes · ${c.edge_count} edges · ${fmtRelTime(c.updated_at)}`,
          "Open →",
          () => {
            selectView("investigate");
            window.CasebookGraph?.loadCase?.(c.id);
          },
        ));
      }
      for (const lb of labels) {
        out.append(makeRow(
          "info",
          `${lb.name} (${short(lb.address)})`,
          `${lb.category || "label"}${lb.note ? ` · ${lb.note}` : ""}`,
          "Inspect →",
          () => window.Casebook?.openWallet?.(lb.address),
        ));
      }
      return;
    }

    if (activeTab === "watchlists") {
      const watchlists = lastProfileData.watchlists || [];
      if (!watchlists.length) { addEmpty("No watched addresses yet."); return; }
      for (const w of watchlists) {
        out.append(makeRow(
          "warn",
          w.label || short(w.address),
          `${short(w.address)} · ${w.list_name || "Default"}`,
          "Inspect →",
          () => window.Casebook?.openWallet?.(w.address),
        ));
      }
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
