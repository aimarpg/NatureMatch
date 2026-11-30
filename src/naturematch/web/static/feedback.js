// Feedback page opened by the printed code at an entrance: feedback.html?place=NM-01
// Sends POST /api/v1/feedback (contract in docs/api/README.md). Collects no identity or location.
(function () {
  "use strict";

  const { el, ACTIVITIES } = window.NM;
  const RATING_WORDS = { good: "Spot on", partly: "Partly", bad: "Not really" };
  const $ = (id) => document.getElementById(id);
  const form = $("fb");

  const rawPlace = new URLSearchParams(window.location.search).get("place");
  const scannedPlace = rawPlace && /^[A-Za-z0-9_-]{1,32}$/.test(rawPlace) ? rawPlace : null;
  let placeNames = {};
  let sending = false;
  // One id per page visit: the server can ignore a resend and treat "Edit answer" as an update.
  const submissionId = window.NM.newId();

  function placeOption(value, title, subtitle, checked) {
    const input = el("input", { class: "sr-only", type: "radio", name: "place", value: value });
    input.checked = checked;
    return el(
      "label",
      { class: "option" },
      input,
      el(
        "span",
        { class: "choice" },
        el("span", { class: "dot", "aria-hidden": "true" }),
        el("span", { class: "choice-text" }, el("b", { text: title }), el("small", { text: subtitle }))
      )
    );
  }

  async function buildPlaces() {
    const options = [];
    if (window.NM.isDemo) {
      try {
        const data = await window.NM.loadDemo();
        const places = data.places.slice().sort((a, b) => (b.place_id === scannedPlace) - (a.place_id === scannedPlace));
        for (const p of places) {
          placeNames[p.place_id] = p.name;
          const sub = (p.example ? "Example place" : "Station " + p.place_id) + (p.place_id === scannedPlace ? " · from this code" : "");
          options.push(placeOption(p.place_id, p.name, sub, p.place_id === scannedPlace));
        }
      } catch (error) {
        // fall through to the scanned place only
      }
    }
    if (!options.length && scannedPlace) {
      placeNames[scannedPlace] = "Station " + scannedPlace;
      options.push(placeOption(scannedPlace, "Here: station " + scannedPlace, "From the code you scanned", true));
    }
    placeNames.other = "somewhere else";
    options.push(placeOption("other", "Somewhere else", "Not on the list", false));
    $("places").replaceChildren(...options);
    if (!scannedPlace) $("place-hint").textContent = "No entrance code detected. We don't use your phone's location.";
    update();
  }

  function value(name) {
    const checked = form.querySelector('input[name="' + name + '"]:checked');
    return checked ? checked.value : null;
  }

  function update() {
    const place = value("place");
    const activity = value("activity");
    const rating = value("rating");
    $("p1").className = place ? "done" : "";
    $("p2").className = activity ? "done" : "";
    $("p3").className = rating ? "done" : "";
    const showIssues = rating === "partly" || rating === "bad";
    $("issues").hidden = !showIssues;
    if (!showIssues) form.querySelectorAll('input[name="issue"]').forEach((i) => (i.checked = false));
    $("send").disabled = sending || !(place && activity && rating);
  }

  function setStatus(text, isError) {
    const status = $("fb-status");
    status.className = isError ? "status error" : "status";
    status.textContent = text;
  }

  function showThanks(payload) {
    const activity = ACTIVITIES[payload.activity];
    $("thanks-text").replaceChildren(
      "Your answer for ",
      el("b", { text: placeNames[payload.place_id] || payload.place_id }),
      " (" + (activity ? activity.label : payload.activity) + ": “" + RATING_WORDS[payload.rating] + "”) will help tune future picks.",
      window.NM.isDemo ? " Demo mode: nothing was sent." : ""
    );
    form.hidden = true;
    $("thanks").hidden = false;
    $("thanks-h").focus();
  }

  form.addEventListener("change", update);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if ($("send").disabled) return;
    const payload = {
      id: submissionId,
      place_id: value("place"),
      activity: value("activity"),
      rating: value("rating"),
      issues: Array.from(form.querySelectorAll('input[name="issue"]:checked')).map((i) => i.value),
      submitted_at: new Date().toISOString(),
    };
    if (window.NM.isDemo) {
      showThanks(payload);
      return;
    }
    sending = true;
    update();
    setStatus("Sending…", false);
    try {
      const response = await fetch("/api/v1/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      setStatus("", false);
      showThanks(payload);
    } catch (error) {
      setStatus("Couldn't send your feedback (" + error.message + "). The feedback service may not be available yet. Please try again later.", true);
    } finally {
      sending = false;
      update();
    }
  });

  $("edit").addEventListener("click", () => {
    $("thanks").hidden = true;
    form.hidden = false;
    setStatus("", false);
  });

  if (scannedPlace) {
    $("code-badge").textContent = "Code · " + scannedPlace;
    $("code-badge").hidden = false;
  }
  if (window.NM.isDemo) {
    $("mode-badge").hidden = false;
    $("back").setAttribute("href", "index.html?demo=1");
  }
  buildPlaces();
})();
