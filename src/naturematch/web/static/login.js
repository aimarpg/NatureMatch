// Log-in and sign-up page. Accounts are stored by the NatureMatch API (see auth.js).
(function () {
  "use strict";

  const auth = window.NM.auth;
  const $ = (id) => document.getElementById(id);
  const FIELDS = ["name", "email", "password", "confirm"];

  // Only go back to one of our own pages (no open redirect to another site).
  function nextPage() {
    const next = new URLSearchParams(window.location.search).get("next") || "";
    return /^[\w-]+\.html(\?[\w=&%.-]*)?$/.test(next) ? next : "index.html";
  }

  if (auth.current()) {
    window.location.replace(nextPage());
    return;
  }

  let mode = window.location.hash === "#signup" ? "signup" : "login";
  let busy = false;

  function setMode(newMode) {
    mode = newMode;
    const signup = mode === "signup";
    $("title").textContent = signup ? "Create your account" : "Welcome back";
    $("subtitle").textContent = signup
      ? "You need an account to see recommendations. It takes a minute."
      : "Log in to find your green space.";
    for (const tab of document.querySelectorAll("[data-mode]")) {
      tab.setAttribute("aria-selected", String(tab.dataset.mode === mode));
    }
    $("auth-form").setAttribute("aria-labelledby", signup ? "tab-signup" : "tab-login");
    $("field-name").hidden = !signup;
    $("field-confirm").hidden = !signup;
    $("hint-password").hidden = !signup;
    $("password").setAttribute("autocomplete", signup ? "new-password" : "current-password");
    $("submit").textContent = signup ? "Create account" : "Log in";
    $("switch-text").textContent = signup ? "Already have an account?" : "New to NatureMatch?";
    $("switch-mode").textContent = signup ? "Log in" : "Create an account";
    clearErrors();
    history.replaceState(null, "", window.location.pathname + window.location.search + (signup ? "#signup" : ""));
  }

  function clearErrors() {
    for (const f of FIELDS) {
      $("err-" + f).textContent = "";
      $(f).removeAttribute("aria-invalid");
    }
    $("form-error").hidden = true;
    $("form-error").textContent = "";
  }

  function showErrors(errors) {
    let first = null;
    for (const f of FIELDS) {
      if (!errors[f]) continue;
      $("err-" + f).textContent = errors[f];
      $(f).setAttribute("aria-invalid", "true");
      first = first || $(f);
    }
    if (first) first.focus();
  }

  function showFormError(text) {
    $("form-error").textContent = text;
    $("form-error").hidden = false;
  }

  document.querySelector(".tabs").addEventListener("click", (event) => {
    const tab = event.target.closest("[data-mode]");
    if (tab && tab.dataset.mode !== mode) setMode(tab.dataset.mode);
  });
  $("switch-mode").addEventListener("click", () => setMode(mode === "signup" ? "login" : "signup"));

  $("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    clearErrors();
    const values = {};
    for (const f of FIELDS) values[f] = $(f).value;

    busy = true;
    const button = $("submit");
    const label = button.textContent;
    button.disabled = true;
    button.textContent = mode === "signup" ? "Creating account…" : "Checking…";
    try {
      if (mode === "signup") {
        const result = await auth.register(values.name, values.email, values.password, values.confirm);
        if (!result.ok) return showErrors(result.errors);
      } else {
        const result = await auth.login(values.email, values.password);
        if (!result.ok) {
          $("password").value = "";
          return showFormError(result.error);
        }
      }
      window.location.replace(nextPage());
    } catch (error) {
      showFormError("Couldn't " + (mode === "signup" ? "create the account" : "log in") + ": " + error.message + ". Try again.");
    } finally {
      busy = false;
      button.disabled = false;
      button.textContent = label;
    }
  });

  setMode(mode);
})();
