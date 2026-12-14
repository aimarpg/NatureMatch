// Visitor recommendations page.
// The web ranking compares live and labelled simulated places using the latest API readings.
// NFC totals are loaded for live stations. The ?demo=1 view uses a local fixture.
(function () {
  "use strict";

  const { el, ACTIVITIES } = window.NM;
  const REFRESH_MS = 10000;
  const REQUEST_TIMEOUT_MS = 8000;
  const NEED_WORDS = { step_free: "a step-free route", tables: "tables", benches: "benches" };
  const QUALITY_WORDS = { ok: "ok", stale: "stale", missing: "missing", experimental: "experimental", simulated: "simulated" };

  const state = {
    activity: "quiet_studying",
    // The API has no surveyed access data yet, so live mode starts with no must-haves:
    // switching one on moves places to "Not known yet" instead of guessing.
    needs: { step_free: window.NM.isDemo, tables: false, benches: false },
  };
  let requestSeq = 0;
  let timer = null;
  let demoData = null;
  let hasRendered = false;

  const $ = (id) => document.getElementById(id);

  // ---------- controls ----------

  function syncControls() {
    document.querySelectorAll("[data-activity]").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.activity === state.activity));
    });
    document.querySelectorAll("[data-need]").forEach((b) => {
      b.setAttribute("aria-checked", String(Boolean(state.needs[b.dataset.need])));
    });
  }

  $("activities").addEventListener("click", (event) => {
    const button = event.target.closest("[data-activity]");
    if (!button || button.dataset.activity === state.activity) return;
    state.activity = button.dataset.activity;
    refresh();
  });

  $("needs").addEventListener("click", (event) => {
    const button = event.target.closest("[data-need]");
    if (!button) return;
    const need = button.dataset.need;
    state.needs[need] = !state.needs[need];
    refresh();
  });

  // ---------- data ----------

  async function getAssessment(signal) {
    if (window.NM.isDemo) {
      demoData = demoData || (await window.NM.loadDemo());
      return demoAssess(demoData);
    }
    const activity = state.activity;
    const options = { cache: "no-store", signal: signal };
    let recommendation;
    try {
      recommendation = await window.NM.fetchJSON("/recommendations?activity=" + encodeURIComponent(activity) + "&comparison=true", options);
    } catch (error) {
      // 422: the API has no scoring rules for this activity yet.
      if (error.status === 422) return { activity: activity, generated_at: new Date().toISOString(), unavailable: true };
      throw error;
    }
    const stations = new Set(recommendation.assessments.filter((a) => !a.simulated).map((a) => a.station_id));
    const summaries = {};
    await Promise.all(
      Array.from(stations, async (station) => {
        try {
          summaries[station] = await window.NM.fetchJSON("/stations/" + encodeURIComponent(station) + "/checkins/summary", options);
        } catch (_) {
          summaries[station] = null; // NFC totals are optional; never block the ranking.
        }
      })
    );
    return liveAssess(recommendation, summaries);
  }

  // Maps the API's PlaceAssessments into the shape the page renders. Access is unknown in the
  // API, so any must-have that is switched on puts the place under "Not known yet".
  function liveAssess(rec, summaries) {
    const ranked = [];
    const unknown = [];
    const wanted = Object.keys(state.needs).filter((need) => state.needs[need]);
    const ordered = rec.assessments.slice();
    const winner = ordered.findIndex((a) => a.place_id === rec.recommended_place_id);
    if (winner > 0) ordered.unshift(ordered.splice(winner, 1)[0]);
    for (const a of ordered) {
      if (wanted.length) {
        unknown.push({ place_id: a.place_id, name: a.name, simulated: a.simulated, unknown: wanted });
        continue;
      }
      ranked.push({
        place_id: a.place_id,
        station_id: a.station_id,
        name: a.name,
        simulated: a.simulated,
        score: a.score,
        score_kind: "score",
        status: a.status,
        recommended: a.place_id === rec.recommended_place_id,
        reasons: a.reasons || [],
        facilities: { tables: null, benches: null },
        checkins: summaries[a.station_id] || null,
        measurements: Object.entries(a.factors || {}).map(([metric, factor]) => {
          const o = factor.observation || {};
          return {
            station_id: a.station_id,
            metric: metric,
            value: o.value === undefined ? null : o.value,
            unit: o.unit || null,
            ts: o.ts || null,
            quality: factor.status === "used" ? o.quality : factor.status,
            lastKnown: factor.last_known,
          };
        }),
      });
    }
    return {
      activity: rec.activity,
      generated_at: new Date().toISOString(),
      recommended_place_id: rec.recommended_place_id,
      limitations: rec.limitations || [],
      ranked: ranked,
      unknown: unknown,
      excluded: [],
    };
  }

  // Demo only: applies must-haves, then ranks by the fixture's demo scores.
  function demoAssess(data) {
    const now = Date.now();
    const activity = state.activity;
    const ranked = [];
    const unknown = [];
    const excluded = [];
    for (const place of data.places) {
      const missing = [];
      const notKnown = [];
      for (const [need, on] of Object.entries(state.needs)) {
        if (!on) continue;
        const value = place.access[need];
        if (value === null || value === undefined) notKnown.push(need);
        else if (!value) missing.push(need);
      }
      const base = { place_id: place.place_id, name: place.name, example: place.example };
      if (missing.length) excluded.push(Object.assign(base, { missing: missing }));
      else if (notKnown.length) unknown.push(Object.assign(base, { unknown: notKnown }));
      else ranked.push(place);
    }
    ranked.sort((a, b) => (b.scores[activity] ?? -1) - (a.scores[activity] ?? -1));
    return {
      activity: activity,
      generated_at: new Date(now).toISOString(),
      ranked: ranked.map((place) => ({
        place_id: place.place_id,
        name: place.name,
        example: place.example,
        surface: place.surface,
        score: place.scores[activity] ?? null,
        score_kind: "demo",
        reasons: place.reasons[activity] || [],
        facilities: { tables: place.access.tables, benches: place.access.benches },
        measurements: place.measurements.map((m) => ({
          station_id: place.place_id,
          metric: m.metric,
          value: m.value,
          unit: m.unit,
          ts: new Date(now - m.age_s * 1000).toISOString(),
          quality: m.quality,
        })),
      })),
      unknown: unknown,
      excluded: excluded,
    };
  }

  // ---------- formatting ----------

  function valueOf(m) {
    return m && m.value !== null && m.value !== undefined && m.quality !== "missing" ? Number(m.value) : null;
  }

  function observationTime(timestamp) {
    if (!timestamp) return NaN;
    // Historical records without a timezone are stored in UTC.
    return Date.parse(/(?:Z|[+-]\d{2}:\d{2})$/i.test(timestamp) ? timestamp : timestamp + "Z");
  }

  function readingAge(timestamp, now) {
    const observedAt = observationTime(timestamp);
    if (!Number.isFinite(observedAt)) return "Age unknown";
    if (observedAt > now) return "Timestamp in future";
    const minutes = Math.floor((now - observedAt) / 60000);
    return minutes === 0 ? "<1 min ago" : minutes.toLocaleString() + " min ago";
  }

  function tiles(measurements, checkins) {
    const by = {};
    for (const m of measurements || []) by[m.metric] = m;
    const occ = valueOf(by.occupancy);
    const noise = valueOf(by.noise);
    const light = valueOf(by.light);
    const temp = valueOf(by.temperature);
    const hum = valueOf(by.humidity);
    const now = Date.now();
    return [
      { metric: "occupancy", label: "People (est.)", short: "people", value: occ === null ? null : String(Math.round(occ)), sub: peopleSub(checkins) },
      { metric: "noise", label: "Noise (relative)", short: "noise", value: noise === null ? null : String(Math.round(noise)), sub: rawSub(by.noise, "Raw level · uncalibrated") },
      {
        metric: "light",
        label: by.light && by.light.unit === "lx" ? "Light" : "Light (relative)",
        short: "light",
        value: light === null ? null : Math.round(light).toLocaleString() + (by.light.unit === "lx" ? " lx" : ""),
        sub: rawSub(by.light, by.light && by.light.unit === "lx" ? "Approximate" : "Raw sensor level · not lux"),
      },
      {
        metric: "temperature",
        label: "Temperature",
        short: "temp",
        value: temp === null ? null : temp.toFixed(1) + " °C",
      },
      {
        metric: "humidity",
        label: "Humidity",
        short: "humidity",
        value: hum === null ? null : Math.round(hum) + "%",
      },
    ].map((tile) => ({
      ...tile,
      age: tile.value === null ? null : readingAge(by[tile.metric]?.ts, now),
    }));
  }

  // How many of the people the entrance counted inside registered an activity (NFC tap followed
  // by an entrance crossing). Part of the estimate, never added to it.
  function peopleSub(checkins) {
    const n = checkins ? checkins.with_activity_inside || 0 : 0;
    return n ? "Estimate · " + n + " told us their activity" : "Estimate · one entrance";
  }

  // Raw ADC readings (0–4095) are relative levels: say so, and flag readings that were not used.
  function rawSub(m, text) {
    if (m && m.lastKnown) return text + " · last known";
    if (m && m.quality && !["ok", "simulated", "experimental", "missing"].includes(m.quality)) {
      return (QUALITY_WORDS[m.quality] || m.quality.replace(/_/g, " ")) + " · not used";
    }
    return text;
  }

  function latestTime(measurements) {
    let latest = null;
    for (const m of measurements || []) {
      if (!m.ts) continue;
      const t = new Date(observationTime(m.ts));
      if (!isNaN(t) && (!latest || t > latest)) latest = t;
    }
    return latest;
  }

  function placeTag(place) {
    return el("span", {
      class: place.example || place.simulated ? "badge badge-example" : "badge badge-accent",
      text: placeTagText(place),
    });
  }

  function placeTagText(place) {
    if (place.simulated) return "Station " + place.place_id + " · Simulated";
    return place.example ? "Example place" : "Station " + place.place_id;
  }

  function facilityText(f) {
    const part = (value, yes, no, unknownText) => (value === true ? yes : value === false ? no : unknownText);
    const facilities = f || {};
    return (
      part(facilities.tables, "Tables recorded", "No tables recorded", "Tables not surveyed") +
      ", " +
      part(facilities.benches, "benches recorded", "no benches recorded", "benches not surveyed") +
      ". Availability not known."
    );
  }

  function scoreText(place) {
    return place.score === null || place.score === undefined ? "—" : String(Math.round(place.score));
  }

  function scoreCaption(place) {
    if (place.status === "insufficient_data") return "not enough data";
    if (place.score === null || place.score === undefined) return "not scored";
    return place.score_kind === "demo" ? "demo score" : "score";
  }

  // ---------- rendering ----------

  function renderCard(place, index) {
    const measurements = place.measurements || [];
    const lastKnown = measurements.some((m) => m.lastKnown);
    const stale = measurements.some((m) => m.quality === "stale");
    const latest = latestTime(measurements);
    const qualities = Array.from(new Set(measurements.map((m) => m.quality).filter((q) => q && q !== "ok")));

    const bar = el("span");
    const score = Number(place.score);
    bar.style.width = isFinite(score) ? Math.max(0, Math.min(100, score)) + "%" : "0%";

    const metricGrid = el(
      "div",
      { class: "metrics" },
      tiles(measurements, place.checkins).map((t) =>
        el(
          "div",
          { class: t.value === null ? "metric flag" : "metric" },
          el("span", { class: "metric-label", text: t.label }),
          el("span", { class: "metric-value", text: t.value === null ? "No reading" : t.value }),
          t.age ? el("span", { class: "reading-age", text: t.age }) : null,
          t.sub || t.value === null
            ? el("span", { class: "metric-sub", text: t.value === null ? "Missing from InfluxDB" : t.sub })
            : null
        )
      )
    );

    const reasons = place.reasons || [];
    const foot = latest
      ? "InfluxDB · " + (place.station_id || place.place_id) + " · latest reading " + window.NM.clock(latest) + " (" + window.NM.ago(latest) + ") · " +
        (qualities.map((q) => QUALITY_WORDS[q] || q).join(", ") || "ok")
      : "No readings in InfluxDB yet";

    return el(
      "article",
      { class: "card" },
      el(
        "div",
        { class: "card-head" },
        el("span", { class: index === 0 ? "rank first" : "rank", text: String(index + 1) }),
        el(
          "div",
          { class: "card-title" },
          el("h3", { text: place.name }),
          el("div", { class: "meta" }, place.surface ? el("span", { text: place.surface }) : null, placeTag(place))
        ),
        el(
          "div",
          { class: "score" },
          el("div", { class: "score-num", text: scoreText(place) }),
          el("div", { class: "score-cap", text: scoreCaption(place) })
        )
      ),
      el("div", { class: "bar", "aria-hidden": "true" }, bar),
      lastKnown
        ? el("div", { class: "notice" }, "Last-known readings may differ from current conditions.")
        : stale && latest
        ? el("div", { class: "notice" }, "Some readings are stale (latest " + window.NM.ago(latest) + "). They may not reflect conditions now.")
        : null,
      metricGrid,
      reasons.length
        ? el(
            "div",
            { class: "why" },
            el("span", { class: "why-h", text: "Why this rank" }),
            el("ul", null, reasons.map((r) => el("li", { text: r })))
          )
        : null,
      el(
        "div",
        { class: "card-foot" },
        el("span", { text: facilityText(place.facilities) }),
        place.checkins ? el("span", { text: checkinText(place.checkins) }) : null,
        place.checkins && place.checkins.with_activity_inside ? el("span", { text: insideText(place.checkins) }) : null,
        el("span", { text: foot })
      )
    );
  }

  // Voluntary NFC totals, kept apart from the people estimate. No identities, only counts.
  function checkinText(c) {
    return (
      "NFC check-ins (voluntary, not the people estimate): " +
      c.checked_in_now + " here now · " +
      c.people + (c.people === 1 ? " person" : " people") + " in the last " + c.window_hours + " h"
    );
  }

  function insideText(c) {
    const parts = Object.entries(c.with_activity_by_activity || {})
      .sort((a, b) => b[1] - a[1])
      .map(([id, n]) => n + " " + ((ACTIVITIES[id] || {}).title || id));
    return "Doing now, among the people counted inside (NFC tap matched to the entrance count): " + parts.join(", ");
  }

  function renderTop(place, activityTitle) {
    const top = $("top");
    if (!place) {
      top.hidden = true;
      top.replaceChildren();
      return;
    }
    const summaryTiles = tiles(place.measurements, place.checkins);
    top.replaceChildren(
      el(
        "div",
        { class: "top-row" },
        el("span", { class: "top-label", text: (place.simulated ? "Highest score for " : "Top pick for ") + activityTitle }),
        el("span", { class: "top-score", text: scoreText(place) + " " + scoreCaption(place) })
      ),
      el(
        "div",
        null,
        el("p", { class: "top-name", text: place.name }),
        el("span", { class: "top-sub", text: [place.surface, placeTagText(place)].filter(Boolean).join(" · ") })
      ),
      el(
        "div",
        { class: "top-metrics" },
        summaryTiles.map((tile) => el(
          "div",
          null,
          el("b", { text: tile.value === null ? "—" : tile.value }),
          el("span", { text: tile.short })
        ))
      )
    );
    top.hidden = false;
  }

  function renderMini(listId, sectionId, items, kind) {
    const list = $(listId);
    list.replaceChildren(
      ...items.map((item) => {
        const words = (kind === "unknown" ? item.unknown : item.missing) || [];
        const phrase = words.map((w) => NEED_WORDS[w] || w).join(", ");
        const why = kind === "unknown" ? "Not surveyed yet: " + phrase + ". Check before you go." : "Not recorded: " + phrase + ".";
        return el(
          "div",
          { class: "mini " + kind },
          el("strong", { text: item.name + " · " + placeTagText(item) }),
          el("span", { text: why })
        );
      })
    );
    $(sectionId).hidden = items.length === 0;
  }

  function render(data) {
    const activity = ACTIVITIES[data.activity] || { title: data.activity };
    const ranked = data.ranked || [];

    if (data.unavailable) {
      $("results-h").textContent = "Places for " + activity.title;
      $("updated").textContent = "";
      renderTop(null);
      $("ranked").replaceChildren(
        el("div", {
          class: "empty",
          text: "Recommendations for " + activity.title + " are not available yet. The scoring rules for this activity are still being defined. Try quiet study or socialising.",
        })
      );
      renderMini("unknown", "unknown-section", [], "unknown");
      renderMini("excluded", "excluded-section", [], "excluded");
      hasRendered = true;
      return;
    }

    $("results-h").textContent = ranked.length + (ranked.length === 1 ? " place" : " places") + " for " + activity.title;
    const generated = data.generated_at ? new Date(data.generated_at) : null;
    $("updated").textContent = generated && !isNaN(generated) ? "Updated " + window.NM.clock(generated) : "";

    const top = "recommended_place_id" in data ? ranked.find((p) => p.recommended) : ranked[0];
    renderTop(top, activity.title);
    if ("recommended_place_id" in data && ranked.length && !top) {
      setStatus("No place has enough usable readings to score for " + activity.title + " yet.");
    }
    $("ranked").replaceChildren(
      ...(ranked.length
        ? ranked.map(renderCard)
        : [el("div", { class: "empty", text: "No place meets every must-have you picked. Check the places with unknown information below, or change your must-haves." })])
    );
    renderMini("unknown", "unknown-section", data.unknown || [], "unknown");
    renderMini("excluded", "excluded-section", data.excluded || [], "excluded");
    hasRendered = true;
  }

  function setStatus(text) {
    const status = $("status");
    status.className = "status";
    status.textContent = text;
  }

  function showError(error) {
    const status = $("status");
    status.className = "status error";
    status.replaceChildren(
      "Couldn't load recommendations from the NatureMatch API (" + error.message + "). ",
      window.NM.isDemo ? "" : el("a", { href: "?demo=1", text: "View simulated demo data" })
    );
    // Don't leave old results on screen as if they were current.
    $("ranked").replaceChildren();
    $("results-h").textContent = "Places";
    $("updated").textContent = "";
    renderTop(null);
    $("unknown-section").hidden = true;
    $("excluded-section").hidden = true;
    hasRendered = false;
  }

  async function refresh() {
    syncControls();
    clearTimeout(timer);
    const seq = ++requestSeq;
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    if (!hasRendered) setStatus("Loading recommendations…");
    try {
      const data = await getAssessment(controller.signal);
      if (seq !== requestSeq) return;
      setStatus("");
      render(data);
    } catch (error) {
      if (seq !== requestSeq) return;
      showError(error);
    } finally {
      clearTimeout(deadline);
    }
    if (!window.NM.isDemo && !document.hidden) timer = setTimeout(refresh, REFRESH_MS);
  }

  document.addEventListener("visibilitychange", () => {
    if (window.NM.isDemo) return;
    if (document.hidden) clearTimeout(timer);
    else refresh();
  });

  if (window.NM.isDemo) $("mode-badge").hidden = false;
  refresh();
})();
