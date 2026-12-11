// Shared helpers for the NatureMatch visitor pages. No framework, no build step.
// All API text is inserted with textContent (never innerHTML).
(function () {
  "use strict";

  // auth.js may already have created NM (it loads in <head> on protected pages).
  const NM = (window.NM = window.NM || {});

  // Keep in sync with config/activity_profiles.yaml (checked by tests/integration/test_web.py).
  NM.ACTIVITIES = {
    quiet_studying: { label: "Quiet study", title: "quiet study" },
    socialising: { label: "Socialising", title: "socialising" },
    exercising: { label: "Exercise", title: "exercise" },
    picnicking: { label: "Picnic", title: "a picnic" },
    relaxing: { label: "Relaxing", title: "relaxing" },
    family_play: { label: "Family play", title: "family play" },
  };

  // ?demo=1 loads clearly labelled simulated data instead of calling the API.
  NM.isDemo = new URLSearchParams(window.location.search).get("demo") === "1";

  // el("div", { class: "x", text: "hi" }, child, "text", ...)
  NM.el = function (tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === null || value === undefined) continue;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else node.setAttribute(key, String(value));
      }
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : String(child));
    }
    return node;
  };

  NM.fetchJSON = async function (url, options) {
    const response = await fetch(url, Object.assign({ headers: { Accept: "application/json" } }, options));
    if (!response.ok) {
      const error = new Error("HTTP " + response.status);
      error.status = response.status;
      throw error;
    }
    return response.json();
  };

  NM.loadDemo = function () {
    return NM.fetchJSON("demo/demo-data.json");
  };

  NM.ago = function (date) {
    const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
    if (seconds < 60) return "just now";
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return minutes + " min ago";
    const hours = Math.round(minutes / 60);
    if (hours < 24) return hours + " h ago";
    return Math.round(hours / 24) + " d ago";
  };

  NM.clock = function (date) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };

  NM.newId = function () {
    if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
    // randomUUID needs a secure context; plain-HTTP test networks fall back to this.
    let id = "";
    for (let i = 0; i < 32; i++) id += Math.floor(Math.random() * 16).toString(16);
    return id;
  };
})();
