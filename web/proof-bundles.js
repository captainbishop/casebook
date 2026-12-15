"use strict";

/* ==========================================================================
   Casebook Verifiable Proof Bundles & Signed Case Publishing
   Packages investigations into canonical SHA-256 + Lean 4 bundles, signs
   off-chain with Ed25519 via Solana wallets, publishes #case/<id> links,
   and verifies both hosted bundles and uploaded .casebook.json artifacts.
   ========================================================================== */

(() => {
  const el = id => document.getElementById(id);

  function authHeaders(extra = {}) {
    return window.CasebookAuth?.authHeaders ? window.CasebookAuth.authHeaders(extra) : { ...extra };
  }

  function shareUrlFor(bundleId) {
    return `${location.origin}${location.pathname}#case/${encodeURIComponent(bundleId)}`;
  }

  function downloadBundleJson(bundleOrResp, fallbackName = "casebook-proof-bundle") {
    const bundle = bundleOrResp?.bundle || bundleOrResp;
    if (!bundle) return;
    const bid = bundle.bundle_id || fallbackName;
    const text = JSON.stringify(bundle, null, 2);
    const blob = new Blob([text], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${bid}.casebook.json`;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    window.Casebook?.toast?.(`Downloaded ${bid}.casebook.json`);
  }

  async function buildPreparePayload(rep, msg) {
    const snap = window.CasebookGraph?.getSnapshot?.() || { title: "", graph: { nodes: [], edges: [], memos: [] } };
    const graph = msg?.assembled_case?.graph?.nodes?.length ? msg.assembled_case.graph : (snap.graph || { nodes: [], edges: [], memos: [] });
    const title = (snap.title || rep?.title || msg?.question || "Forensic Investigation Bundle").slice(0, 160);
    const summary = (rep?.metrics && rep.metrics.total_usd > 0)
      ? `~$${Number(rep.metrics.total_usd).toLocaleString()} traced · ${rep.receipt_count || 0} receipts · ${rep.proof_count || 0} Lean 4 proofs`
      : `${rep?.receipt_count || 0} receipts · ${rep?.proof_count || 0} Lean 4 proofs`;

    const wallet = window.CasebookAuth?.isAuthenticated?.() ? window.CasebookAuth.getWallet() : null;
    const prepResp = await fetch("/api/bundles/prepare", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
      body: JSON.stringify({
        title,
        summary,
        category: "incident",
        question: msg?.question || "",
        answer: msg?.text || "",
        model: msg?.model || "Anadu",
        observations: msg?.observations || [],
        proofs: msg?.proofs || [],
        graph,
        report: rep || {},
        author_wallet: wallet,
      }),
    });
    const prep = await prepResp.json();
    if (!prepResp.ok) throw new Error(prep.error || "Failed to prepare proof bundle.");
    return { prep, wallet };
  }

  async function exportFromReport(rep, msg) {
    if (msg?.publishedBundle?.bundle) {
      downloadBundleJson(msg.publishedBundle.bundle);
      return msg.publishedBundle.bundle;
    }
    const { prep } = await buildPreparePayload(rep, msg);
    downloadBundleJson(prep.bundle);
    return prep.bundle;
  }

  async function publishFromReport(rep, msg) {
    if (!localServer) throw new Error("Publishing requires the live Casebook server.");
    const { prep, wallet } = await buildPreparePayload(rep, msg);

    let attestation = null;
    if (wallet && prep.signing_message) {
      window.Casebook?.toast?.("Approve Ed25519 proof-bundle signature in your Solana wallet…");
      const sigRes = await window.CasebookAuth.signMessage(prep.signing_message);
      attestation = {
        scheme: "solana-ed25519-v1",
        wallet: sigRes.wallet,
        signature: sigRes.signature,
      };
    }

    const pubResp = await fetch("/api/bundles", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
      body: JSON.stringify({ bundle: prep.bundle, attestation }),
    });
    const pub = await pubResp.json();
    if (!pubResp.ok) throw new Error(pub.error || "Failed to publish proof bundle.");

    const url = shareUrlFor(pub.bundle.bundle_id);
    window.Casebook?.copyText?.(url, `Published ${pub.bundle.bundle_id} · Share link copied`);
    refreshDashboardBundles();
    return pub;
  }

  function makeCheckCard(title, statusLabel, detail, tone = "neutral") {
    const card = element("div", undefined, "bundle-check-card");
    const head = element("div", undefined, "bundle-check-head");
    head.append(element("strong", title, "small"), badge(statusLabel, tone));
    card.append(head, element("div", detail, "mono xs muted wrap"));
    return card;
  }

  function renderVerificationState(bundle, verif, { fromFile = false } = {}) {
    const bannerEl = el("case-verify-banner");
    const checksEl = el("case-verify-checks");
    const bodyEl = el("case-bundle-body");
    if (!bannerEl || !checksEl || !bodyEl) return;

    bannerEl.replaceChildren();
    checksEl.replaceChildren();
    bodyEl.replaceChildren();

    const v = verif || {};
    const verdict = v.verdict || "tampered";
    const toneClass = verdict === "verified" ? "is-verified" : verdict === "verified_unsigned" ? "is-unsigned" : "is-tampered";
    bannerEl.className = `panel bundle-verify-banner ${toneClass}`;

    const bannerTop = element("div", undefined, "panel-head");
    const left = element("div");
    const statusTitle = verdict === "verified"
      ? "VERIFIED · ED25519 SIGNED + SHA-256 + LEAN 4"
      : verdict === "verified_unsigned"
        ? "VERIFIED · UNSIGNED (SHA-256 + LEAN 4)"
        : "TAMPERED / VERIFICATION FAILED";
    left.append(
      element("span", statusTitle, "overline"),
      element("h2", bundle.title || "Untitled Proof Bundle"),
      element("p", bundle.summary || bundle.payload?.question || "", "muted small"),
    );

    const actions = element("div", undefined, "head-actions");
    const reverifyBtn = element("button", "Re-Verify Live", "btn primary xs");
    reverifyBtn.type = "button";
    reverifyBtn.addEventListener("click", async () => {
      reverifyBtn.disabled = true;
      try {
        const resp = await fetch("/api/bundles/verify", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify(fromFile ? { bundle } : { bundle_id: bundle.bundle_id }),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Verification failed.");
        renderVerificationState(data.bundle || bundle, data.verification, { fromFile });
        window.Casebook?.toast?.(`Live verification: ${data.verification?.verdict}`);
      } catch (err) {
        window.Casebook?.toast?.(err.message);
      } finally {
        reverifyBtn.disabled = false;
      }
    });

    if (!fromFile && bundle.bundle_id) {
      const copyBtn = element("button", "Copy Share Link", "btn secondary xs");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => window.Casebook?.copyText?.(shareUrlFor(bundle.bundle_id), "Copied public bundle link"));
      actions.append(copyBtn);
    }

    const dlBtn = element("button", "Download .casebook.json", "btn ghost xs");
    dlBtn.type = "button";
    dlBtn.addEventListener("click", () => downloadBundleJson(bundle));

    if (bundle.payload?.graph?.nodes?.length) {
      const graphBtn = element("button", "Open in Flow Canvas", "btn ghost xs");
      graphBtn.type = "button";
      graphBtn.addEventListener("click", () => {
        window.CasebookGraph?.loadCaseObject({ title: bundle.title, graph: bundle.payload.graph });
        window.Casebook?.selectView?.("investigate");
      });
      actions.append(graphBtn);
    }

    actions.append(reverifyBtn, dlBtn);
    bannerTop.append(left, actions);

    const metaRow = element("div", undefined, "bundle-digest-row mono xs muted");
    metaRow.append(
      element("span", `ID: ${bundle.bundle_id || "external"}`),
      element("span", `Bundle SHA-256: ${short(v.integrity?.bundle_sha256 || bundle.digests?.bundle_sha256 || "")}`),
      element("span", `Author: ${bundle.author_wallet ? short(bundle.author_wallet) : "Unsigned local"}`),
      element("span", `Created: ${bundle.created_at ? new Date(bundle.created_at).toLocaleString() : "—"}`),
    );
    bannerEl.append(bannerTop, metaRow);

    // 4 Cryptographic Check Cards
    const integ = v.integrity || {};
    const rcpt = v.receipts || {};
    const sig = v.signature || {};
    const lean = v.lean || {};

    checksEl.append(
      makeCheckCard(
        "Bundle SHA-256",
        integ.ok ? "MATCH" : "MISMATCH",
        integ.bundle_sha256 || "—",
        integ.ok ? "ok" : "bad",
      ),
      makeCheckCard(
        "Receipts Merkle Root",
        rcpt.ok ? `${rcpt.matched || 0}/${rcpt.total || 0} VERIFIED` : "TAMPERED",
        rcpt.receipts_merkle_root || "—",
        rcpt.ok ? "ok" : "bad",
      ),
      makeCheckCard(
        "Ed25519 Attestation",
        sig.status === "verified" ? "SIGNED" : sig.status === "unsigned" ? "UNSIGNED" : "INVALID",
        sig.wallet ? `Signer ${sig.wallet}` : (sig.reason || "No wallet attestation attached"),
        sig.status === "verified" ? "ok" : sig.status === "unsigned" ? "warn" : "bad",
      ),
      makeCheckCard(
        "Lean 4 Proofs",
        lean.lean_available === false
          ? "UNAVAILABLE"
          : lean.ok
            ? (lean.checked ? `${lean.verified}/${lean.checked} PROVED` : "NO CLAIMS")
            : "CONTRADICTED",
        lean.lean_available === false
          ? (lean.reason || "Lean 4 binary unavailable")
          : lean.mismatches?.length
            ? `Mismatch on ${lean.mismatches.map(m => m.kind).join(", ")}`
            : `Re-checked ${lean.checked || 0} formal claim(s) via Casebook.lean`,
        lean.lean_available === false ? "warn" : lean.ok ? "ok" : "bad",
      ),
    );

    // Report section
    const rep = bundle.payload?.report || {};
    if (rep.posts?.length || bundle.payload?.answer) {
      const repPanel = element("section", undefined, "panel");
      const repHead = element("div", undefined, "panel-head");
      let viewMode = "full";
      repHead.append(element("div", undefined, ""));
      repHead.firstChild.append(
        element("h3", "Forensic Dossier"),
        element("p", `${rep.post_count || rep.posts?.length || 1} section(s) · ${rcpt.total || 0} receipt(s) · ${bundle.payload?.graph?.nodes?.length || 0} graph nodes`, "muted xs"),
      );
      const rActs = element("div", undefined, "head-actions");
      if (rep.social_posts?.length) {
        const togBtn = element("button", `280-Char Thread (${rep.social_posts.length})`, "btn ghost xs");
        togBtn.type = "button";
        togBtn.addEventListener("click", () => {
          viewMode = viewMode === "social" ? "full" : "social";
          togBtn.textContent = viewMode === "social" ? "View Full Dossier" : `280-Char Thread (${rep.social_posts.length})`;
          renderPosts();
        });
        rActs.append(togBtn);
      }
      if (rep.law_enforcement_brief) {
        const leBtn = element("button", "LE / Freeze Brief", "btn secondary xs");
        leBtn.type = "button";
        leBtn.addEventListener("click", () => {
          viewMode = viewMode === "le" ? "full" : "le";
          leBtn.textContent = viewMode === "le" ? "View Full Dossier" : "LE / Freeze Brief";
          renderPosts();
        });
        const copyLeBtn = element("button", "Copy LE Brief", "btn ghost xs");
        copyLeBtn.type = "button";
        copyLeBtn.addEventListener("click", () => window.Casebook?.copyText?.(rep.law_enforcement_brief, "Copied Law-Enforcement / Freeze Brief"));
        rActs.append(leBtn, copyLeBtn);
      }
      if (rep.markdown) {
        const mdBtn = element("button", "Copy Markdown", "btn secondary xs");
        mdBtn.type = "button";
        mdBtn.addEventListener("click", () => window.Casebook?.copyText?.(rep.markdown, "Copied Markdown dossier"));
        rActs.append(mdBtn);
      }
      repHead.append(rActs);

      const postList = element("div", undefined, "ledger-body");
      function renderPosts() {
        postList.replaceChildren();
        if (viewMode === "le" && rep.law_enforcement_brief) {
          postList.append(element("div", rep.law_enforcement_brief, "report-post"));
          return;
        }
        const list = (viewMode === "social" && rep.social_posts?.length)
          ? rep.social_posts
          : (rep.posts?.length ? rep.posts : [bundle.payload.answer]);
        for (const text of list) {
          postList.append(element("div", text, "report-post"));
        }
      }
      renderPosts();
      repPanel.append(repHead, postList);
      bodyEl.append(repPanel);
    }

    // Exchange Freeze & Subpoena Targets Table (when present)
    const freezeTargets = rep.cex_freeze_targets || [];
    if (freezeTargets.length) {
      const ftPanel = element("section", undefined, "panel");
      const ftHead = element("div", undefined, "panel-head");
      const ftTitle = element("div");
      ftTitle.append(
        element("h3", `Exchange Freeze & Subpoena Targets (${freezeTargets.length})`),
        element("p", "Direct exchange hot-wallet deposits, 1-hop deposit sweeps, and CEX-funded launch links.", "muted xs"),
      );
      ftHead.append(ftTitle);
      ftPanel.append(ftHead);
      const { container, body } = makeTable(["Exchange", "Pattern", "Subject / Deposit", "Hot Wallet", "Chain", "Amount", "Tx"]);
      for (const ft of freezeTargets) {
        const tr = element("tr");
        cell(tr, badge(ft.exchange || "Venue", ft.venue_kind === "mixer" ? "bad" : "warn"));
        cell(tr, ft.pattern || "—", "mono xs");
        cell(tr, short(ft.deposit_or_sender_address || "—"), "mono xs");
        cell(tr, short(ft.hot_wallet || "—"), "mono xs");
        cell(tr, String(ft.chain || "—").toUpperCase(), "mono xs");
        cell(tr, `${ft.amount || ""} ${ft.asset || ""}`.trim() || "—", "mono numeric");
        cell(tr, ft.tx_hash ? short(ft.tx_hash) : "—", "mono xs");
        body.append(tr);
      }
      ftPanel.append(container);
      bodyEl.append(ftPanel);
    }

    // Receipts & Lean 4 Proof Tables
    const receipts = bundle.payload?.receipts || [];
    const rcptPanel = element("section", undefined, "panel");
    const rcptHead = element("div", undefined, "panel-head");
    const rcptTitle = element("div");
    rcptTitle.append(element("h3", "SHA-256 Receipt Locker"), element("p", "Each raw tool input and RPC response is hashed canonically.", "muted xs"));
    rcptHead.append(rcptTitle);
    rcptPanel.append(rcptHead);
    if (receipts.length) {
      const { container, body } = makeTable(["Evidence", "Tool", "Target", "SHA-256 Digest"]);
      for (const r of receipts) {
        const tr = element("tr");
        cell(tr, badge(r.evidence || "E?", "info"));
        cell(tr, r.tool || "tool", "mono");
        cell(tr, short(String(r.request?.key || r.request?.address || r.request?.signature || "—")), "mono");
        cell(tr, r.sha256 || "—", "mono xs");
        body.append(tr);
      }
      rcptPanel.append(container);
    } else {
      rcptPanel.append(element("p", "No tool receipts recorded in this bundle.", "desk-note"));
    }
    bodyEl.append(rcptPanel);

    const proofs = bundle.payload?.proofs || [];
    const proofPanel = element("section", undefined, "panel");
    const proofHead = element("div", undefined, "panel-head");
    const proofTitle = element("div");
    proofTitle.append(element("h3", "Lean 4 Formal Proofs"), element("p", "Verified live against proofs/Casebook.lean.", "muted xs"));
    proofHead.append(proofTitle);
    proofPanel.append(proofHead);
    if (proofs.length) {
      const { container, body } = makeTable(["Claim", "Theorem", "Recorded Status", "Inputs"]);
      for (const p of proofs) {
        const tr = element("tr");
        cell(tr, p.kind || "proof", "mono");
        cell(tr, p.theorem || "Casebook.lean", "mono xs");
        cell(tr, badge(p.status || "unresolved", (p.status === "verified" || p.status === "reconciled") ? "ok" : p.status === "contradicted" ? "bad" : "warn"));
        const summary = p.terms ? `terms=${JSON.stringify(p.terms)} -> ${p.value}` : (p.signature ? short(p.signature) : "—");
        cell(tr, summary, "mono xs");
        body.append(tr);
      }
      proofPanel.append(container);
    } else {
      proofPanel.append(element("p", "No formal proof claims attached to this bundle.", "desk-note"));
    }
    bodyEl.append(proofPanel);
  }

  async function loadPublicDirectory() {
    const listEl = el("case-public-list");
    if (!listEl || !localServer) return;
    try {
      const data = await query("/api/bundles", { limit: 25 });
      const bundles = data.bundles || [];
      listEl.replaceChildren();
      if (!bundles.length) {
        listEl.append(element("p", "No proof bundles published yet. Generate a Forensic Dossier in Anadu and click Publish Proof Bundle.", "desk-note"));
        return;
      }
      for (const b of bundles) {
        const row = element("div", undefined, "case-list-row");
        const info = element("div");
        const top = element("div", undefined, "head-actions");
        top.append(
          element("strong", b.title, "small"),
          badge(b.signed ? "Ed25519 Signed" : "SHA-256 Verified", b.signed ? "ok" : "info"),
        );
        info.append(
          top,
          element("div", `${b.receipt_count} receipts · ${b.proof_count} Lean 4 · sha256:${(b.bundle_sha256 || "").slice(0, 12)}…`, "mono xs muted"),
        );
        const openBtn = element("button", "Verify & View →", "btn secondary xs");
        openBtn.type = "button";
        openBtn.addEventListener("click", () => window.Casebook?.openPublishedCase?.(b.bundle_id));
        row.append(info, openBtn);
        listEl.append(row);
      }
    } catch (err) {
      listEl.replaceChildren(element("p", err.message, "desk-note"));
    }
  }

  async function loadPublishedCase(bundleId) {
    const bannerEl = el("case-verify-banner");
    const checksEl = el("case-verify-checks");
    const bodyEl = el("case-bundle-body");
    if (!bannerEl || !checksEl || !bodyEl) return;

    if (!bundleId) {
      bannerEl.className = "panel bundle-verify-banner";
      bannerEl.replaceChildren();
      const head = element("div", undefined, "panel-head");
      const titleBox = element("div");
      titleBox.append(
        element("span", "VERIFIABLE CASE PORTAL", "overline"),
        element("h2", "Verify a Proof Bundle or Browse Published Cases"),
        element("p", "Upload any .casebook.json artifact to verify SHA-256 receipt digests, Ed25519 signatures, and Lean 4 proofs locally.", "muted small"),
      );
      head.append(titleBox);
      bannerEl.append(head);
      checksEl.replaceChildren();
      bodyEl.replaceChildren();
      await loadPublicDirectory();
      return;
    }

    showStatus("#case-view-status", `Verifying ${bundleId} (SHA-256 + Ed25519 + Lean 4)…`);
    try {
      const data = await query(`/api/bundles/${encodeURIComponent(bundleId)}`);
      showStatus("#case-view-status", "");
      renderVerificationState(data.bundle, data.verification, { fromFile: false });
      await loadPublicDirectory();
    } catch (err) {
      showStatus("#case-view-status", err.message);
      bannerEl.replaceChildren();
      checksEl.replaceChildren();
      bodyEl.replaceChildren();
    }
  }

  async function verifyUploadedFile(file) {
    if (!file) return;
    showStatus("#case-view-status", `Verifying ${file.name}…`);
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const resp = await fetch("/api/bundles/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ bundle: parsed }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Invalid proof bundle file.");
      showStatus("#case-view-status", "");
      renderVerificationState(data.bundle || parsed, data.verification, { fromFile: true });
      window.Casebook?.toast?.(`Verified ${file.name}: ${data.verification?.verdict}`);
    } catch (err) {
      showStatus("#case-view-status", err.message);
    }
  }

  async function refreshDashboardBundles() {
    const listEl = el("dash-published-bundles");
    if (!listEl || !localServer) return;
    try {
      const resp = await fetch("/api/bundles?mine=1&limit=12", { headers: authHeaders({ Accept: "application/json" }) });
      if (!resp.ok) return;
      const data = await resp.json();
      const bundles = data.bundles || [];
      listEl.replaceChildren();
      if (!bundles.length) {
        listEl.append(element("p", "No published proof bundles for this workspace yet.", "desk-note"));
        return;
      }
      for (const b of bundles) {
        const row = element("div", undefined, "case-list-row");
        const info = element("div");
        const top = element("div", undefined, "head-actions");
        top.append(
          element("strong", b.title || b.bundle_id, "small"),
          badge(b.signed ? "Ed25519 Signed" : "SHA-256 Verified", b.signed ? "ok" : "info"),
        );
        info.append(
          top,
          element("div", `${b.receipt_count} receipts · ${b.proof_count} Lean 4 · ${(b.bundle_sha256 || "").slice(0, 12)}…`, "mono xs muted"),
        );
        const acts = element("div", undefined, "head-actions");
        const openBtn = element("button", "Open ↗", "btn secondary xs");
        openBtn.type = "button";
        openBtn.addEventListener("click", () => window.Casebook?.openPublishedCase?.(b.bundle_id));
        const copyBtn = element("button", "Copy Link", "btn ghost xs");
        copyBtn.type = "button";
        copyBtn.addEventListener("click", () => window.Casebook?.copyText?.(shareUrlFor(b.bundle_id), "Copied share link"));
        const delBtn = element("button", "Delete", "btn ghost xs");
        delBtn.type = "button";
        delBtn.addEventListener("click", async () => {
          try {
            const dResp = await fetch(`/api/bundles/${encodeURIComponent(b.bundle_id)}`, {
              method: "DELETE",
              headers: authHeaders({ Accept: "application/json" }),
            });
            if (!dResp.ok) throw new Error("Delete failed.");
            window.Casebook?.toast?.("Deleted published bundle");
            refreshDashboardBundles();
          } catch (err) {
            window.Casebook?.toast?.(err.message);
          }
        });
        acts.append(openBtn, copyBtn, delBtn);
        row.append(info, acts);
        listEl.append(row);
      }
    } catch {}
  }

  document.addEventListener("DOMContentLoaded", () => {
    const fileInput = el("case-file-input");
    fileInput?.addEventListener("change", () => {
      if (fileInput.files?.[0]) verifyUploadedFile(fileInput.files[0]);
      fileInput.value = "";
    });
  });

  window.addEventListener("casebook:auth", refreshDashboardBundles);

  window.Casebook?.onRoute?.(route => {
    if (route.view === "case") {
      loadPublishedCase(route.params.get("id") || "");
    } else if (route.view === "ops") {
      refreshDashboardBundles();
    }
  });

  window.CasebookBundles = {
    publishFromReport,
    exportFromReport,
    downloadBundleJson,
    loadPublishedCase,
    verifyUploadedFile,
    refreshDashboardBundles,
    shareUrlFor,
  };
})();
