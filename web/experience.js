"use strict";

/* ==========================================================================
   Casebook Interactive Experience Layer
   1. Procedural 60fps Halftone Dot-Matrix Hero Canvas (Globe · Flow Mesh · Wave)
   2. Hero Auto-Typing Search & Clickable Live Quick-Start Investigations
   3. Live Onchain Resolution Pipeline Loop
   4. 4-Tab Interactive Product Preview Stage
   5. 8-Card Bespoke Visual Artwork Tool Carousel
   6. Proof & Benchmark Tab Switcher
   7. Global ⌘K / / Spotlight Command Palette
   8. First-Visit 4-Step Interactive User Onboarding Tour
   ========================================================================== */

(() => {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = sel => document.querySelector(sel);
  const el = id => document.getElementById(id);

  /* ------------------------------------------------------------------------
     1. PROCEDURAL 60FPS HALFTONE DOT-MATRIX HERO CANVAS
     Renders a crisp, calm, high-contrast dot-matrix globe + orbital arcs +
     subtle network pulse behind the centered hero. Auto-pauses off-home.
     ------------------------------------------------------------------------ */
  function initHeroCanvas() {
    const canvas = el("hero-halftone-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    let width = 0, height = 0, dpr = 1;
    let rafId = null;
    let visible = true;

    // Precompute fibonacci sphere points once for 60fps zero-alloc rendering
    const GLOBE_N = 920;
    const pts = [];
    const golden = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < GLOBE_N; i++) {
      const y = 1 - (i / (GLOBE_N - 1)) * 2;
      const r = Math.sqrt(Math.max(0, 1 - y * y));
      const theta = golden * i;
      pts.push({ x: Math.cos(theta) * r, y, z: Math.sin(theta) * r, phase: (i * 0.37) % (Math.PI * 2) });
    }

    // Cross-chain relay arcs (pairs of indices on the globe)
    const arcs = [
      [110, 420], [180, 610], [260, 740], [340, 150], [520, 820], [640, 290],
    ];

    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || 760;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function drawFrame(ts) {
      const t = (ts || 0) * 0.00028;
      ctx.clearRect(0, 0, width, height);

      const lightMode = document.documentElement.dataset.theme === "light";
      const baseRGB = lightMode ? "15, 23, 42" : "226, 232, 240";
      const accentRGB = lightMode ? "37, 99, 235" : "122, 167, 255";

      // Subtle architectural halftone backdrop grid
      const step = 18;
      const cols = Math.ceil(width / step);
      const rows = Math.ceil(height / step);
      const cx = width * 0.5;
      const cy = height * 0.43;
      const radius = Math.min(width, height) * 0.36;

      // Ambient sweeping scan band across dot grid
      const sweepY = ((t * 140) % (height + 240)) - 120;
      ctx.fillStyle = `rgba(${baseRGB}, 0.055)`;
      for (let r = 0; r < rows; r++) {
        const py = r * step;
        const bandBoost = Math.max(0, 1 - Math.abs(py - sweepY) / 140) * 0.09;
        for (let c = 0; c < cols; c++) {
          const px = c * step;
          const dx = px - cx, dy = py - cy;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist > radius * 1.95) continue;
          const fade = Math.max(0, 1 - dist / (radius * 1.95));
          const alpha = (0.045 + bandBoost) * fade;
          if (alpha < 0.012) continue;
          ctx.fillStyle = `rgba(${baseRGB}, ${alpha.toFixed(3)})`;
          ctx.fillRect(px, py, 1.5, 1.5);
        }
      }

      // Rotating 3D Halftone Dotted Globe
      const rotY = t * 1.15;
      const rotX = 0.24;
      const cosY = Math.cos(rotY), sinY = Math.sin(rotY);
      const cosX = Math.cos(rotX), sinX = Math.sin(rotX);

      const projected = new Array(GLOBE_N);
      for (let i = 0; i < GLOBE_N; i++) {
        const p = pts[i];
        const x1 = p.x * cosY - p.z * sinY;
        const z1 = p.x * sinY + p.z * cosY;
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = p.y * sinX + z1 * cosX;
        const sx = cx + x1 * radius;
        const sy = cy + y2 * radius;
        projected[i] = { sx, sy, z: z2 };

        if (z2 < -0.25) continue;
        const depth = (z2 + 0.25) / 1.25;
        // Subtle continent-like clustering modulation via smooth harmonic noise
        const cluster = 0.55 + 0.45 * Math.sin(p.x * 4.2 + p.y * 3.1) * Math.cos(p.z * 3.8);
        const dotR = (0.8 + depth * 2.15) * (0.65 + cluster * 0.55);
        const pulse = Math.sin(t * 9 + p.phase) > 0.94;
        const alpha = Math.min(0.68, depth * depth * (0.34 + cluster * 0.34));

        ctx.beginPath();
        ctx.arc(sx, sy, pulse ? dotR * 1.45 : dotR, 0, Math.PI * 2);
        ctx.fillStyle = pulse
          ? `rgba(${accentRGB}, ${Math.min(0.92, alpha + 0.32).toFixed(3)})`
          : `rgba(${baseRGB}, ${alpha.toFixed(3)})`;
        ctx.fill();
      }

      // Animated cross-chain signal arcs across front hemisphere
      ctx.lineWidth = 1.1;
      for (let k = 0; k < arcs.length; k++) {
        const a = projected[arcs[k][0]];
        const b = projected[arcs[k][1]];
        if (!a || !b || a.z < 0 || b.z < 0) continue;
        const mx = (a.sx + b.sx) * 0.5;
        const my = (a.sy + b.sy) * 0.5 - 38;
        const arcAlpha = Math.min(a.z, b.z) * 0.36;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.quadraticCurveTo(mx, my, b.sx, b.sy);
        ctx.strokeStyle = `rgba(${accentRGB}, ${arcAlpha.toFixed(3)})`;
        ctx.stroke();

        // Moving packet dot along Bezier curve
        const u = (t * 2.2 + k * 0.27) % 1;
        const inv = 1 - u;
        const px = inv * inv * a.sx + 2 * inv * u * mx + u * u * b.sx;
        const py = inv * inv * a.sy + 2 * inv * u * my + u * u * b.sy;
        ctx.beginPath();
        ctx.arc(px, py, 2.2, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${accentRGB}, ${(arcAlpha * 2.4).toFixed(3)})`;
        ctx.fill();
      }
    }

    function loop(ts) {
      if (!visible || document.body.dataset.activeView !== "home") {
        rafId = null;
        return;
      }
      drawFrame(ts);
      rafId = requestAnimationFrame(loop);
    }

    function start() {
      resize();
      if (reducedMotion) { drawFrame(1200); return; }
      if (!rafId && visible && document.body.dataset.activeView === "home") {
        rafId = requestAnimationFrame(loop);
      }
    }

    window.addEventListener("resize", () => { resize(); if (reducedMotion) drawFrame(1200); }, { passive: true });
    window.addEventListener("casebook:theme", () => { if (document.body.dataset.activeView === "home") drawFrame(performance.now()); });
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(entries => {
        visible = Boolean(entries[0]?.isIntersecting);
        if (visible) start();
      }, { threshold: 0.05 }).observe(canvas);
    }
    window.Casebook?.onRoute?.(route => { if (route.view === "home") start(); });
    start();
  }

  /* ------------------------------------------------------------------------
     2. HERO AUTO-TYPING PLACEHOLDER + CLICKABLE QUICK-START INVESTIGATIONS
     ------------------------------------------------------------------------ */
  function initHeroSearch() {
    const input = el("hero-search-input");
    if (input && !reducedMotion) {
      const samples = [
        "vitalik.eth",
        "0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0",
        "3vbBHRPS4mib1Y7DWCV5Y1mDxzSe47Vr7Cqu3snhU7Gc",
        "Trace a Solana drain across Mayan & Ethereum…",
        "ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU27kbKzGgfNihLgek1qSU68ws3o4VYsngpGFw4HNGqfbKaoVv",
      ];
      let si = 0, ci = 0, deleting = false, paused = false;
      input.addEventListener("focus", () => { paused = true; input.placeholder = "Paste any Solana/EVM address, tx hash, .sol, .eth, or ask Anadu…"; });
      input.addEventListener("blur", () => { if (!input.value) paused = false; });

      function tick() {
        if (!paused && document.body.dataset.activeView === "home" && !input.value) {
          const target = samples[si];
          if (!deleting) {
            ci++;
            input.placeholder = target.slice(0, ci);
            if (ci >= target.length) { deleting = true; setTimeout(tick, 1800); return; }
            setTimeout(tick, 46); return;
          } else {
            ci--;
            input.placeholder = target.slice(0, ci);
            if (ci <= 0) { deleting = false; si = (si + 1) % samples.length; setTimeout(tick, 320); return; }
            setTimeout(tick, 22); return;
          }
        }
        setTimeout(tick, 600);
      }
      setTimeout(tick, 700);
    }

    // Wire quick-start rows inside the floating Hero Command Card
    document.querySelectorAll("[data-hero-action]").forEach(btn => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.heroAction;
        const val = btn.dataset.heroValue || "";
        if (mode === "anadu") window.Casebook?.askAnadu?.(val, true);
        else if (mode === "inspect") window.Casebook?.smartInspect?.(val);
        else if (mode === "trace") window.Casebook?.openTrace?.(val);
        else if (mode === "program") window.Casebook?.openProgram?.(val);
        else if (mode === "explorer") window.Casebook?.selectView?.("explorer");
      });
    });
  }

  /* ------------------------------------------------------------------------
     3. INTERACTIVE SYSTEM ARCHITECTURE FLOW (Case switcher + module highlight)
     ------------------------------------------------------------------------ */
  function initPipelineLoop() {
    const rawEl = el("pipeline-raw-input");
    const kindEl = el("pipeline-input-kind");
    const titleEl = el("pipeline-res-title");
    const metaEl = el("pipeline-res-meta");
    const chipsEl = el("pipeline-res-chips");
    const runBtn = el("pipeline-try-btn");
    const tabs = [...document.querySelectorAll("[data-arch-case]")];
    const mods = [...document.querySelectorAll("[data-arch-mod]")];
    if (!rawEl || !titleEl || !metaEl || !chipsEl) return;

    const cases = [
      {
        kind: "Ethereum tx",
        raw: "0xbf01878d90c2d483f6bf948b4518267f59421c9f…f3b478e0",
        title: "Zero-ETH WBTC drain decoded",
        meta: "12.7019 WBTC ($609,000) · Split 6.3 + 6.4017 WBTC · 3 spoof tokens isolated",
        chips: ["Ethereum block #26,617,463", "2 onward hops mapped", "Spoof guard active"],
        activeMods: ["rpc", "agent"],
        run: () => window.Casebook?.smartInspect?.("0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0"),
      },
      {
        kind: "Solana bridge tx",
        raw: "4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCyt…BcsWw",
        title: "Solana to Ethereum cross-chain exit paired",
        meta: "Mayan Swift V2 · 1,109.889 SOL to 43.8884 ETH · 7/7 Lean 4 proofs pass",
        chips: ["Mayan Swift V2", "Lean 4 verified", "SHA-256 locker"],
        activeMods: ["rpc", "bridges", "agent", "lean"],
        run: () => window.Casebook?.askAnadu?.("Trace this cross-chain bridge transaction and check its destination chain leg: 4Q8YuFG241guzDtcq96V61Z959guNa68e2MKPCytjeRPQ6sC8Q9D2S7Y63ywKBbaJvEJeqBtZx6oJfzcnnxBcsWw", true),
      },
      {
        kind: "Solana CPI tx",
        raw: "ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU2…KaoVv",
        title: "Solana CPI tree and lamport conservation checked",
        meta: "PumpSwap nested CPI decoded · Casebook.nativeBalancesReconcileIff passes",
        chips: ["Anchor IDL bound", "Lean 4.36.0 verified", "0 lamport drift"],
        activeMods: ["rpc", "lean"],
        run: () => window.Casebook?.openTrace?.("ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU27kbKzGgfNihLgek1qSU68ws3o4VYsngpGFw4HNGqfbKaoVv"),
      },
    ];

    const wires = [...document.querySelectorAll("[data-wire-mod]")];
    let idx = 0;
    let userPicked = false;
    function renderCase(i) {
      const c = cases[i] || cases[0];
      rawEl.textContent = c.raw;
      if (kindEl) kindEl.textContent = c.kind;
      titleEl.textContent = c.title;
      metaEl.textContent = c.meta;
      chipsEl.replaceChildren();
      for (const label of c.chips) {
        const sp = document.createElement("span");
        sp.className = label.includes("Lean 4") ? "badge ok" : "badge info";
        sp.textContent = label;
        chipsEl.append(sp);
      }
      tabs.forEach((t, ti) => t.setAttribute("aria-selected", String(ti === i)));
      mods.forEach(m => m.classList.toggle("is-active", c.activeMods.includes(m.dataset.archMod)));
      wires.forEach(w => w.classList.toggle("is-active", c.activeMods.includes(w.dataset.wireMod)));
      if (runBtn) runBtn.onclick = c.run;
    }

    tabs.forEach(t => {
      t.addEventListener("click", () => {
        userPicked = true;
        idx = Number(t.dataset.archCase) || 0;
        renderCase(idx);
      });
    });

    renderCase(0);
    if (!reducedMotion) {
      setInterval(() => {
        if (userPicked || document.body.dataset.activeView !== "home") return;
        idx = (idx + 1) % cases.length;
        renderCase(idx);
      }, 5400);
    }
  }

  /* ------------------------------------------------------------------------
     4. 4-TAB INTERACTIVE MOTION GRAPHICS STAGE
     Drives choreographed looping demos for Anadu, Flow Canvas, Lean 4, and
     Forensic Report, plus auto-advancing tab rotation (pauses on hover/pick).
     ------------------------------------------------------------------------ */
  function initShowcaseStage() {
    const tabs = [...document.querySelectorAll("[data-showcase-tab]")];
    const panels = [...document.querySelectorAll("[data-showcase-panel]")];
    const frame = el("showcase-frame");
    const urlLabel = el("showcase-chrome-url");
    if (!tabs.length) return;

    const urls = {
      anadu: "casebook.app / anadu · streaming live tools",
      canvas: "casebook.app / canvas · chronological multi-hop graph",
      lean: "casebook.app / proofs/Casebook.lean · Lean 4.36.0",
      report: "casebook.app / report · sha256 evidence locker",
    };

    const keys = tabs.map(t => t.dataset.showcaseTab);
    let activeKey = keys[0];
    let paused = false;
    let userLocked = false;

    function activateTab(key) {
      activeKey = key;
      tabs.forEach(t => {
        const on = t.dataset.showcaseTab === key;
        t.setAttribute("aria-selected", String(on));
        t.classList.remove("is-running");
        if (on && !reducedMotion && !userLocked) {
          void t.offsetWidth;
          t.classList.add("is-running");
        }
      });
      panels.forEach(p => { p.hidden = p.dataset.showcasePanel !== key; });
      if (urlLabel && urls[key]) urlLabel.textContent = urls[key];
      if (key === "anadu") runAnaduStep(0);
      if (key === "lean") runLeanStep(0);
      if (key === "report") runReportStep(0);
    }

    tabs.forEach(tab => {
      tab.addEventListener("click", () => {
        userLocked = true;
        activateTab(tab.dataset.showcaseTab);
      });
    });

    if (frame) {
      frame.addEventListener("mouseenter", () => { paused = true; });
      frame.addEventListener("mouseleave", () => { paused = false; });
    }

    // --- Tab 1: Anadu choreographed streaming loop ---
    const anaduBox = el("mg-anadu");
    const anaduPill = el("mg-anadu-pill");
    const anaduTimer = el("mg-anadu-timer");
    const anaduStatus = el("mg-anadu-status");
    const anaduSteps = [...document.querySelectorAll("#mg-anadu-steps [data-mg-step]")];
    const ANADU_SEQ = [
      { phase: "thinking", pill: "THINKING", timer: "0.4s", status: "Parsing 0xbf01…78e0 receipt logs", done: 0 },
      { phase: "tracking", pill: "TRACKING", timer: "1.1s", status: "Following 12.7019 WBTC onward splits", done: 1 },
      { phase: "unbundling", pill: "UNBUNDLING", timer: "1.7s", status: "Filtering Unicode WBTC poisoning dust", done: 2 },
      { phase: "verifying", pill: "CHECKING LEAN 4", timer: "2.1s", status: "Reconciling split totals in Casebook.lean", done: 3 },
      { phase: "writing", pill: "READY", timer: "2.4s", status: "4 reads verified · Graph & brief ready", done: 4 },
    ];
    let anaduIdx = 0;
    function runAnaduStep(i) {
      anaduIdx = i % ANADU_SEQ.length;
      const s = ANADU_SEQ[anaduIdx];
      if (anaduBox) anaduBox.dataset.phase = s.phase;
      if (anaduPill) anaduPill.textContent = s.pill;
      if (anaduTimer) anaduTimer.textContent = s.timer;
      if (anaduStatus) anaduStatus.textContent = s.status;
      anaduSteps.forEach((row, idx) => {
        const ico = row.querySelector(".mg-step-ico");
        const completed = idx < s.done;
        const active = idx === s.done;
        row.classList.toggle("done", completed && idx < 2);
        row.classList.toggle("proof", completed && idx >= 2);
        row.classList.toggle("is-active", active);
        row.classList.toggle("is-visible", idx <= s.done);
        if (ico) ico.textContent = completed ? "✓" : active ? "◌" : "○";
      });
    }

    // --- Tab 3: Lean 4 theorem verification scanner loop ---
    const leanCode = el("mg-lean-code");
    const leanBadge = el("mg-lean-badge");
    const leanVerdict = el("mg-lean-verdict");
    const leanMs = el("mg-lean-ms");
    const LEAN_SEQ = [
      {
        code: `theorem nativeBalancesReconcileIff\n  (opening closing : List Nat) (fee : Nat) :\n  closing.sum + fee = opening.sum ↔\n  reconciled opening closing fee = true`,
        verdict: "✓ VERIFIED · Slot 481,103,423 · 0 lamport drift",
        ms: "14 ms",
      },
      {
        code: `theorem signedSumVerifiedIff\n  (deltas : List Int) (total : Int) :\n  deltas.foldl (· + ·) 0 = total ↔\n  sumMatches deltas total = true`,
        verdict: "✓ VERIFIED · 7/7 exploit mints reconciled",
        ms: "11 ms",
      },
      {
        code: `theorem fundingChronology\n  (fundSlot targetSlot : Nat) :\n  fundSlot ≤ targetSlot ↔\n  chronologyValid fundSlot targetSlot = true`,
        verdict: "✓ VERIFIED · Funding slot precedes target slot",
        ms: "9 ms",
      },
    ];
    let leanIdx = 0;
    function runLeanStep(i) {
      leanIdx = i % LEAN_SEQ.length;
      const item = LEAN_SEQ[leanIdx];
      if (leanCode) leanCode.textContent = item.code;
      if (leanVerdict) leanVerdict.textContent = item.verdict;
      if (leanMs) leanMs.textContent = item.ms;
      if (leanBadge) {
        leanBadge.textContent = "VERIFIED";
        leanBadge.className = "badge ok";
      }
    }

    // --- Tab 4: Report locker sequential reveal loop ---
    const reportPosts = [...document.querySelectorAll("#mg-report [data-mg-post]")];
    const reportSha = el("mg-report-sha");
    const reportPill = el("mg-report-pill");
    const SHAS = ["4e0fe3d0…f3aa555f9", "7b92c41a…91e04b2d", "c318a6f0…28d774ea"];
    let reportIdx = 0;
    function runReportStep(i) {
      reportIdx = i % 4;
      if (reportSha) reportSha.textContent = SHAS[reportIdx % SHAS.length];
      if (reportPill) reportPill.textContent = reportIdx === 3 ? "READY .MD" : "HASHING";
      reportPosts.forEach((post, idx) => {
        post.classList.toggle("is-visible", reducedMotion ? true : idx <= reportIdx);
      });
    }

    activateTab(keys[0]);
    if (reducedMotion) {
      runAnaduStep(4);
      runLeanStep(0);
      runReportStep(3);
      return;
    }

    // Drive individual stage loops every 1.45s while visible on #home
    setInterval(() => {
      if (document.body.dataset.activeView !== "home") return;
      if (activeKey === "anadu") runAnaduStep(anaduIdx + 1);
      else if (activeKey === "report") runReportStep(reportIdx + 1);
    }, 1450);

    setInterval(() => {
      if (document.body.dataset.activeView !== "home") return;
      if (activeKey === "lean") runLeanStep(leanIdx + 1);
    }, 3400);

    // Auto-advance tabs every 7.5s until the user clicks a tab or hovers the stage
    setInterval(() => {
      if (paused || userLocked || document.body.dataset.activeView !== "home") return;
      const next = keys[(keys.indexOf(activeKey) + 1) % keys.length];
      activateTab(next);
    }, 7500);
  }

  /* ------------------------------------------------------------------------
     5. 8-CARD BESPOKE VISUAL ARTWORK TOOL CAROUSEL ("Tools for Every Question")
     ------------------------------------------------------------------------ */
  function initVisualCarousel() {
    const track = el("visual-tools-carousel");
    if (!track) return;

    const CARDS = [
      {
        title: "Anadu Agent",
        badge: "AI · LIVE TOOLS",
        desc: "Ask in plain English or crypto slang. Streams reasoning, calls 20 live tools, and pauses anytime with Stop & Steer.",
        run: () => window.Casebook?.selectView?.("investigate"),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="18" y="18" width="284" height="174" rx="10" fill="#0c0d17" stroke="rgba(148,163,184,0.22)"/>
          <rect x="34" y="34" width="128" height="24" rx="6" fill="#1a1e33" stroke="rgba(148,163,184,0.2)"/>
          <text x="44" y="50" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="10">trace 0xbf01…78e0</text>
          <rect x="34" y="70" width="252" height="62" rx="8" fill="#111322" stroke="rgba(79,134,247,0.45)"/>
          <circle cx="52" cy="94" r="9" fill="#4f86f7" fill-opacity="0.22" stroke="#7aa7ff"/>
          <text x="68" y="92" fill="#f8fafc" font-family="Inter,sans-serif" font-size="11" font-weight="500">Unbundling ERC-20 Drain</text>
          <text x="68" y="109" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="8.6">12.70 WBTC → 2 splits · 3 spoofs dropped</text>
          <rect x="34" y="144" width="76" height="22" rx="5" fill="rgba(79,134,247,0.16)" stroke="rgba(79,134,247,0.4)"/>
          <text x="44" y="158" fill="#7aa7ff" font-family="IBM Plex Mono,monospace" font-size="9">multichain</text>
          <rect x="118" y="144" width="74" height="22" rx="5" fill="rgba(56,189,248,0.14)" stroke="rgba(56,189,248,0.35)"/>
          <text x="126" y="158" fill="#38bdf8" font-family="IBM Plex Mono,monospace" font-size="9">auto_trace</text>
          <rect x="200" y="144" width="84" height="22" rx="5" fill="rgba(34,197,94,0.14)" stroke="rgba(34,197,94,0.4)"/>
          <text x="209" y="158" fill="#4ade80" font-family="IBM Plex Mono,monospace" font-size="9">Lean 4 ✓</text>
        </svg>`,
      },
      {
        title: "Live Flow Canvas",
        badge: "MULTI-HOP",
        desc: "Chronological 1 to 3 hop graph across Solana and EVM with drag layout, double-click expand, and PNG or SVG export.",
        run: () => window.Casebook?.selectView?.("investigate"),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <path d="M84 105 C136 105, 146 44, 214 44" stroke="rgba(148,163,184,0.4)" stroke-width="1.6"/>
          <path d="M84 105 L214 105" stroke="#7aa7ff" stroke-width="2"/>
          <path d="M84 105 C136 105, 146 166, 214 166" stroke="#f59e0b" stroke-width="1.8" stroke-dasharray="4 3"/>
          <text x="148" y="40" text-anchor="middle" fill="#94a3b8" font-family="IBM Plex Mono,monospace" font-size="8.8">6.30 WBTC</text>
          <text x="148" y="97" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8.8">6.40 WBTC</text>
          <text x="144" y="181" text-anchor="middle" fill="#fbbf24" font-family="IBM Plex Mono,monospace" font-size="8.8">Mayan Bridge</text>
          <circle cx="60" cy="105" r="24" fill="#141625" stroke="#f43f5e" stroke-width="2"/>
          <text x="60" y="108" text-anchor="middle" fill="#f8fafc" font-family="IBM Plex Mono,monospace" font-size="8.8">Drainer</text>
          <circle cx="238" cy="44" r="23" fill="#141625" stroke="#4f86f7" stroke-width="1.6"/>
          <text x="238" y="47" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8.2">0x8a…f1</text>
          <circle cx="238" cy="105" r="23" fill="#141625" stroke="#4f86f7" stroke-width="1.6"/>
          <text x="238" y="108" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8.2">0x3c…9b</text>
          <circle cx="238" cy="166" r="23" fill="#141625" stroke="#22c55e" stroke-width="1.6"/>
          <text x="238" y="169" text-anchor="middle" fill="#4ade80" font-family="IBM Plex Mono,monospace" font-size="8">ETH Exit</text>
        </svg>`,
      },
      {
        title: "Entity Clustering",
        badge: "ATTRIBUTION",
        desc: "Cluster Solana wallets and deployed programs by upgrade authority, shared SOL funder, and fee payer.",
        run: () => window.Casebook?.selectView?.("explorer", new URLSearchParams({ section: "bridges" })),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <g stroke="rgba(79,134,247,0.36)" stroke-width="1.4">
            <line x1="160" y1="105" x2="72" y2="54"/><line x1="160" y1="105" x2="250" y2="52"/>
            <line x1="160" y1="105" x2="62" y2="148"/><line x1="160" y1="105" x2="256" y2="152"/>
            <line x1="160" y1="105" x2="160" y2="34"/><line x1="160" y1="105" x2="160" y2="178"/>
          </g>
          <circle cx="160" cy="105" r="24" fill="#1a1d30" stroke="#7aa7ff" stroke-width="2"/>
          <text x="160" y="108" text-anchor="middle" fill="#f8fafc" font-family="IBM Plex Mono,monospace" font-size="9">Funder</text>
          <circle cx="72" cy="54" r="14" fill="#141625" stroke="#22c55e"/><circle cx="250" cy="52" r="14" fill="#141625" stroke="#f43f5e"/>
          <circle cx="62" cy="148" r="14" fill="#141625" stroke="#38bdf8"/><circle cx="256" cy="152" r="14" fill="#141625" stroke="#a78bfa"/>
          <circle cx="160" cy="34" r="13" fill="#141625" stroke="#94a3b8"/><circle cx="160" cy="178" r="13" fill="#141625" stroke="#f59e0b"/>
          <text x="72" y="57" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8">W1</text>
          <text x="250" y="55" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8">W2</text>
          <text x="62" y="151" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8">P1</text>
          <text x="256" y="155" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="8">W3</text>
          <text x="160" y="37" text-anchor="middle" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="7.8">W4</text>
          <text x="160" y="181" text-anchor="middle" fill="#fbbf24" font-family="IBM Plex Mono,monospace" font-size="7.8">P2</text>
        </svg>`,
      },
      {
        title: "Spoof & Delegate Guard",
        badge: "SECURITY",
        desc: "Isolate lookalike address-poisoning dust, fake ERC-20 contracts, active SPL delegates, and close authorities.",
        run: () => window.Casebook?.selectView?.("explorer"),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="26" y="24" width="268" height="162" rx="12" fill="#0d0e19" stroke="rgba(148,163,184,0.2)"/>
          <text x="44" y="52" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="10">SPOOF &amp; POISONING SCREEN</text>
          <text x="44" y="106" fill="#f8fafc" font-family="Inter,sans-serif" font-size="38" font-weight="200">94</text>
          <text x="92" y="106" fill="#646e84" font-family="IBM Plex Mono,monospace" font-size="14">/100</text>
          <rect x="150" y="84" width="122" height="24" rx="5" fill="rgba(244,63,94,0.16)" stroke="rgba(244,63,94,0.45)"/>
          <text x="163" y="100" fill="#fb7185" font-family="IBM Plex Mono,monospace" font-size="10">SPOOF FILTERED</text>
          <rect x="44" y="130" width="232" height="36" rx="7" fill="#141625" stroke="rgba(148,163,184,0.15)"/>
          <text x="56" y="145" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="9.5">Canonical WBTC: 0x2260…c599 ✓</text>
          <text x="56" y="159" fill="#fb7185" font-family="IBM Plex Mono,monospace" font-size="9">Dropped fake unicode “WΒTC” dust</text>
        </svg>`,
      },
      {
        title: "CPI Tracer & Lean 4",
        badge: "FORMAL PROOF",
        desc: "Unpack nested Solana CPI trees, lookup tables, Anchor IDLs, and verify lamport conservation in Lean 4.",
        run: () => window.Casebook?.selectView?.("explorer", new URLSearchParams({ section: "traces" })),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="24" y="24" width="272" height="32" rx="7" fill="#141625" stroke="rgba(148,163,184,0.2)"/>
          <text x="36" y="44" fill="#f8fafc" font-family="IBM Plex Mono,monospace" font-size="10">#1  Jupiter · route_v6</text>
          <rect x="46" y="66" width="250" height="30" rx="7" fill="#141625" stroke="rgba(79,134,247,0.4)"/>
          <text x="58" y="85" fill="#7aa7ff" font-family="IBM Plex Mono,monospace" font-size="10">#1.1  PumpSwap · swap</text>
          <rect x="68" y="106" width="228" height="30" rx="7" fill="#141625" stroke="rgba(56,189,248,0.35)"/>
          <text x="80" y="125" fill="#38bdf8" font-family="IBM Plex Mono,monospace" font-size="10">#1.2  Token-2022 · transferChecked</text>
          <rect x="24" y="150" width="272" height="34" rx="7" fill="rgba(34,197,94,0.12)" stroke="rgba(34,197,94,0.4)"/>
          <text x="38" y="171" fill="#4ade80" font-family="IBM Plex Mono,monospace" font-size="10">Lean 4 · nativeBalancesReconcileIff ✓</text>
        </svg>`,
      },
      {
        title: "Cross-Chain Bridges",
        badge: "5 PROTOCOLS",
        desc: "Pair Solana exits to destination EVM fills across Circle CCTP V2, Relay, Mayan/Wormhole, deBridge, and Socket.",
        run: () => window.Casebook?.selectView?.("explorer", new URLSearchParams({ section: "bridges" })),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="24" y="72" width="84" height="64" rx="10" fill="#141625" stroke="rgba(148,163,184,0.28)"/>
          <text x="66" y="100" text-anchor="middle" fill="#f8fafc" font-family="Inter,sans-serif" font-size="12" font-weight="500">Solana</text>
          <text x="66" y="118" text-anchor="middle" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="9.5">1,109.9 SOL</text>
          <rect x="212" y="72" width="84" height="64" rx="10" fill="#141625" stroke="#4f86f7"/>
          <text x="254" y="100" text-anchor="middle" fill="#f8fafc" font-family="Inter,sans-serif" font-size="12" font-weight="500">Ethereum</text>
          <text x="254" y="118" text-anchor="middle" fill="#7aa7ff" font-family="IBM Plex Mono,monospace" font-size="9.5">43.888 ETH</text>
          <path d="M108 92 Q160 40 212 92" stroke="#7aa7ff" stroke-width="1.8"/>
          <path d="M108 116 Q160 166 212 116" stroke="#22c55e" stroke-width="1.5" stroke-dasharray="4 3"/>
          <rect x="122" y="92" width="76" height="24" rx="6" fill="#1a1d30" stroke="rgba(148,163,184,0.3)"/>
          <text x="160" y="108" text-anchor="middle" fill="#f8fafc" font-family="IBM Plex Mono,monospace" font-size="9.5">Mayan V2</text>
        </svg>`,
      },
      {
        title: "SQL Analytics Studio",
        badge: "LOCAL SQLITE",
        desc: "Query indexed wallet transfers, counterparties, program snapshots, and saved cases with instant CSV export.",
        run: () => window.Casebook?.selectView?.("ops", new URLSearchParams({ section: "sql" })),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="20" y="22" width="280" height="72" rx="9" fill="#0a0b13" stroke="rgba(148,163,184,0.22)"/>
          <text x="34" y="45" fill="#7aa7ff" font-family="IBM Plex Mono,monospace" font-size="10">SELECT counterparty, COUNT(*)</text>
          <text x="34" y="63" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="10">FROM wallet_transfers</text>
          <text x="34" y="81" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="10">GROUP BY 1 ORDER BY 2 DESC;</text>
          <rect x="20" y="106" width="280" height="82" rx="9" fill="#141625" stroke="rgba(148,163,184,0.18)"/>
          <text x="34" y="128" fill="#646e84" font-family="IBM Plex Mono,monospace" font-size="9">COUNTERPARTY</text>
          <text x="284" y="128" text-anchor="end" fill="#646e84" font-family="IBM Plex Mono,monospace" font-size="9">HOPS</text>
          <line x1="20" y1="136" x2="300" y2="136" stroke="rgba(148,163,184,0.12)"/>
          <text x="34" y="156" fill="#f8fafc" font-family="IBM Plex Mono,monospace" font-size="10">MayanSwift…Kgny</text>
          <text x="284" y="156" text-anchor="end" fill="#7aa7ff" font-family="IBM Plex Mono,monospace" font-size="10">14</text>
          <text x="34" y="176" fill="#cbd5e1" font-family="IBM Plex Mono,monospace" font-size="10">RelayDepo…JSrN2</text>
          <text x="284" y="176" text-anchor="end" fill="#94a3b8" font-family="IBM Plex Mono,monospace" font-size="10">9</text>
        </svg>`,
      },
      {
        title: "Real-Time Alerts & Monitors",
        badge: "DAEMON",
        desc: "Watch Solana and EVM wallets or upgradeable programs continuously for threshold breakouts and authority changes.",
        run: () => window.Casebook?.selectView?.("ops", new URLSearchParams({ section: "monitors" })),
        svg: `<svg viewBox="0 0 320 210" fill="none">
          <rect x="22" y="28" width="276" height="46" rx="9" fill="#141625" stroke="rgba(34,197,94,0.4)"/>
          <circle cx="42" cy="51" r="5" fill="#22c55e"/>
          <text x="58" y="48" fill="#f8fafc" font-family="Inter,sans-serif" font-size="11.5" font-weight="500">Outflow Threshold Hit</text>
          <text x="58" y="63" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="9.5">+450 SOL moved · Solana Slot 481,103,423</text>
          <rect x="22" y="84" width="276" height="46" rx="9" fill="#141625" stroke="rgba(245,158,11,0.38)"/>
          <circle cx="42" cy="107" r="5" fill="#f59e0b"/>
          <text x="58" y="104" fill="#f8fafc" font-family="Inter,sans-serif" font-size="11.5" font-weight="500">Upgrade Authority Check</text>
          <text x="58" y="119" fill="#8b95ab" font-family="IBM Plex Mono,monospace" font-size="9.5">Program bytecode SHA-256 unchanged</text>
          <rect x="22" y="140" width="276" height="42" rx="9" fill="#11121e" stroke="rgba(148,163,184,0.16)"/>
          <text x="38" y="165" fill="#646e84" font-family="IBM Plex Mono,monospace" font-size="9.5">Polling every 45s · Local SQLite alerts</text>
        </svg>`,
      },
    ];

    track.replaceChildren();
    const buildCard = (c, isClone = false) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "tool-visual-card";
      if (isClone) {
        card.setAttribute("aria-hidden", "true");
        card.tabIndex = -1;
      }
      const art = document.createElement("div");
      art.className = "tool-visual-art";
      art.innerHTML = c.svg;
      const copy = document.createElement("div");
      copy.className = "tool-visual-copy";
      const row = document.createElement("div");
      row.className = "tool-visual-title-row";
      const st = document.createElement("strong");
      st.textContent = c.title;
      const bd = document.createElement("span");
      bd.className = "badge neutral";
      bd.textContent = c.badge;
      row.append(st, bd);
      const p = document.createElement("p");
      p.textContent = c.desc;
      copy.append(row, p);
      card.append(art, copy);
      card.addEventListener("click", c.run);
      return card;
    };

    for (const c of CARDS) track.append(buildCard(c, false));
    if (!reducedMotion) {
      for (const c of CARDS) track.append(buildCard(c, true));
    }
  }

  /* ------------------------------------------------------------------------
     6. VERIFIED PROOF LEDGER SWITCHER
     ------------------------------------------------------------------------ */
  function initProofTabs() {
    const btns = document.querySelectorAll("[data-proof-tab]");
    const statEl = el("proof-big-stat");
    const labelEl = el("proof-stat-label");
    const listEl = el("proof-items-list");
    if (!btns.length || !listEl) return;

    const DATA = {
      mainnet: {
        stat: "14 / 14",
        label: "Blind live mainnet benchmark score",
        items: [
          "Dec 11, 2026 Hylo exploit: decoded attacker program and passed 7/7 Lean 4 proofs",
          "Mayan Swift V2 cross-chain pairing (1,109.889 SOL to 43.8884 ETH)",
          "Zero-ETH $609K Ethereum WBTC drain: decoded transfer and two onward splits",
          "Unicode and fake-contract WBTC poisoning decoys filtered automatically",
          "PumpSwap nested CPI tree and lamport conservation checked on mainnet",
        ],
      },
      lean: {
        stat: "80 / 80",
        label: "Automated test suite with Lean 4.36.0 proofs",
        items: [
          "Casebook.nativeBalancesReconcileIff: opening lamports equal closing plus fee",
          "Casebook.signedSumVerifiedIff: multi-tx exploit net extraction totals",
          "Casebook.fundingChronology: flags impossible post-target funding slots",
          "Cost-basis FIFO, LIFO, and average-cost exact cent reconciliation",
          "SHA-256 evidence locker linking every report claim to raw RPC bytes",
        ],
      },
      chains: {
        stat: "6 Chains",
        label: "Native JSON-RPC and 5 cross-chain bridge protocols",
        items: [
          "Solana Mainnet (CPI trees, Anchor IDLs, PDAs, Token-2022, SNS .sol)",
          "Ethereum, Arbitrum, and Base (ERC-20/721/1155 logs, approvals, ENS .eth)",
          "Bitcoin and Tron (UTXO and TRC-20 balances, transactions, and transfers)",
          "Bridges: Circle CCTP V2, Relay, Mayan/Wormhole, deBridge DLN, Socket V3",
          "Off-chain intel: Wayback CDX, RDAP/DNS/ASN, GitHub, Discord ID timestamps",
        ],
      },
    };

    function paint(key) {
      const d = DATA[key] || DATA.mainnet;
      if (statEl) statEl.textContent = d.stat;
      if (labelEl) labelEl.textContent = d.label;
      listEl.replaceChildren();
      for (const line of d.items) {
        const div = document.createElement("div");
        div.textContent = line;
        listEl.append(div);
      }
    }

    btns.forEach(b => {
      b.addEventListener("click", () => {
        btns.forEach(x => x.setAttribute("aria-selected", String(x === b)));
        paint(b.dataset.proofTab);
      });
    });
    paint("mainnet");
  }

  /* ------------------------------------------------------------------------
     7. GLOBAL ⌘K / / SPOTLIGHT COMMAND PALETTE
     ------------------------------------------------------------------------ */
  function initSpotlight() {
    const backdrop = el("spotlight-backdrop");
    const input = el("spotlight-input");
    const list = el("spotlight-results");
    if (!backdrop || !input || !list) return;

    const QUICK_ITEMS = [
      { group: "Actions", title: "Ask Anadu (Autonomous AI)", sub: "Open streaming investigator + live flow canvas", tag: "Anadu", run: () => window.Casebook?.selectView?.("investigate") },
      { group: "Actions", title: "Multi-Chain Block Explorer", sub: "Live Solana & Ethereum blocks + 6-chain lookup", tag: "Explorer", run: () => window.Casebook?.selectView?.("explorer") },
      { group: "Actions", title: "Interactive Onboarding Tour", sub: "4-step walkthrough of Casebook's workflows", tag: "Guide", run: () => openOnboarding(0) },
      { group: "Live Mainnet Demos", title: "Trace $609K Zero-ETH WBTC Drain", sub: "0xbf01878d…b478e0 · RPC log decode + spoof filter", tag: "Ethereum", run: () => window.Casebook?.smartInspect?.("0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0") },
      { group: "Live Mainnet Demos", title: "Investigate vitalik.eth", sub: "ENS lookup, balances & poisoning check", tag: "ENS", run: () => window.Casebook?.askAnadu?.("Investigate vitalik.eth: resolve address, check balance, recent activity, and poisoning dust.", true) },
      { group: "Live Mainnet Demos", title: "PumpSwap CPI & Lean 4 Proof", sub: "ya1EoX4P…KaoVv · Nested CPI + lamport conservation", tag: "Solana", run: () => window.Casebook?.openTrace?.("ya1EoX4PYj6vh3h5iVnqpXrs1K4tB2u1xsYadxU27kbKzGgfNihLgek1qSU68ws3o4VYsngpGFw4HNGqfbKaoVv") },
      { group: "Tools", title: "Cross-Chain Bridge Tracker", sub: "Circle CCTP V2, Relay, Mayan, deBridge, Socket", tag: "Bridges", run: () => window.Casebook?.selectView?.("explorer", new URLSearchParams({ section: "bridges" })) },
      { group: "Tools", title: "Program Audit & Anchor PDA Decoder", sub: "Deployment slot, upgrade authority, verified build", tag: "Programs", run: () => window.Casebook?.selectView?.("explorer", new URLSearchParams({ section: "programs" })) },
      { group: "Tools", title: "Real-Time Monitors & Alerts", sub: "Watch wallets & upgradeable programs", tag: "Alerts", run: () => window.Casebook?.selectView?.("ops", new URLSearchParams({ section: "monitors" })) },
      { group: "Tools", title: "SQL Blockchain Analytics Studio", sub: "Query local indexed SQLite tables & export CSV", tag: "SQL", run: () => window.Casebook?.selectView?.("ops", new URLSearchParams({ section: "sql" })) },
    ];

    let activeIdx = 0;
    let currentRows = [];

    function renderList(filterText = "") {
      const q = filterText.trim();
      const ql = q.toLowerCase();
      list.replaceChildren();
      currentRows = [];

      if (q) {
        currentRows.push(
          { group: "Execute Query", title: `Ask Anadu: "${q.slice(0, 56)}"`, sub: "Run autonomous multi-step investigation + live graph", tag: "↵ Enter", run: () => window.Casebook?.askAnadu?.(q, true) },
          { group: "Execute Query", title: `Inspect in Explorer: "${q.slice(0, 52)}"`, sub: "Auto-detect chain, wallet, tx, program, .sol, or .eth", tag: "Explorer", run: () => window.Casebook?.smartInspect?.(q) },
        );
      }

      for (const item of QUICK_ITEMS) {
        if (!ql || item.title.toLowerCase().includes(ql) || item.sub.toLowerCase().includes(ql) || item.tag.toLowerCase().includes(ql)) {
          currentRows.push(item);
        }
      }

      activeIdx = 0;
      let lastGroup = "";
      currentRows.forEach((item, idx) => {
        if (item.group !== lastGroup) {
          lastGroup = item.group;
          const lbl = document.createElement("div");
          lbl.className = "spotlight-group-label";
          lbl.textContent = lastGroup;
          list.append(lbl);
        }
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "spotlight-item";
        btn.setAttribute("aria-selected", String(idx === activeIdx));
        const left = document.createElement("div");
        const st = document.createElement("strong");
        st.textContent = item.title;
        const sp = document.createElement("span");
        sp.textContent = item.sub;
        left.append(st, sp);
        const tag = document.createElement("span");
        tag.className = "badge neutral";
        tag.textContent = item.tag;
        btn.append(left, tag);
        btn.addEventListener("click", () => { closeSpotlight(); item.run(); });
        list.append(btn);
      });
    }

    function openSpotlight(initial = "") {
      backdrop.hidden = false;
      input.value = initial;
      renderList(initial);
      requestAnimationFrame(() => input.focus());
    }

    function closeSpotlight() {
      backdrop.hidden = true;
    }

    input.addEventListener("input", () => renderList(input.value));
    input.addEventListener("keydown", ev => {
      const btns = [...list.querySelectorAll(".spotlight-item")];
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        activeIdx = Math.min(btns.length - 1, activeIdx + 1);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        activeIdx = Math.max(0, activeIdx - 1);
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        const chosen = currentRows[activeIdx];
        if (chosen) { closeSpotlight(); chosen.run(); }
        return;
      } else if (ev.key === "Escape") {
        closeSpotlight();
        return;
      } else return;
      btns.forEach((b, i) => {
        b.setAttribute("aria-selected", String(i === activeIdx));
        if (i === activeIdx) b.scrollIntoView({ block: "nearest" });
      });
    });

    backdrop.addEventListener("click", ev => { if (ev.target === backdrop) closeSpotlight(); });
    document.addEventListener("keydown", ev => {
      if (ev.key === "Escape" && !backdrop.hidden) {
        closeSpotlight();
      }
    });
    el("open-spotlight-btn")?.addEventListener("click", () => openSpotlight(""));

    window.CasebookOpenSpotlight = openSpotlight;
    window.CasebookToggleSpotlight = () => {
      if (backdrop.hidden) openSpotlight(); else closeSpotlight();
    };
  }

  /* ------------------------------------------------------------------------
     8. INTERACTIVE 4-STEP USER ONBOARDING TOUR
     ------------------------------------------------------------------------ */
  let openOnboarding = () => {};

  function initOnboarding() {
    const backdrop = el("onboarding-backdrop");
    const stepTag = el("onboarding-step-tag");
    const artTitle = el("onboarding-art-title");
    const artSub = el("onboarding-art-sub");
    const heading = el("onboarding-heading");
    const desc = el("onboarding-desc");
    const picksWrap = el("onboarding-picks");
    const dotsWrap = el("onboarding-dots");
    const backBtn = el("onboarding-back");
    const nextBtn = el("onboarding-next");
    const skipBtn = el("onboarding-skip");
    if (!backdrop) return;

    const STEPS = [
      {
        tag: "STEP 1 OF 4 · WELCOME TO CASEBOOK",
        artTitle: "Solana and multi-chain forensics",
        artSub: "Trace drains, audit programs, and verify arithmetic in Lean 4 from one terminal.",
        heading: "Start from any address, transaction, or question",
        desc: "Press ⌘K (or /) from any tab, type into the landing search bar, or launch one of the live mainnet examples below.",
        picks: [
          { title: "$609K WBTC Drain", sub: "Inspect zero-ETH ERC-20 theft", run: () => window.Casebook?.smartInspect?.("0xbf01878d90c2d483f6bf948b4518267f59421c9f0b89b627b6dd7803f3b478e0") },
          { title: "vitalik.eth Check", sub: "Resolve ENS & scan poisoning", run: () => window.Casebook?.askAnadu?.("Investigate vitalik.eth: resolve address, check balance, recent activity, and poisoning dust.", true) },
          { title: "Live Solana Blocks", sub: "Open Explorer block pulse", run: () => window.Casebook?.selectView?.("explorer") },
        ],
      },
      {
        tag: "STEP 2 OF 4 · MEET ANADU",
        artTitle: "Streaming agent with 20 read-only tools",
        artSub: "Anadu runs real RPC reads and pauses when you hit Stop & Steer.",
        heading: "Ask in plain English",
        desc: "Open the Anadu tab to trace funding paths, decode token drains, resolve .sol or .eth names, or follow cross-chain bridges. Watch its status move across thinking, tracking, unbundling, and checking.",
        picks: [],
      },
      {
        tag: "STEP 3 OF 4 · FLOW CANVAS & EXPLORER",
        artTitle: "Interactive flow graph and 6-chain explorer",
        artSub: "Every tool read plots onto the canvas in slot or block order.",
        heading: "Drag, expand counterparties, and export",
        desc: "Double-click any wallet node on the Flow Canvas to pull its next counterparties. Casebook filters lookalike dust automatically and exports PNG, SVG, Mermaid, or JSON Canvas files.",
        picks: [],
      },
      {
        tag: "STEP 4 OF 4 · LEAN 4 & REPORTS",
        artTitle: "Lean 4 math checks and SHA-256 dossiers",
        artSub: "Lamport conservation, exploit totals, and funding chronology checked in Lean 4.36.0.",
        heading: "Export a reproducible report",
        desc: "After an investigation finishes, click Write Full Report to generate a numbered evidence thread and Markdown brief backed by SHA-256 receipts, formatted for protocol war rooms or bounty submissions.",
        picks: [],
      },
    ];

    let step = 0;

    function finish() {
      backdrop.hidden = true;
      try { localStorage.setItem("casebook-onboarded-v2", "1"); } catch {}
    }

    function paintStep() {
      const s = STEPS[step];
      stepTag.textContent = s.tag;
      artTitle.textContent = s.artTitle;
      artSub.textContent = s.artSub;
      heading.textContent = s.heading;
      desc.textContent = s.desc;

      picksWrap.replaceChildren();
      picksWrap.hidden = !s.picks.length;
      for (const pk of s.picks) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "onboarding-pick";
        const st = document.createElement("strong");
        st.textContent = pk.title;
        const sp = document.createElement("span");
        sp.textContent = pk.sub;
        b.append(st, sp);
        b.addEventListener("click", () => { finish(); pk.run(); });
        picksWrap.append(b);
      }

      dotsWrap.replaceChildren();
      STEPS.forEach((_, idx) => {
        const i = document.createElement("i");
        if (idx === step) i.className = "active";
        dotsWrap.append(i);
      });

      backBtn.hidden = step === 0;
      nextBtn.textContent = step === STEPS.length - 1 ? "Launch Anadu →" : "Next";
    }

    openOnboarding = (startStep = 0) => {
      step = startStep;
      paintStep();
      backdrop.hidden = false;
    };

    backBtn?.addEventListener("click", () => { if (step > 0) { step--; paintStep(); } });
    nextBtn?.addEventListener("click", () => {
      if (step < STEPS.length - 1) { step++; paintStep(); }
      else { finish(); window.Casebook?.selectView?.("investigate"); }
    });
    skipBtn?.addEventListener("click", finish);
    backdrop.addEventListener("click", ev => { if (ev.target === backdrop) finish(); });
    document.addEventListener("keydown", ev => {
      if (backdrop.hidden) return;
      if (ev.key === "Escape") finish();
      else if (ev.key === "ArrowRight" && step < STEPS.length - 1) { step++; paintStep(); }
      else if (ev.key === "ArrowLeft" && step > 0) { step--; paintStep(); }
    });

    el("open-guide-btn")?.addEventListener("click", () => openOnboarding(0));
    el("hero-tour-btn")?.addEventListener("click", () => openOnboarding(0));

    // Show onboarding once cleanly for brand-new visitors (unless URL hash jumps directly to a deep tool)
    try {
      const seen = localStorage.getItem("casebook-onboarded-v2");
      const hash = location.hash || "";
      if (!seen && (!hash || hash === "#home") && !navigator.webdriver) {
        setTimeout(() => openOnboarding(0), 650);
      }
    } catch {}
  }

  /* ------------------------------------------------------------------------
     9. EXPLORER CHAIN SELECTOR TILES
     ------------------------------------------------------------------------ */
  function initChainTiles() {
    document.querySelectorAll("[data-chain-quick]").forEach(btn => {
      btn.addEventListener("click", () => {
        const sample = btn.dataset.chainSample || "";
        const inp = el("smart-inspect-input");
        if (inp && sample) {
          inp.value = sample;
          inp.focus();
          window.Casebook?.toast?.(`Loaded sample for ${btn.dataset.chainQuick}. Press Enter or paste your own address or hash.`);
        }
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initHeroCanvas();
    initHeroSearch();
    initPipelineLoop();
    initShowcaseStage();
    initVisualCarousel();
    initProofTabs();
    initSpotlight();
    initOnboarding();
    initChainTiles();
  });
})();
