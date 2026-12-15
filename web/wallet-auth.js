"use strict";

/* ==========================================================================
   Casebook Solana Wallet Sign-In (Ed25519 Off-Chain Auth + Analyst Session)
   Connects Phantom / Solflare / Backpack / window.solana, verifies Ed25519
   signature via /api/auth/challenge -> /api/auth/verify, and syncs analyst
   investigation threads to the connected wallet pubkey.
   ========================================================================== */

(() => {
  const STORAGE_KEY = "casebook-wallet-session-v1";
  const listeners = [];
  let session = null; // { wallet, token, expires_at }

  function shortAddr(addr) {
    const s = String(addr || "");
    return s.length > 12 ? `${s.slice(0, 4)}…${s.slice(-4)}` : s;
  }

  function bytesToBase64(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  function loadStoredSession() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && parsed.wallet && parsed.token) {
        if (parsed.expires_at && Date.parse(parsed.expires_at) <= Date.now()) {
          localStorage.removeItem(STORAGE_KEY);
          return null;
        }
        return parsed;
      }
    } catch {}
    return null;
  }

  function saveStoredSession(next) {
    session = next;
    try {
      if (next) localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      else localStorage.removeItem(STORAGE_KEY);
    } catch {}
    for (const fn of listeners) {
      try { fn(session); } catch {}
    }
    window.dispatchEvent(new CustomEvent("casebook:auth", { detail: { session } }));
  }

  function detectSolanaProvider() {
    if (window.phantom?.solana?.isPhantom) return { name: "Phantom", provider: window.phantom.solana };
    if (window.solflare?.isSolflare) return { name: "Solflare", provider: window.solflare };
    if (window.backpack?.solana) return { name: "Backpack", provider: window.backpack.solana };
    if (window.solana) {
      const name = window.solana.isPhantom ? "Phantom" : window.solana.isSolflare ? "Solflare" : "Solana Wallet";
      return { name, provider: window.solana };
    }
    return null;
  }

  function authHeaders(extra = {}) {
    const headers = { ...extra };
    if (session?.token) headers.Authorization = `Bearer ${session.token}`;
    return headers;
  }

  async function connectWallet() {
    const found = detectSolanaProvider();
    if (!found) {
      window.Casebook?.toast?.("No Solana wallet extension detected (Phantom, Solflare, or Backpack). Local auto-save remains active.");
      return null;
    }
    const { name, provider } = found;
    try {
      const conn = await provider.connect();
      const pubkey = (conn?.publicKey || provider.publicKey)?.toString?.();
      if (!pubkey) throw new Error(`${name} did not return a Solana public key.`);

      const chResp = await fetch("/api/auth/challenge", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ wallet: pubkey }),
      });
      const ch = await chResp.json();
      if (!chResp.ok) throw new Error(ch.error || "Could not create wallet sign-in challenge.");

      if (typeof provider.signMessage !== "function") {
        throw new Error(`${name} does not support off-chain message signing.`);
      }
      const encoded = new TextEncoder().encode(ch.message);
      const signed = await provider.signMessage(encoded, "utf8");
      const sigBytes = signed?.signature || signed;
      if (!sigBytes || sigBytes.length !== 64) {
        throw new Error("Wallet returned an unexpected signature format.");
      }

      const verResp = await fetch("/api/auth/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          wallet: pubkey,
          nonce: ch.nonce,
          signature: bytesToBase64(sigBytes),
        }),
      });
      const ver = await verResp.json();
      if (!verResp.ok) throw new Error(ver.error || "Wallet signature verification failed.");

      saveStoredSession({ wallet: ver.wallet, token: ver.token, expires_at: ver.expires_at, provider: name });

      // Claim any unsaved local threads, cases, labels & watchlists into this wallet workspace
      try {
        await fetch("/api/workspace/claim", {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
          body: JSON.stringify({}),
        });
      } catch {}

      window.Casebook?.toast?.(`Signed in with ${name} (${shortAddr(ver.wallet)}) · Analyst workspace synced`);
      return session;
    } catch (err) {
      const msg = err?.message || "Wallet sign-in cancelled.";
      if (!/reject|cancel/i.test(msg)) {
        window.Casebook?.toast?.(msg);
      } else {
        window.Casebook?.toast?.("Wallet sign-in cancelled.");
      }
      return null;
    }
  }

  async function signMessage(message) {
    const found = detectSolanaProvider();
    if (!found) {
      throw new Error("No Solana wallet extension detected (Phantom, Solflare, or Backpack).");
    }
    const { name, provider } = found;
    let pubkey = (provider.publicKey || session?.wallet)?.toString?.();
    if (!pubkey || !provider.isConnected) {
      const conn = await provider.connect();
      pubkey = (conn?.publicKey || provider.publicKey)?.toString?.();
    }
    if (!pubkey) throw new Error(`${name} did not return a Solana public key.`);
    if (session?.wallet && pubkey !== session.wallet) {
      throw new Error(`Connected ${name} key (${shortAddr(pubkey)}) differs from signed-in wallet (${shortAddr(session.wallet)}).`);
    }
    if (typeof provider.signMessage !== "function") {
      throw new Error(`${name} does not support off-chain message signing.`);
    }
    const encoded = new TextEncoder().encode(String(message || ""));
    const signed = await provider.signMessage(encoded, "utf8");
    const sigBytes = signed?.signature || signed;
    if (!sigBytes || sigBytes.length !== 64) {
      throw new Error("Wallet returned an unexpected signature format.");
    }
    return { wallet: pubkey, signature: bytesToBase64(sigBytes), provider: name };
  }

  async function disconnectWallet() {
    const found = detectSolanaProvider();
    try { await found?.provider?.disconnect?.(); } catch {}
    saveStoredSession(null);
    window.Casebook?.toast?.("Wallet disconnected · Switched to local workspace");
  }

  function renderWalletUI() {
    const btn = document.getElementById("wallet-connect-btn");
    const label = document.getElementById("wallet-connect-label");
    const pop = document.getElementById("wallet-menu-pop");
    const addrEl = document.getElementById("wallet-menu-addr");
    if (!btn || !label) return;

    if (session?.wallet) {
      btn.classList.add("is-connected");
      label.textContent = shortAddr(session.wallet);
      btn.setAttribute("data-tip", `Analyst wallet ${session.wallet} · Click for menu`);
      if (addrEl) addrEl.textContent = session.wallet;
    } else {
      btn.classList.remove("is-connected");
      label.textContent = "Connect Wallet";
      btn.setAttribute("data-tip", "Sign in with Solana wallet to sync Anadu history");
      if (pop) pop.hidden = true;
    }
  }

  async function verifyStoredSession() {
    if (!session?.token) return;
    try {
      const resp = await fetch("/api/auth/me", { headers: authHeaders({ Accept: "application/json" }) });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data.authenticated || data.wallet !== session.wallet) {
        saveStoredSession(null);
      }
    } catch {}
  }

  session = loadStoredSession();

  window.CasebookAuth = {
    getSession: () => session,
    getWallet: () => session?.wallet || null,
    getToken: () => session?.token || null,
    isAuthenticated: () => Boolean(session?.wallet && session?.token),
    authHeaders,
    connectWallet,
    signMessage,
    disconnectWallet,
    onAuthChange(fn) {
      listeners.push(fn);
      fn(session);
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("wallet-connect-btn");
    const pop = document.getElementById("wallet-menu-pop");
    const copyBtn = document.getElementById("wallet-copy-btn");
    const dashBtn = document.getElementById("wallet-open-dashboard-btn");
    const histBtn = document.getElementById("wallet-open-history-btn");
    const discBtn = document.getElementById("wallet-disconnect-btn");

    renderWalletUI();
    verifyStoredSession();

    btn?.addEventListener("click", e => {
      e.stopPropagation();
      if (!session?.wallet) {
        connectWallet();
        return;
      }
      if (pop) pop.hidden = !pop.hidden;
    });

    copyBtn?.addEventListener("click", async () => {
      if (session?.wallet) {
        try { await navigator.clipboard.writeText(session.wallet); window.Casebook?.toast?.("Copied Solana wallet address"); } catch {}
      }
      if (pop) pop.hidden = true;
    });

    dashBtn?.addEventListener("click", () => {
      if (pop) pop.hidden = true;
      location.hash = "#ops?section=cases";
      window.CasebookGraph?.refreshWorkspaceDashboard?.();
    });

    histBtn?.addEventListener("click", () => {
      if (pop) pop.hidden = true;
      window.Casebook?.selectView?.("investigate");
      const drawer = document.getElementById("anadu-history-drawer");
      if (drawer) drawer.hidden = false;
    });

    discBtn?.addEventListener("click", () => {
      if (pop) pop.hidden = true;
      disconnectWallet();
    });

    document.addEventListener("click", e => {
      if (pop && !pop.hidden && !pop.contains(e.target) && e.target !== btn && !btn?.contains(e.target)) {
        pop.hidden = true;
      }
    });

    window.CasebookAuth.onAuthChange(renderWalletUI);
  });
})();
