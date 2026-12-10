// NatureMatch visitor accounts, stored by the API (SQLite on the server; docs/accounts.md).
//
// Sign-up and log-in send the password to the API, which hashes it. Use the site over HTTPS
// (Tailscale Serve) outside the isolated test network. The browser keeps only the log-in
// token and the visitor's name in localStorage; log-out deletes the token on the server too.
//
// Pages that need a logged-in visitor load this file in <head> with data-require-login.
(function () {
  "use strict";

  const NM = (window.NM = window.NM || {});
  const SESSION_KEY = "nm.session.v2";
  const MIN_PASSWORD = 8;
  const MAX_NAME = 60;

  // Old prototype data (accounts kept in this browser) is no longer used: remove it.
  try {
    window.localStorage.removeItem("nm.accounts.v1");
    window.localStorage.removeItem("nm.session.v1");
  } catch (e) { /* storage disabled */ }

  function readSession() {
    try {
      const session = JSON.parse(window.localStorage.getItem(SESSION_KEY) || "null");
      return session && session.token ? session : null;
    } catch (e) {
      return null;
    }
  }

  function saveSession(result) {
    const session = { token: result.token, name: result.account.name, email: result.account.email };
    window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    return session;
  }

  const normalizeEmail = (email) => String(email || "").trim().toLowerCase();

  // ---------- validation (same rules and messages as the API and the Android app) ----------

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

  async function post(path, body, token) {
    const headers = { "Content-Type": "application/json", Accept: "application/json" };
    if (token) headers.Authorization = "Bearer " + token;
    let response;
    try {
      response = await fetch(path, { method: "POST", headers: headers, body: JSON.stringify(body) });
    } catch (e) {
      throw new Error("the NatureMatch server can't be reached");
    }
    let data = null;
    try { data = await response.json(); } catch (e) { /* empty body */ }
    return { status: response.status, data: data || {} };
  }

  // ---------- public API ----------

  NM.auth = {
    MIN_PASSWORD: MIN_PASSWORD,

    validate: validate,

    async register(name, email, password, confirm) {
      const errors = validate(name, email, password, confirm);
      if (Object.keys(errors).length) return { ok: false, errors: errors };
      const r = await post("/auth/register", { name: String(name).trim(), email: email, password: password });
      if (r.status === 201) return { ok: true, session: saveSession(r.data) };
      if (r.data.errors) return { ok: false, errors: r.data.errors };
      throw new Error("HTTP " + r.status);
    },

    async login(email, password) {
      if (!normalizeEmail(email) || !password) return { ok: false, error: "Email or password is incorrect." };
      const r = await post("/auth/login", { email: email, password: password });
      if (r.status === 200) return { ok: true, session: saveSession(r.data) };
      if (r.status === 401) return { ok: false, error: r.data.detail || "Email or password is incorrect." };
      throw new Error("HTTP " + r.status);
    },

    current: readSession,

    // Authorization header for API calls that need the visitor.
    headers() {
      const session = readSession();
      return session ? { Authorization: "Bearer " + session.token } : {};
    },

    forget() {
      window.localStorage.removeItem(SESSION_KEY);
    },

    async deleteAccount() {
      const session = readSession();
      if (!session) return;
      const response = await fetch("/auth/me", { method: "DELETE", headers: NM.auth.headers() });
      if (response.status !== 204 && response.status !== 401) throw new Error("HTTP " + response.status);
      NM.auth.forget();
      window.location.replace("login.html#signup");
    },

    async logout() {
      const session = readSession();
      NM.auth.forget();
      if (session) {
        try { await post("/auth/logout", {}, session.token); } catch (e) { /* offline: token expires */ }
      }
      window.location.replace("login.html");
    },
  };

  // ---------- page guard and account bar ----------

  function toLogin() {
    const here = window.location.pathname.split("/").pop() || "index.html";
    window.location.replace("login.html?next=" + encodeURIComponent(here + window.location.search));
  }

  const script = document.currentScript;
  const guarded = script && script.hasAttribute("data-require-login");
  if (guarded && !readSession()) {
    toLogin();
    return;
  }

  // A token deleted or expired on the server sends the visitor back to log in.
  if (guarded) {
    fetch("/auth/me", { headers: NM.auth.headers() })
      .then((response) => {
        if (response.status === 401) {
          NM.auth.forget();
          toLogin();
        }
      })
      .catch(() => { /* server unreachable: the page shows its own error */ });
  }

  // Fills <div id="account"> with "Hi, name" and a log-out button, once the page has loaded.
  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.getElementById("account");
    const session = readSession();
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

    const del = document.getElementById("delete-account");
    if (del) {
      del.addEventListener("click", async () => {
        if (!window.confirm("Delete your NatureMatch account? Your check-ins stay only as anonymous counts.")) return;
        try {
          await NM.auth.deleteAccount();
        } catch (e) {
          window.alert("Couldn't delete the account (" + e.message + "). Try again.");
        }
      });
    }
  });
})();
