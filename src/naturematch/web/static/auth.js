// NatureMatch visitor accounts. PROTOTYPE: accounts live only in this browser (localStorage).
// There is no server, so this is a demo of the sign-up and log-in flow, not real security:
// anyone with access to this browser can clear or read the stored data. See docs/accounts.md.
//
// Passwords are never stored. Only a PBKDF2-HMAC-SHA256 hash with a random salt is kept.
// The Android app (Accounts.kt) uses the same parameters and the same test vectors.
//
// Pages that need a logged-in visitor load this file in <head> with data-require-login.
(function () {
  "use strict";

  const NM = (window.NM = window.NM || {});
  const ACCOUNTS_KEY = "nm.accounts.v1";
  const SESSION_KEY = "nm.session.v1";
  const ITERATIONS = 100000;
  const SALT_BYTES = 16;
  const KEY_BYTES = 32;
  const MIN_PASSWORD = 8;
  const MAX_NAME = 60;

  // ---------- PBKDF2-HMAC-SHA256 ----------
  // Web Crypto only exists in secure contexts (HTTPS or localhost). Plain-HTTP test networks
  // fall back to the small pure-JS implementation below, which gives the same result.

  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  const H0 = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];

  const W = new Uint32Array(64);

  // One SHA-256 compression of the block in W[0..15] into state (8 words, updated in place).
  function compress(state) {
    for (let i = 16; i < 64; i++) {
      const a = W[i - 15], b = W[i - 2];
      const s0 = ((a >>> 7) | (a << 25)) ^ ((a >>> 18) | (a << 14)) ^ (a >>> 3);
      const s1 = ((b >>> 17) | (b << 15)) ^ ((b >>> 19) | (b << 13)) ^ (b >>> 10);
      W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
    }
    let a = state[0], b = state[1], c = state[2], d = state[3];
    let e = state[4], f = state[5], g = state[6], h = state[7];
    for (let i = 0; i < 64; i++) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    state[0] += a; state[1] += b; state[2] += c; state[3] += d;   // Uint32Array wraps mod 2^32
    state[4] += e; state[5] += f; state[6] += g; state[7] += h;
  }

  function wordsToBytes(words) {
    const out = new Uint8Array(words.length * 4);
    const view = new DataView(out.buffer);
    words.forEach((v, i) => view.setUint32(i * 4, v));
    return out;
  }

  function bytesToWords(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
    return Uint32Array.from({ length: bytes.length / 4 }, (_, i) => view.getUint32(i * 4));
  }

  function sha256(bytes) {
    const bitLen = bytes.length * 8;
    const total = (((bytes.length + 9 + 63) >> 6) << 6);
    const msg = new Uint8Array(total);
    msg.set(bytes);
    msg[bytes.length] = 0x80;
    const view = new DataView(msg.buffer);
    view.setUint32(total - 8, Math.floor(bitLen / 0x100000000));
    view.setUint32(total - 4, bitLen >>> 0);
    const state = new Uint32Array(H0);
    for (let off = 0; off < total; off += 64) {
      for (let i = 0; i < 16; i++) W[i] = view.getUint32(off + i * 4);
      compress(state);
    }
    return wordsToBytes(state);
  }

  // SHA-256 state after the HMAC key block (key XOR pad), reused for every PBKDF2 round.
  function keyState(key, pad) {
    const block = new Uint8Array(64);
    block.set(key);
    for (let i = 0; i < 64; i++) block[i] ^= pad;
    const words = bytesToWords(block);
    for (let i = 0; i < 16; i++) W[i] = words[i];
    const state = new Uint32Array(H0);
    compress(state);
    return state;
  }

  // Hash of (64-byte key block already in state) + 32-byte message in msg: one more compression.
  // Final block: message (8 words), 0x80 padding, zeros, length 96 bytes = 768 bits.
  function finish32(state, start, msg) {
    state.set(start);
    for (let i = 0; i < 8; i++) W[i] = msg[i];
    W[8] = 0x80000000;
    for (let i = 9; i < 15; i++) W[i] = 0;
    W[15] = 768;
    compress(state);
  }

  // PBKDF2-HMAC-SHA256 for a 32-byte key (one output block).
  function pbkdf2Fallback(password, salt, iterations) {
    const key = password.length > 64 ? sha256(password) : password;
    const inner = keyState(key, 0x36);
    const outer = keyState(key, 0x5c);
    // U1 = HMAC(password, salt || INT(1)): the salt has any length, so hash it the long way.
    const first = new Uint32Array(8);
    const innerFirst = new Uint8Array(64 + salt.length + 4);
    innerFirst.set(new Uint8Array(64).map((_, i) => (key[i] || 0) ^ 0x36));
    innerFirst.set(salt, 64);
    innerFirst.set([0, 0, 0, 1], 64 + salt.length);
    finish32(first, outer, bytesToWords(sha256(innerFirst)));
    const u = first.slice();
    const t = first.slice();
    const s = new Uint32Array(8);
    for (let n = 1; n < iterations; n++) {
      finish32(s, inner, u);   // inner hash
      finish32(u, outer, s);   // outer hash -> next U
      for (let i = 0; i < 8; i++) t[i] ^= u[i];
    }
    return wordsToBytes(t);
  }

  async function pbkdf2(password, salt, iterations) {
    const pw = new TextEncoder().encode(password);
    const subtle = window.isSecureContext && window.crypto && window.crypto.subtle;
    if (subtle) {
      const key = await subtle.importKey("raw", pw, "PBKDF2", false, ["deriveBits"]);
      const bits = await subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: salt, iterations: iterations }, key, KEY_BYTES * 8);
      return new Uint8Array(bits);
    }
    return pbkdf2Fallback(pw, salt, iterations);
  }

  const toHex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  const fromHex = (hex) => new Uint8Array(hex.match(/../g).map((h) => parseInt(h, 16)));

  function randomBytes(n) {
    const out = new Uint8Array(n);
    window.crypto.getRandomValues(out);   // available on plain HTTP too
    return out;
  }

  // ---------- storage ----------

  function readJSON(key, fallback) {
    try {
      const raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  }

  const normalizeEmail = (email) => String(email || "").trim().toLowerCase();

  // ---------- validation (same rules as AccountRules in the Android app) ----------

  function validate(name, email, password, confirm) {
    const errors = {};
    const cleanName = String(name || "").trim();
    if (!cleanName) errors.name = "Enter your name.";
    else if (cleanName.length > MAX_NAME) errors.name = "Use " + MAX_NAME + " characters or fewer.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizeEmail(email))) errors.email = "Enter a valid email address.";
    if (String(password || "").length < MIN_PASSWORD) errors.password = "Use at least " + MIN_PASSWORD + " characters.";
    if (confirm !== undefined && confirm !== password) errors.confirm = "The passwords don't match.";
    return errors;
  }

  // ---------- public API ----------

  NM.auth = {
    MIN_PASSWORD: MIN_PASSWORD,

    validate: validate,

    async register(name, email, password, confirm) {
      const errors = validate(name, email, password, confirm);
      if (Object.keys(errors).length) return { ok: false, errors: errors };
      const accounts = readJSON(ACCOUNTS_KEY, {});
      const key = normalizeEmail(email);
      if (accounts[key]) return { ok: false, errors: { email: "There is already an account with this email. Log in instead." } };
      const salt = randomBytes(SALT_BYTES);
      const hash = await pbkdf2(password, salt, ITERATIONS);
      accounts[key] = {
        name: String(name).trim(),
        salt: toHex(salt),
        hash: toHex(hash),
        iterations: ITERATIONS,
        created: new Date().toISOString(),
      };
      window.localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(accounts));
      return { ok: true, session: startSession(key, accounts[key].name) };
    },

    async login(email, password) {
      const key = normalizeEmail(email);
      const account = readJSON(ACCOUNTS_KEY, {})[key];
      // Same message whether the email or the password is wrong.
      const wrong = { ok: false, error: "Email or password is incorrect." };
      if (!account || !password) return wrong;
      const hash = await pbkdf2(password, fromHex(account.salt), account.iterations);
      if (toHex(hash) !== account.hash) return wrong;
      return { ok: true, session: startSession(key, account.name) };
    },

    current() {
      const session = readJSON(SESSION_KEY, null);
      if (!session || !session.email) return null;
      return readJSON(ACCOUNTS_KEY, {})[session.email] ? session : null;
    },

    logout() {
      window.localStorage.removeItem(SESSION_KEY);
      window.location.replace("login.html");
    },

    // Exposed for checks against the shared test vectors (docs/accounts.md).
    pbkdf2Hex: async (password, saltHex, iterations) => toHex(await pbkdf2(password, fromHex(saltHex), iterations)),
    pbkdf2FallbackHex: (password, saltHex, iterations) =>
      toHex(pbkdf2Fallback(new TextEncoder().encode(password), fromHex(saltHex), iterations)),
  };

  function startSession(email, name) {
    const session = { email: email, name: name, since: new Date().toISOString() };
    window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    return session;
  }

  // ---------- page guard and account bar ----------

  const script = document.currentScript;
  if (script && script.hasAttribute("data-require-login") && !NM.auth.current()) {
    const here = window.location.pathname.split("/").pop() || "index.html";
    const next = encodeURIComponent(here + window.location.search);
    window.location.replace("login.html?next=" + next);
    return;
  }

  // Fills <div id="account"> with "Hi, name" and a log-out button, once the page has loaded.
  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.getElementById("account");
    const session = NM.auth.current();
    if (!bar || !session) return;
    const hello = document.createElement("span");
    hello.className = "account-name";
    hello.textContent = "Hi, " + session.name;
    const out = document.createElement("button");
    out.type = "button";
    out.className = "btn-light btn-small";
    out.textContent = "Log out";
    out.addEventListener("click", () => NM.auth.logout());
    bar.replaceChildren(hello, out);
    bar.hidden = false;
  });
})();
