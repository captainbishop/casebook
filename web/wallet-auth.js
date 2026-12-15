"use strict";

/* ==========================================================================
   Casebook Solana Wallet Sign-In (Ed25519 Off-Chain Auth + Wallet Picker)
   Provides an interactive Solana wallet selector (Phantom, Solflare, Jupiter,
   Backpack, OKX, plus auto-detected Wallet Standard wallets), verifies an
   off-chain Ed25519 signature via /api/auth/challenge -> /api/auth/verify,
   and syncs analyst threads, canvases, labels, and watchlists per wallet.
   ========================================================================== */

(() => {
  const STORAGE_KEY = "casebook-wallet-session-v1";
  const listeners = [];
  const standardWallets = new Map();
  let session = null; // { wallet, token, expires_at, provider }
  let activeProviderObj = null;

  function shortAddr(addr) {
    const s = String(addr || "");
    return s.length > 12 ? `${s.slice(0, 4)}…${s.slice(-4)}` : s;
  }

  function bytesToBase64(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  function base64ToBytes(b64) {
    const bin = atob(String(b64 || ""));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  const B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  function bytesToBase58(bytes) {
    if (!bytes || !bytes.length) return "";
    const digits = [0];
    for (let i = 0; i < bytes.length; i++) {
      let carry = bytes[i];
      for (let j = 0; j < digits.length; j++) {
        carry += digits[j] << 8;
        digits[j] = carry % 58;
        carry = (carry / 58) | 0;
      }
      while (carry > 0) {
        digits.push(carry % 58);
        carry = (carry / 58) | 0;
      }
    }
    let out = "";
    for (let i = 0; i < bytes.length && bytes[i] === 0; i++) out += "1";
    for (let i = digits.length - 1; i >= 0; i--) out += B58_ALPHABET[digits[i]];
    return out;
  }

  // Listen for Solana Wallet Standard registrations (Jupiter, Phantom, Solflare, Backpack, etc.)
  function registerStandardWallet(wallet) {
    if (!wallet || !wallet.name || !wallet.features) return;
    if (!wallet.features["standard:connect"] || !wallet.features["solana:signMessage"]) return;
    standardWallets.set(String(wallet.name).toLowerCase(), wallet);
  }
  try {
    window.addEventListener("wallet-standard:register-wallet", ev => {
      if (typeof ev?.detail === "function") ev.detail({ register: (...ws) => ws.forEach(registerStandardWallet) });
    });
    window.dispatchEvent(new CustomEvent("wallet-standard:app-ready", {
      detail: { register: (...ws) => ws.forEach(registerStandardWallet) },
    }));
  } catch {}

  function wrapStandardWallet(wallet) {
    return {
      isStandard: true,
      isConnected: false,
      publicKey: null,
      async connect() {
        const res = await wallet.features["standard:connect"].connect();
        const acct = res?.accounts?.[0] || wallet.accounts?.[0];
        if (!acct) throw new Error(`${wallet.name} returned no Solana account.`);
        this._account = acct;
        this.publicKey = { toString: () => acct.address };
        this.isConnected = true;
        return { publicKey: this.publicKey };
      },
      async signMessage(messageBytes) {
        const acct = this._account || wallet.accounts?.[0];
        if (!acct) throw new Error(`${wallet.name} is not connected.`);
        const out = await wallet.features["solana:signMessage"].signMessage({
          account: acct,
          message: messageBytes,
        });
        const first = Array.isArray(out) ? out[0] : out;
        return { signature: first?.signature || first };
      },
      async signAndSendTransactionBytes(rawBytes) {
        const acct = this._account || wallet.accounts?.[0];
        if (!acct) throw new Error(`${wallet.name} is not connected.`);
        if (wallet.features["solana:signAndSendTransaction"]) {
          const out = await wallet.features["solana:signAndSendTransaction"].signAndSendTransaction({
            account: acct,
            transaction: rawBytes,
            chain: "solana:mainnet",
          });
          const first = Array.isArray(out) ? out[0] : out;
          const sigRaw = first?.signature || first;
          const sigStr = typeof sigRaw === "string" ? sigRaw : bytesToBase58(new Uint8Array(sigRaw));
          return { signature: sigStr };
        }
        if (wallet.features["solana:signTransaction"]) {
          const out = await wallet.features["solana:signTransaction"].signTransaction({
            account: acct,
            transaction: rawBytes,
            chain: "solana:mainnet",
          });
          const first = Array.isArray(out) ? out[0] : out;
          const signedBytes = new Uint8Array(first?.signedTransaction || first);
          return { signed_tx_base64: bytesToBase64(signedBytes) };
        }
        throw new Error(`${wallet.name} does not expose Solana transaction signing.`);
      },
      async disconnect() {
        try { await wallet.features["standard:disconnect"]?.disconnect?.(); } catch {}
        this.isConnected = false;
        this.publicKey = null;
      },
    };
  }

  function findStandardByMatch(substr) {
    const q = substr.toLowerCase();
    for (const [k, w] of standardWallets.entries()) {
      if (k.includes(q)) return wrapStandardWallet(w);
    }
    return null;
  }

  const WALLET_CATALOG = [
    {
      id: "phantom",
      name: "Phantom",
      subtitle: "Solana & multi-chain extension",
      icon: "logos/phantom.png",
      installUrl: "https://phantom.app/",
      detect: () => (window.phantom?.solana?.isPhantom ? window.phantom.solana : null)
        || (window.solana?.isPhantom ? window.solana : null)
        || findStandardByMatch("phantom"),
    },
    {
      id: "solflare",
      name: "Solflare",
      subtitle: "Native Solana wallet",
      icon: "logos/solflare.png",
      installUrl: "https://solflare.com/",
      detect: () => (window.solflare?.isSolflare ? window.solflare : null)
        || (window.solana?.isSolflare ? window.solana : null)
        || findStandardByMatch("solflare"),
    },
    {
      id: "jupiter",
      name: "Jupiter",
      subtitle: "Jupiter Mobile & Extension",
      icon: "logos/jupiter.svg",
      installUrl: "https://jup.ag/mobile",
      detect: () => window.jupiter?.solana
        || (window.solana?.isJupiter ? window.solana : null)
        || findStandardByMatch("jupiter"),
    },
    {
      id: "backpack",
      name: "Backpack",
      subtitle: "xNFT & Solana wallet",
      icon: "logos/backpack.png",
      installUrl: "https://backpack.app/",
      detect: () => window.backpack?.solana
        || (window.xnft?.solana || null)
        || findStandardByMatch("backpack"),
    },
    {
      id: "okx",
      name: "OKX Wallet",
      subtitle: "Solana & multi-chain wallet",
      icon: "logos/okx.png",
      installUrl: "https://www.okx.com/web3",
      detect: () => window.okxwallet?.solana
        || findStandardByMatch("okx"),
    },
  ];

  function getAvailableWallets() {
    const list = WALLET_CATALOG.map(item => ({
      ...item,
      provider: item.detect(),
    }));
    // Append any additional Wallet Standard wallets not already in WALLET_CATALOG
    const knownNames = new Set(list.map(w => w.id));
    for (const [key, w] of standardWallets.entries()) {
      if ([...knownNames].some(id => key.includes(id))) continue;
      list.push({
        id: key,
        name: w.name,
        subtitle: "Detected Wallet Standard provider",
        icon: w.icon || "logos/solana.png",
        installUrl: "",
        provider: wrapStandardWallet(w),
      });
    }
    // Sort detected/installed wallets first while preserving catalog order
    list.sort((a, b) => Number(Boolean(b.provider)) - Number(Boolean(a.provider)));
    return list;
  }

  function resolveProviderByName(name) {
    if (activeProviderObj) return { name: session?.provider || name || "Solana Wallet", provider: activeProviderObj };
    const all = getAvailableWallets();
    if (name) {
      const hit = all.find(w => w.name.toLowerCase() === String(name).toLowerCase() && w.provider);
      if (hit) return { name: hit.name, provider: hit.provider };
    }
    const first = all.find(w => w.provider);
    if (first) return { name: first.name, provider: first.provider };
    if (window.solana) return { name: "Solana Wallet", provider: window.solana };
    return null;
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

  function authHeaders(extra = {}) {
    const headers = { ...extra };
    if (session?.token) headers.Authorization = `Bearer ${session.token}`;
    return headers;
  }

  function closeWalletModal() {
    const modal = document.getElementById("wallet-modal-backdrop");
    if (modal) modal.hidden = true;
  }

  function openWalletModal() {
    const modal = document.getElementById("wallet-modal-backdrop");
    const listEl = document.getElementById("wallet-modal-list");
    if (!modal || !listEl) {
      connectWithChoice(null);
      return;
    }
    const wallets = getAvailableWallets();
    listEl.replaceChildren();
    for (const w of wallets) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "wallet-option-btn";

      const left = document.createElement("div");
      left.className = "wallet-option-left";
      const img = document.createElement("img");
      img.src = w.icon;
      img.alt = "";
      img.className = "wallet-option-icon";
      img.width = 28;
      img.height = 28;
      const copy = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = w.name;
      const sub = document.createElement("span");
      sub.textContent = w.subtitle;
      copy.append(title, sub);
      left.append(img, copy);

      const status = document.createElement("span");
      status.className = w.provider ? "badge ok" : "badge neutral";
      status.textContent = w.provider ? "Detected" : "Install ↗";

      btn.append(left, status);
      btn.addEventListener("click", async () => {
        if (!w.provider) {
          if (w.installUrl) window.open(w.installUrl, "_blank", "noopener,noreferrer");
          window.Casebook?.toast?.(`Install ${w.name} extension, then refresh Casebook to sign in.`);
          return;
        }
        closeWalletModal();
        await connectWithChoice(w);
      });
      listEl.append(btn);
    }
    modal.hidden = false;
  }

  async function connectWithChoice(choice) {
    const resolved = choice?.provider ? { name: choice.name, provider: choice.provider } : resolveProviderByName(null);
    if (!resolved) {
      window.Casebook?.toast?.("No Solana wallet extension detected. Choose a wallet to install or keep using local auto-save.");
      return null;
    }
    const { name, provider } = resolved;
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

      activeProviderObj = provider;
      saveStoredSession({ wallet: ver.wallet, token: ver.token, expires_at: ver.expires_at, provider: name });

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

  async function connectWallet() {
    openWalletModal();
    return null;
  }

  async function signMessage(message) {
    const found = resolveProviderByName(session?.provider);
    if (!found) {
      throw new Error("No Solana wallet extension detected (Phantom, Solflare, Jupiter, Backpack, or OKX).");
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

  async function signAndSendMemoTx(unsignedTxBase64) {
    if (!session?.wallet) {
      openWalletModal();
      throw new Error("Connect your Solana wallet first.");
    }
    const rawBytes = base64ToBytes(unsignedTxBase64);
    // Prefer Wallet Standard provider matching the signed-in wallet (supports raw Uint8Array natively across Phantom/Solflare/Jupiter/Backpack/MetaMask)
    const stdPref = session?.provider ? findStandardByMatch(session.provider) : null;
    const anyStd = stdPref || (standardWallets.size ? wrapStandardWallet([...standardWallets.values()][0]) : null);
    let provider = (activeProviderObj?.isStandard ? activeProviderObj : anyStd) || resolveProviderByName(session?.provider)?.provider;
    if (!provider) {
      throw new Error("No Solana wallet extension available for signing.");
    }
    if (!provider.isConnected) {
      await provider.connect();
    }
    let sig = null;
    let signedB64 = null;
    if (typeof provider.signAndSendTransactionBytes === "function") {
      const res = await provider.signAndSendTransactionBytes(rawBytes);
      sig = res.signature || null;
      signedB64 = res.signed_tx_base64 || null;
    } else if (typeof provider.request === "function") {
      // Legacy Phantom / Solflare request() fallback accepts base58 serialized transaction message
      const res = await provider.request({
        method: "signAndSendTransaction",
        params: { message: bytesToBase58(rawBytes) },
      });
      sig = res?.signature || (typeof res === "string" ? res : null);
    } else {
      throw new Error("Your wallet extension did not register Solana Wallet Standard signing. Update Phantom/Solflare or use Wallet Standard.");
    }
    if (!sig && signedB64) {
      const bResp = await fetch("/api/agent/inscription-broadcast", {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
        body: JSON.stringify({ signed_tx_base64: signedB64 }),
      });
      const bData = await bResp.json();
      if (!bResp.ok) throw new Error(bData.error || "Failed to broadcast signed Memo transaction.");
      sig = bData.signature;
    }
    if (!sig) throw new Error("Wallet did not return a transaction signature.");
    return { signature: sig, explorer_url: `https://explorer.solana.com/tx/${sig}`, provider: session?.provider || "Solana Wallet" };
  }

  async function disconnectWallet() {
    const found = resolveProviderByName(session?.provider);
    try { await found?.provider?.disconnect?.(); } catch {}
    activeProviderObj = null;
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
      btn.setAttribute("data-tip", "Choose Phantom, Solflare, Jupiter, Backpack, or OKX");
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
    openWalletModal,
    connectWallet,
    signMessage,
    signAndSendMemoTx,
    disconnectWallet,
    onAuthChange(fn) {
      listeners.push(fn);
      fn(session);
    },
  };

  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("wallet-connect-btn");
    const pop = document.getElementById("wallet-menu-pop");
    const modal = document.getElementById("wallet-modal-backdrop");
    const modalClose = document.getElementById("wallet-modal-close");
    const profBtn = document.getElementById("wallet-open-profile-btn");
    const copyBtn = document.getElementById("wallet-copy-btn");
    const dashBtn = document.getElementById("wallet-open-dashboard-btn");
    const histBtn = document.getElementById("wallet-open-history-btn");
    const discBtn = document.getElementById("wallet-disconnect-btn");

    renderWalletUI();
    verifyStoredSession();

    btn?.addEventListener("click", e => {
      e.stopPropagation();
      if (!session?.wallet) {
        openWalletModal();
        return;
      }
      if (pop) pop.hidden = !pop.hidden;
    });

    modalClose?.addEventListener("click", closeWalletModal);
    modal?.addEventListener("click", e => {
      if (e.target === modal) closeWalletModal();
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && modal && !modal.hidden) closeWalletModal();
    });

    profBtn?.addEventListener("click", () => {
      if (pop) pop.hidden = true;
      location.hash = "#profile";
      window.CasebookProfile?.refreshProfile?.();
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
      if (pop && !pop.hidden && !pop.contains(e.target) && e.target !== btn) {
        pop.hidden = true;
      }
    });

    window.CasebookAuth.onAuthChange(renderWalletUI);
  });
})();
