/* ==========================================================================
   NutriPlan AI - frontend
   --------------------------------------------------------------------------
   * All server data is rendered through textContent / DOM nodes. There is no
     innerHTML assignment anywhere that touches API or user data, so nothing
     coming back from the API can inject markup.
   * No secrets live here. The Anthropic key stays server-side; the browser
     only ever learns whether AI is connected via /api/ai-status.
   * Progress entries are stored in this browser's localStorage and are never
     sent to the server.
   ========================================================================== */

(function () {
  "use strict";

  /* ---------------------------------------------------------------------
     Configuration
     --------------------------------------------------------------------- */

  // Resolution order:
  //   1. ?api=<url> in the query string (handy when testing a remote backend)
  //   2. window.NUTRIPLAN_API_BASE (set it before this script if you deploy the
  //      frontend separately from the API)
  //   3. the origin serving this page - the normal case, since Flask serves it
  //   4. localhost fallback for opening index.html straight off disk
  function resolveApiBase() {
    try {
      var override = new URLSearchParams(window.location.search).get("api");
      if (override) return override.replace(/\/+$/, "");
    } catch (e) { /* URLSearchParams unavailable - ignore */ }

    if (typeof window.NUTRIPLAN_API_BASE === "string" && window.NUTRIPLAN_API_BASE) {
      return window.NUTRIPLAN_API_BASE.replace(/\/+$/, "");
    }
    if (window.location.protocol === "http:" || window.location.protocol === "https:") {
      return window.location.origin;
    }
    return "http://127.0.0.1:8000";
  }

  var API_BASE = resolveApiBase();
  var STORAGE = {
    profile: "nutriplan.profile.v1",
    progress: "nutriplan.progress.v1",
    grocery: "nutriplan.grocery.v1",
    theme: "nutriplan.theme.v1"
  };

  /* ---------------------------------------------------------------------
     Tiny DOM helpers
     --------------------------------------------------------------------- */

  var $ = function (id) { return document.getElementById(id); };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
    return node;
  }

  function show(node, visible) {
    if (node) node.hidden = !visible;
  }

  // Not every embedding (webviews, jsdom, older browsers) implements this.
  function scrollTo(node, block) {
    if (node && typeof node.scrollIntoView === "function") {
      node.scrollIntoView({ behavior: "smooth", block: block || "center" });
    }
  }

  function setLoading(button, loading) {
    if (!button) return;
    button.classList.toggle("is-loading", !!loading);
    button.disabled = !!loading;
  }

  function num(value, fallback) {
    var parsed = Number(value);
    return isFinite(parsed) ? parsed : (fallback === undefined ? 0 : fallback);
  }

  function round(value, digits) {
    var f = Math.pow(10, digits || 0);
    return Math.round(num(value) * f) / f;
  }

  function titleCase(text) {
    return String(text || "")
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, function (c) { return c.toUpperCase(); });
  }

  function storageGet(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }

  function storageSet(key, value) {
    try { window.localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* quota / private mode */ }
  }

  /* ---------------------------------------------------------------------
     Toasts
     --------------------------------------------------------------------- */

  function toast(message, kind, ms) {
    var stack = $("toast-stack");
    if (!stack) return;
    var node = el("div", "toast toast-" + (kind || "info"), message);
    stack.appendChild(node);
    window.setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
    }, ms || 4200);
  }

  /* ---------------------------------------------------------------------
     API client
     --------------------------------------------------------------------- */

  function ApiError(message, status, fields, code) {
    this.name = "ApiError";
    this.message = message;
    this.status = status || 0;
    this.fields = fields || null;
    this.code = code || "unknown";
  }
  ApiError.prototype = Object.create(Error.prototype);

  function request(path, options) {
    options = options || {};
    var controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timer = controller
      ? window.setTimeout(function () { controller.abort(); }, options.timeout || 45000)
      : null;

    var init = {
      method: options.method || "GET",
      headers: { "Accept": "application/json" }
    };
    if (controller) init.signal = controller.signal;
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }

    return fetch(API_BASE + path, init)
      .then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          if (text) {
            try { data = JSON.parse(text); } catch (e) { data = null; }
          }
          if (!response.ok || !data || data.ok !== true) {
            var err = (data && data.error) || {};
            throw new ApiError(
              err.message || ("Request failed (" + response.status + ")."),
              response.status, err.fields || null, err.code || "http_error");
          }
          return data;
        });
      })
      .catch(function (error) {
        if (error instanceof ApiError) throw error;
        if (error && error.name === "AbortError") {
          throw new ApiError("The request timed out. Please try again.", 0, null, "timeout");
        }
        throw new ApiError(
          "Cannot reach the server at " + API_BASE +
          ". Start it with `python run.py` and reload this page.",
          0, null, "network");
      })
      .then(function (data) {
        if (timer) window.clearTimeout(timer);
        return data;
      }, function (error) {
        if (timer) window.clearTimeout(timer);
        throw error;
      });
  }

  var api = {
    meta: function () { return request("/api/meta"); },
    aiStatus: function () { return request("/api/ai-status"); },
    plan: function (body) { return request("/api/plan", { method: "POST", body: body, timeout: 60000 }); },
    day: function (body) { return request("/api/plan/day", { method: "POST", body: body }); },
    meal: function (body) { return request("/api/plan/meal", { method: "POST", body: body }); },
    grocery: function (body) { return request("/api/grocery-list", { method: "POST", body: body }); },
    chat: function (body) { return request("/api/chat", { method: "POST", body: body, timeout: 60000 }); }
  };

  /* ---------------------------------------------------------------------
     Application state
     --------------------------------------------------------------------- */

  var state = {
    meta: null,
    ai: null,
    profile: null,
    nutrition: null,
    plan: null,
    grocery: null,
    explanation: null,
    activeDay: 0,
    chatHistory: [],
    groceryChecked: storageGet(STORAGE.grocery, {}),
    progress: storageGet(STORAGE.progress, [])
  };

  /* =====================================================================
     Theme
     ===================================================================== */

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    storageSet(STORAGE.theme, theme);
  }

  function initTheme() {
    var saved = storageGet(STORAGE.theme, null);
    var prefersDark = window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    applyTheme(saved || (prefersDark ? "dark" : "light"));

    $("theme-toggle").addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark"
        ? "light" : "dark";
      applyTheme(next);
    });
  }

  /* =====================================================================
     Form: build options from /api/meta
     ===================================================================== */

  var DIET_LABELS = {
    vegan: "Vegan",
    vegetarian: "Vegetarian",
    eggitarian: "Eggitarian (veg + eggs)",
    nonveg: "Non-vegetarian"
  };

  var ALLERGEN_LABELS = {
    dairy: "Dairy", gluten: "Gluten / wheat", nuts: "Tree nuts",
    peanut: "Peanuts", soy: "Soy", egg: "Egg", fish: "Fish",
    shellfish: "Shellfish", sesame: "Sesame"
  };

  var BUDGET_LABELS = {
    low: "Low - everyday staples",
    medium: "Medium - balanced",
    high: "High - no restriction"
  };

  function fillSelect(select, options) {
    clear(select);
    options.forEach(function (option) {
      var node = el("option", null, option.label);
      node.value = option.value;
      if (option.selected) node.selected = true;
      select.appendChild(node);
    });
  }

  function buildFormOptions(meta) {
    fillSelect($("activity_level"), meta.activity_levels.map(function (a) {
      return { value: a.value, label: a.label, selected: a.value === "moderate" };
    }));

    fillSelect($("diet"), meta.diets.map(function (d) {
      return { value: d, label: DIET_LABELS[d] || titleCase(d),
               selected: d === "vegetarian" };
    }));

    fillSelect($("cuisine"), meta.cuisines.map(function (c) {
      return { value: c, label: c === "any" ? "No preference" : titleCase(c) };
    }));

    fillSelect($("meals_per_day"), meta.meals_per_day.map(function (n) {
      return { value: String(n), label: n + " meals a day", selected: n === 4 };
    }));

    fillSelect($("budget"), meta.budgets.map(function (b) {
      return { value: b, label: BUDGET_LABELS[b] || titleCase(b),
               selected: b === "medium" };
    }));

    var box = clear($("allergies"));
    meta.allergens.forEach(function (allergen) {
      var label = el("label", "check");
      var input = document.createElement("input");
      input.type = "checkbox";
      input.value = allergen;
      input.name = "allergies";
      label.appendChild(input);
      label.appendChild(el("span", null, ALLERGEN_LABELS[allergen] || titleCase(allergen)));
      box.appendChild(label);
    });

    if (meta.disclaimer) $("disclaimer").textContent = meta.disclaimer;
    $("footer-meta").textContent =
      meta.food_count + " foods in the nutrition database · targets from the " +
      "Mifflin–St Jeor equation · API: " + API_BASE;
  }

  function renderAiBadge(ai) {
    state.ai = ai;
    var badge = $("ai-badge");
    var text = $("ai-badge-text");

    // Three honest states: connected, configured-but-failing, not configured.
    var label;
    if (ai.mode === "claude" && ai.connected) {
      label = "Claude connected" + (ai.model ? " · " + ai.model : "");
    } else if (ai.mode === "degraded") {
      label = "Claude unavailable · local mode";
    } else {
      label = "Local mode";
    }
    badge.className = "badge " + (ai.connected ? "badge-live" : "badge-local");
    text.textContent = label;
    badge.title = ai.detail || "";

    var note = $("assistant-mode-note");
    if (note) {
      if (ai.connected) {
        note.textContent = "Powered by Claude, working inside your diet and " +
          "allergy settings.";
      } else if (ai.mode === "degraded") {
        note.textContent = ai.detail;
      } else {
        note.textContent = "Claude is not connected, so the assistant answers " +
          "from the local nutrition database: substitutions, targets, " +
          "high-protein and budget options.";
      }
    }
  }

  /* =====================================================================
     Reading & validating the form
     ===================================================================== */

  var FIELD_IDS = ["age", "gender", "height_cm", "weight_kg", "target_weight_kg",
                   "activity_level", "diet", "cuisine", "meals_per_day", "budget"];

  function clearFieldErrors() {
    FIELD_IDS.forEach(function (id) {
      var errorNode = $(id + "-error");
      if (errorNode) errorNode.textContent = "";
      var input = $(id);
      if (input) input.removeAttribute("aria-invalid");
    });
    show($("form-error"), false);
  }

  function showFieldErrors(fields, fallbackMessage) {
    var firstInvalid = null;
    var unmatched = [];

    Object.keys(fields || {}).forEach(function (key) {
      var errorNode = $(key + "-error");
      var input = $(key);
      if (errorNode && input) {
        errorNode.textContent = fields[key];
        input.setAttribute("aria-invalid", "true");
        if (!firstInvalid) firstInvalid = input;
      } else {
        unmatched.push(fields[key]);
      }
    });

    var banner = $("form-error");
    var message = unmatched.length ? unmatched.join(" ") : fallbackMessage;
    if (message) {
      banner.textContent = message;
      show(banner, true);
    }
    if (firstInvalid) {
      firstInvalid.focus();
      scrollTo(firstInvalid);
    } else if (message) {
      scrollTo(banner);
    }
  }

  function readForm() {
    var checked = [];
    Array.prototype.forEach.call(
      document.querySelectorAll("#allergies input:checked"),
      function (input) { checked.push(input.value); });

    var goalInput = document.querySelector("input[name='goal']:checked");
    var target = $("target_weight_kg").value.trim();

    return {
      age: $("age").value.trim(),
      gender: $("gender").value,
      height_cm: $("height_cm").value.trim(),
      weight_kg: $("weight_kg").value.trim(),
      target_weight_kg: target === "" ? null : target,
      activity_level: $("activity_level").value,
      goal: goalInput ? goalInput.value : "maintain",
      diet: $("diet").value,
      cuisine: $("cuisine").value,
      meals_per_day: $("meals_per_day").value,
      budget: $("budget").value,
      allergies: checked,
      avoid_foods: $("avoid_foods").value,
      dislikes: $("dislikes").value,
      notes: $("notes").value
    };
  }

  // Client-side pre-check. The server validates authoritatively; this just
  // saves a round trip and points at the offending field immediately.
  function validateLocally(form) {
    var errors = {};
    var limits = (state.meta && state.meta.limits) || {};

    function checkRange(key, label) {
      var value = form[key];
      if (value === null || value === "") {
        if (key !== "target_weight_kg") errors[key] = label + " is required.";
        return;
      }
      var parsed = Number(value);
      if (!isFinite(parsed)) { errors[key] = label + " must be a number."; return; }
      var range = limits[key];
      if (range && (parsed < range[0] || parsed > range[1])) {
        errors[key] = label + " must be between " + range[0] + " and " + range[1] + ".";
      }
    }

    checkRange("age", "Age");
    checkRange("height_cm", "Height");
    checkRange("weight_kg", "Weight");
    checkRange("target_weight_kg", "Target weight");
    if (!form.gender) errors.gender = "Please choose an option.";

    return errors;
  }

  /* =====================================================================
     Rendering: summary, notices, visualisations
     ===================================================================== */

  function renderNotices(notices) {
    var box = clear($("notices"));
    (notices || []).forEach(function (notice) {
      var node = el("div", "notice notice-" + notice.level);
      var icon = { info: "i", caution: "!", warning: "!" }[notice.level] || "i";
      node.appendChild(el("span", "notice-icon", icon));
      node.appendChild(el("span", null, notice.message));
      box.appendChild(node);
    });
  }

  function statCard(label, value, unit, sub) {
    var card = el("div", "stat");
    card.appendChild(el("div", "stat-label", label));
    var valueNode = el("div", "stat-value", value);
    if (unit) valueNode.appendChild(el("span", null, " " + unit));
    card.appendChild(valueNode);
    if (sub) card.appendChild(el("div", "stat-sub", sub));
    return card;
  }

  function renderSummary(calc) {
    var row = clear($("stat-row"));
    var macros = calc.macros;

    row.appendChild(statCard("Daily target", calc.daily_calories, "kcal",
      (calc.calorie_target.adjustment >= 0 ? "+" : "") +
      calc.calorie_target.adjustment + " kcal vs maintenance"));
    row.appendChild(statCard("Maintenance (TDEE)", calc.tdee, "kcal",
      "BMR " + calc.bmr + " × " + calc.activity_factor));
    row.appendChild(statCard("Protein", macros.protein.grams, "g",
      macros.protein.percent + "% of calories"));
    row.appendChild(statCard("BMI", calc.bmi, "",
      titleCase(calc.bmi_category) + " · healthy " +
      calc.ideal_weight_range.min + "–" + calc.ideal_weight_range.max + " kg"));
    row.appendChild(statCard("Water", (calc.water_ml / 1000).toFixed(1), "L",
      "Daily guide"));

    if (calc.timeline) {
      row.appendChild(statCard("Estimated time", calc.timeline.estimated_weeks, "wks",
        Math.abs(calc.timeline.kg_to_change) + " kg at ~" +
        calc.timeline.kg_per_week + " kg/week"));
    }

    renderCalorieViz(calc);
    renderMacroViz(calc.macros, calc.daily_calories);
  }

  function renderCalorieViz(calc) {
    var box = clear($("calorie-viz"));
    var tdee = num(calc.tdee, 1);
    var target = num(calc.daily_calories);
    var span = Math.max(tdee, target) || 1;

    var bar = el("div", "cal-bar");
    var basePct = Math.max(0, Math.min(100, (Math.min(target, tdee) / span) * 100));
    var base = el("div", "cal-seg cal-seg-base", Math.min(target, tdee) + " kcal");
    base.style.width = basePct + "%";
    bar.appendChild(base);

    if (target > tdee) {
      var surplus = el("div", "cal-seg cal-seg-plus", "+" + (target - tdee));
      surplus.style.width = (100 - basePct) + "%";
      bar.appendChild(surplus);
    } else if (target < tdee) {
      var deficit = el("div", "cal-seg cal-seg-minus", "−" + (tdee - target));
      deficit.style.width = (100 - basePct) + "%";
      bar.appendChild(deficit);
    }
    box.appendChild(bar);

    var legend = el("div", "cal-legend");
    [["Resting (BMR)", calc.bmr + " kcal"],
     ["Maintenance", calc.tdee + " kcal"],
     ["Your target", calc.daily_calories + " kcal"]].forEach(function (pair) {
      var item = el("span", null, pair[0] + " ");
      item.appendChild(el("b", null, pair[1]));
      legend.appendChild(item);
    });
    box.appendChild(legend);

    if (calc.calorie_target.clamped) {
      box.appendChild(el("p", "hint",
        "Adjusted from " + calc.calorie_target.raw +
        " kcal to stay inside safe limits."));
    }
  }

  function renderMacroViz(macros, calories) {
    var box = clear($("macro-viz"));
    var order = [
      { key: "protein", label: "Protein", colour: "var(--protein)" },
      { key: "carbs", label: "Carbs", colour: "var(--carbs)" },
      { key: "fat", label: "Fat", colour: "var(--fat)" }
    ];

    var svgNs = "http://www.w3.org/2000/svg";
    var wrap = el("div", "donut");
    var svg = document.createElementNS(svgNs, "svg");
    svg.setAttribute("viewBox", "0 0 42 42");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label",
      order.map(function (o) {
        return macros[o.key].grams + " g " + o.label;
      }).join(", "));

    var radius = 15.9155, circumference = 2 * Math.PI * radius;
    var offset = 25; // start at 12 o'clock

    var track = document.createElementNS(svgNs, "circle");
    track.setAttribute("cx", "21"); track.setAttribute("cy", "21");
    track.setAttribute("r", String(radius));
    track.setAttribute("fill", "none");
    track.setAttribute("stroke", "var(--surface-3)");
    track.setAttribute("stroke-width", "5");
    svg.appendChild(track);

    var cumulative = 0;
    order.forEach(function (item) {
      var pct = num(macros[item.key].percent);
      var arc = document.createElementNS(svgNs, "circle");
      arc.setAttribute("cx", "21"); arc.setAttribute("cy", "21");
      arc.setAttribute("r", String(radius));
      arc.setAttribute("fill", "none");
      arc.setAttribute("stroke", item.colour);
      arc.setAttribute("stroke-width", "5");
      arc.setAttribute("stroke-dasharray",
        (pct / 100 * circumference) + " " + circumference);
      arc.setAttribute("stroke-dashoffset",
        String(circumference * (1 - cumulative / 100) + (offset / 100) * circumference));
      arc.setAttribute("transform", "rotate(-90 21 21)");
      svg.appendChild(arc);
      cumulative += pct;
    });

    wrap.appendChild(svg);
    var center = el("div", "donut-center");
    center.appendChild(el("strong", null, calories));
    center.appendChild(el("small", null, "kcal/day"));
    wrap.appendChild(center);
    box.appendChild(wrap);

    var legend = el("div", "macro-legend");
    order.forEach(function (item) {
      var macro = macros[item.key];
      var row = el("div", "macro-item");
      var swatch = el("span", "macro-swatch");
      swatch.style.background = item.colour;
      row.appendChild(swatch);
      row.appendChild(el("span", "macro-name", item.label));
      row.appendChild(el("b", null, macro.grams + " g"));
      row.appendChild(el("span", "macro-pct", macro.percent + "%"));
      legend.appendChild(row);
    });
    box.appendChild(legend);
  }

  function renderExplanation(explanation) {
    var panel = $("ai-explain");
    if (!explanation || !explanation.text) { show(panel, false); return; }
    show(panel, true);

    var mode = $("explain-mode");
    mode.className = "badge badge-sm " +
      (explanation.mode === "claude" ? "badge-live" : "badge-local");
    mode.textContent = explanation.mode === "claude"
      ? "Written by Claude" : "Generated locally";

    var body = clear($("ai-explain-body"));
    String(explanation.text).split(/\n{2,}/).forEach(function (paragraph) {
      if (paragraph.trim()) body.appendChild(el("p", null, paragraph.trim()));
    });
  }

  /* =====================================================================
     Rendering: 7-day plan
     ===================================================================== */

  function renderDayNav() {
    var nav = clear($("day-nav"));
    state.plan.days.forEach(function (day, index) {
      var pill = el("button", "day-pill" + (index === state.activeDay ? " is-active" : ""));
      pill.type = "button";
      pill.setAttribute("role", "tab");
      pill.setAttribute("aria-selected", index === state.activeDay ? "true" : "false");
      pill.appendChild(el("strong", null, day.day_name.slice(0, 3)));
      pill.appendChild(el("small", null, day.totals.calories + " kcal"));
      pill.addEventListener("click", function () {
        state.activeDay = index;
        renderDayNav();
        renderDay();
      });
      nav.appendChild(pill);
    });
  }

  function accuracyChip(day) {
    var percent = day.accuracy.calorie_percent;
    var good = percent >= 93 && percent <= 107;
    var chip = el("span", "chip " + (good ? "chip-good" : "chip-warn"));
    chip.appendChild(document.createTextNode(percent + "% of target"));
    chip.title = (day.accuracy.calorie_diff >= 0 ? "+" : "") +
      day.accuracy.calorie_diff + " kcal vs the " + day.calorie_target +
      " kcal target";
    return chip;
  }

  function macroChip(label, value, target, unit) {
    var chip = el("span", "chip");
    chip.appendChild(document.createTextNode(label + " "));
    chip.appendChild(el("b", null, round(value, 0) + unit));
    if (target) chip.appendChild(document.createTextNode(" / " + target + unit));
    return chip;
  }

  function renderDay() {
    var container = clear($("day-container"));
    var day = state.plan.days[state.activeDay];
    if (!day) return;

    var head = el("div", "day-head");
    var title = el("div", "day-title");
    title.appendChild(el("h3", null, day.day_name));
    title.appendChild(el("p", null,
      day.date + " · target " + day.calorie_target + " kcal"));
    head.appendChild(title);

    var actions = el("div", "panel-head-actions");
    var regenDay = el("button", "btn btn-secondary btn-sm");
    regenDay.type = "button";
    regenDay.appendChild(el("span", "btn-label", "Regenerate this day"));
    regenDay.appendChild(el("span", "spinner"));
    regenDay.addEventListener("click", function () { regenerateDay(regenDay); });
    actions.appendChild(regenDay);
    head.appendChild(actions);
    container.appendChild(head);

    var totals = el("div", "day-totals");
    var calChip = el("span", "chip");
    calChip.appendChild(el("b", null, day.totals.calories + " kcal"));
    totals.appendChild(calChip);
    totals.appendChild(accuracyChip(day));
    totals.appendChild(macroChip("Protein", day.totals.protein, day.macro_target.protein, " g"));
    totals.appendChild(macroChip("Carbs", day.totals.carbs, day.macro_target.carbs, " g"));
    totals.appendChild(macroChip("Fat", day.totals.fat, day.macro_target.fat, " g"));
    container.appendChild(totals);

    var grid = el("div", "meal-grid");
    grid.style.marginTop = "16px";
    day.meals.forEach(function (meal, index) {
      grid.appendChild(renderMealCard(meal, index));
    });
    container.appendChild(grid);
  }

  function renderMealCard(meal, mealIndex) {
    var card = el("article", "meal-card");
    card.dataset.mealIndex = String(mealIndex);

    var head = el("div", "meal-head");
    var info = el("div");
    info.appendChild(el("div", "meal-slot", meal.label));
    info.appendChild(el("div", "meal-name", meal.name));
    info.appendChild(el("div", "meal-time", "Suggested around " + meal.time));
    head.appendChild(info);

    var actions = el("div", "meal-actions");
    var replace = el("button", "btn btn-ghost btn-sm");
    replace.type = "button";
    replace.appendChild(el("span", "btn-label", "Replace"));
    replace.appendChild(el("span", "spinner"));
    replace.setAttribute("aria-label", "Replace " + meal.label + ": " + meal.name);
    replace.addEventListener("click", function () {
      replaceMeal(mealIndex, replace, card, false);
    });

    var another = el("button", "btn btn-ghost btn-sm");
    another.type = "button";
    another.appendChild(el("span", "btn-label", "Another option"));
    another.appendChild(el("span", "spinner"));
    another.setAttribute("aria-label", "Show another option for " + meal.label);
    another.addEventListener("click", function () {
      replaceMeal(mealIndex, another, card, true);
    });

    actions.appendChild(replace);
    actions.appendChild(another);
    head.appendChild(actions);
    card.appendChild(head);

    var macros = el("div", "meal-macros");
    [["", meal.calories + " kcal"],
     ["Protein ", round(meal.protein, 1) + " g"],
     ["Carbs ", round(meal.carbs, 1) + " g"],
     ["Fat ", round(meal.fat, 1) + " g"]].forEach(function (pair) {
      var span = el("span", null, pair[0]);
      span.appendChild(el("b", null, pair[1]));
      macros.appendChild(span);
    });
    card.appendChild(macros);

    var list = el("ul", "item-list");
    meal.items.forEach(function (item) {
      var row = el("li", "item-row");
      var name = el("span", "item-name", item.name);
      if (item.note) name.appendChild(el("span", "item-note", item.note));
      row.appendChild(name);
      row.appendChild(el("span", "item-portion", item.portion));
      row.appendChild(el("span", "item-kcal", Math.round(item.calories) + " kcal"));
      list.appendChild(row);
    });
    card.appendChild(list);

    if (meal.prep) {
      var prep = el("div", "meal-prep");
      prep.appendChild(el("strong", null, "How to make it: "));
      prep.appendChild(document.createTextNode(meal.prep));
      card.appendChild(prep);
    }
    return card;
  }

  /* =====================================================================
     Plan actions
     ===================================================================== */

  function planRequestBody(extra) {
    var body = { profile: state.profile };
    Object.keys(extra || {}).forEach(function (key) { body[key] = extra[key]; });
    return body;
  }

  function generatePlan(rawForm, button, options) {
    options = options || {};
    clearFieldErrors();

    var localErrors = validateLocally(rawForm);
    if (Object.keys(localErrors).length) {
      showFieldErrors(localErrors, null);
      return Promise.resolve(false);
    }

    setLoading(button, true);
    show($("empty-panel"), false);
    if (!options.keepResults) show($("results"), false);
    show($("loading-panel"), true);
    $("loading-title").textContent = options.regenerate
      ? "Rebuilding your plan…" : "Building your plan…";

    var body = { profile: rawForm, explain: true };
    if (options.seed !== undefined) body.seed = options.seed;

    return api.plan(body)
      .then(function (data) {
        state.profile = data.profile;
        state.nutrition = data.nutrition;
        state.plan = data.plan;
        state.grocery = data.grocery_list;
        state.explanation = data.explanation;
        state.activeDay = 0;
        renderAiBadge(data.ai);
        storageSet(STORAGE.profile, rawForm);

        renderNotices(data.nutrition.notices);
        renderSummary(data.nutrition);
        renderExplanation(data.explanation);
        renderDayNav();
        renderDay();
        renderGrocery();
        renderProgress();

        show($("loading-panel"), false);
        show($("results"), true);
        toast(options.regenerate ? "New plan generated." : "Your 7-day plan is ready.",
              "success");
        if (!options.regenerate) {
          scrollTo($("results"), "start");
        }
        return true;
      })
      .catch(function (error) {
        show($("loading-panel"), false);
        if (!state.plan) show($("empty-panel"), true);
        else show($("results"), true);

        if (error.fields) {
          showFieldErrors(error.fields, error.message);
          scrollTo($("profile-panel"), "start");
        } else {
          showFieldErrors({}, error.message);
        }
        toast(error.message, "error", 6000);
        return false;
      })
      .then(function (result) {
        setLoading(button, false);
        return result;
      });
  }

  function regenerateDay(button) {
    var day = state.plan.days[state.activeDay];
    setLoading(button, true);

    api.day(planRequestBody({
      day_index: state.activeDay,
      seed: Math.floor(Math.random() * 1e9),
      start_date: day.date,
      exclude_template_ids: day.meals.map(function (m) { return m.template_id; })
    }))
      .then(function (data) {
        state.plan.days[state.activeDay] = data.day;
        renderDayNav();
        renderDay();
        refreshGrocery();
        toast(day.day_name + " regenerated.", "success");
      })
      .catch(function (error) { toast(error.message, "error", 6000); })
      .then(function () { setLoading(button, false); });
  }

  function replaceMeal(mealIndex, button, card, anotherOption) {
    var day = state.plan.days[state.activeDay];
    var current = day.meals[mealIndex];
    if (!current) return;

    setLoading(button, true);
    card.classList.add("is-swapping");

    // Exclude what is already on the plate today so the swap is a real change.
    var exclude = day.meals.map(function (m) { return m.template_id; });
    if (anotherOption && card.dataset.seen) {
      exclude = exclude.concat(card.dataset.seen.split(","));
    }

    api.meal(planRequestBody({
      day_index: state.activeDay,
      meal_index: mealIndex,
      exclude_template_ids: exclude
    }))
      .then(function (data) {
        var seen = (card.dataset.seen ? card.dataset.seen.split(",") : []);
        seen.push(current.template_id);
        day.meals[mealIndex] = data.meal;

        // Recompute the day's totals locally with the same arithmetic the
        // server uses, so the header updates without another round trip.
        recalculateDay(day);
        renderDayNav();
        renderDay();
        refreshGrocery();

        var newCard = $("day-container").querySelectorAll(".meal-card")[mealIndex];
        if (newCard) newCard.dataset.seen = seen.slice(-8).join(",");
        toast(current.label + ": " + data.meal.name, "success");
      })
      .catch(function (error) {
        card.classList.remove("is-swapping");
        setLoading(button, false);
        toast(error.message, "error", 6000);
      });
  }

  function recalculateDay(day) {
    var totals = { calories: 0, protein: 0, carbs: 0, fat: 0 };
    day.meals.forEach(function (meal) {
      totals.calories += num(meal.calories);
      totals.protein += num(meal.protein);
      totals.carbs += num(meal.carbs);
      totals.fat += num(meal.fat);
    });
    day.totals = {
      calories: Math.round(totals.calories),
      protein: round(totals.protein, 1),
      carbs: round(totals.carbs, 1),
      fat: round(totals.fat, 1)
    };
    var target = day.calorie_target || 1;
    day.accuracy = {
      calorie_diff: Math.round(totals.calories - target),
      calorie_percent: Math.round(totals.calories / target * 100),
      protein_percent: day.macro_target.protein
        ? Math.round(totals.protein / day.macro_target.protein * 100) : null
    };
    return day;
  }

  /* =====================================================================
     Grocery list
     ===================================================================== */

  function refreshGrocery() {
    api.grocery({ plan: state.plan })
      .then(function (data) {
        state.grocery = data.grocery_list;
        renderGrocery();
      })
      .catch(function () { /* the visible list simply stays as it was */ });
  }

  function renderGrocery() {
    var box = clear($("grocery-list"));
    if (!state.grocery || !state.grocery.groups.length) {
      box.appendChild(el("p", "muted", "No grocery list yet."));
      return;
    }

    $("grocery-summary").textContent =
      state.grocery.item_count + " ingredients across " +
      state.grocery.days_covered + " days, quantities combined.";

    state.grocery.groups.forEach(function (group) {
      var section = el("section", "grocery-group");
      var heading = el("h3");
      heading.appendChild(el("span", null, group.group));
      heading.appendChild(el("span", null, group.items.length + " items"));
      section.appendChild(heading);

      var list = el("div", "grocery-items");
      group.items.forEach(function (item) {
        var label = el("label", "grocery-item");
        var input = document.createElement("input");
        input.type = "checkbox";
        input.checked = !!state.groceryChecked[item.food_id];
        input.addEventListener("change", function () {
          state.groceryChecked[item.food_id] = input.checked;
          storageSet(STORAGE.grocery, state.groceryChecked);
        });
        label.appendChild(input);
        label.appendChild(el("span", "g-name", item.name));
        label.appendChild(el("span", "g-qty", item.quantity));
        list.appendChild(label);
      });
      section.appendChild(list);
      box.appendChild(section);
    });
  }

  function groceryAsText() {
    if (!state.grocery) return "";
    var lines = ["Grocery list - " + state.grocery.days_covered + " days", ""];
    state.grocery.groups.forEach(function (group) {
      lines.push(group.group.toUpperCase());
      group.items.forEach(function (item) {
        lines.push("  - " + item.name + ": " + item.quantity);
      });
      lines.push("");
    });
    return lines.join("\n");
  }

  /* =====================================================================
     Progress tracking (local to this browser)
     ===================================================================== */

  function saveProgress() {
    storageSet(STORAGE.progress, state.progress);
  }

  function addProgressEntry(event) {
    event.preventDefault();
    var errorNode = $("progress-error");
    errorNode.textContent = "";

    var date = $("log-date").value;
    var weight = Number($("log-weight").value);

    if (!date) { errorNode.textContent = "Please choose a date."; return; }
    if (!isFinite(weight) || weight < 30 || weight > 300) {
      errorNode.textContent = "Weight must be between 30 and 300 kg.";
      return;
    }
    if (new Date(date) > new Date()) {
      errorNode.textContent = "That date is in the future.";
      return;
    }

    state.progress = state.progress.filter(function (entry) { return entry.date !== date; });
    state.progress.push({
      date: date,
      weight: round(weight, 1),
      adherence: $("log-adherence").value || "",
      note: $("log-note").value.trim().slice(0, 120)
    });
    state.progress.sort(function (a, b) { return a.date < b.date ? -1 : 1; });
    saveProgress();
    renderProgress();

    $("log-weight").value = "";
    $("log-note").value = "";
    toast("Entry saved to this browser.", "success");
  }

  function renderProgress() {
    renderProgressSummary();
    renderProgressChart();
    renderProgressEntries();
  }

  function renderProgressSummary() {
    var box = clear($("progress-summary"));
    if (!state.progress.length) return;

    var first = state.progress[0];
    var last = state.progress[state.progress.length - 1];
    var change = round(last.weight - first.weight, 1);

    var row = el("div", "stat-row");
    row.appendChild(statCard("Latest", last.weight, "kg", "Logged " + last.date));
    row.appendChild(statCard("Change", (change > 0 ? "+" : "") + change, "kg",
      "Since " + first.date));
    if (state.profile && state.profile.target_weight_kg) {
      row.appendChild(statCard("To target",
        round(Math.abs(last.weight - state.profile.target_weight_kg), 1), "kg",
        "Target " + state.profile.target_weight_kg + " kg"));
    }
    var onTrack = state.progress.filter(function (e) { return e.adherence === "on-track"; }).length;
    row.appendChild(statCard("Entries", state.progress.length, "",
      onTrack + " logged as on track"));
    box.appendChild(row);
  }

  function renderProgressChart() {
    var box = clear($("progress-chart"));
    if (state.progress.length < 2) {
      if (state.progress.length === 1) {
        box.appendChild(el("p", "muted small",
          "Add a second entry to see the trend line."));
      }
      return;
    }
    box.className = "progress-chart";

    var weights = state.progress.map(function (e) { return e.weight; });
    var minW = Math.min.apply(null, weights);
    var maxW = Math.max.apply(null, weights);
    if (state.profile && state.profile.target_weight_kg) {
      minW = Math.min(minW, state.profile.target_weight_kg);
      maxW = Math.max(maxW, state.profile.target_weight_kg);
    }
    var pad = Math.max(0.6, (maxW - minW) * 0.18);
    minW -= pad; maxW += pad;

    var svgNs = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(svgNs, "svg");
    svg.setAttribute("viewBox", "0 0 100 100");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label",
      "Weight trend from " + weights[0] + " to " + weights[weights.length - 1] + " kg");

    function x(i) { return (i / (state.progress.length - 1)) * 100; }
    function y(w) { return 100 - ((w - minW) / (maxW - minW)) * 100; }

    if (state.profile && state.profile.target_weight_kg) {
      var goal = document.createElementNS(svgNs, "line");
      goal.setAttribute("x1", "0"); goal.setAttribute("x2", "100");
      goal.setAttribute("y1", String(y(state.profile.target_weight_kg)));
      goal.setAttribute("y2", String(y(state.profile.target_weight_kg)));
      goal.setAttribute("stroke", "var(--brand)");
      goal.setAttribute("stroke-width", "0.6");
      goal.setAttribute("stroke-dasharray", "2 2");
      goal.setAttribute("vector-effect", "non-scaling-stroke");
      svg.appendChild(goal);
    }

    var points = state.progress.map(function (entry, i) {
      return x(i) + "," + y(entry.weight);
    }).join(" ");

    var area = document.createElementNS(svgNs, "polygon");
    area.setAttribute("points", "0,100 " + points + " 100,100");
    area.setAttribute("fill", "var(--brand)");
    area.setAttribute("opacity", "0.12");
    svg.appendChild(area);

    var line = document.createElementNS(svgNs, "polyline");
    line.setAttribute("points", points);
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", "var(--brand)");
    line.setAttribute("stroke-width", "2");
    line.setAttribute("vector-effect", "non-scaling-stroke");
    line.setAttribute("stroke-linejoin", "round");
    svg.appendChild(line);

    state.progress.forEach(function (entry, i) {
      var dot = document.createElementNS(svgNs, "circle");
      dot.setAttribute("cx", String(x(i)));
      dot.setAttribute("cy", String(y(entry.weight)));
      dot.setAttribute("r", "1.4");
      dot.setAttribute("fill", "var(--brand)");
      dot.setAttribute("vector-effect", "non-scaling-stroke");
      var title = document.createElementNS(svgNs, "title");
      title.textContent = entry.date + ": " + entry.weight + " kg";
      dot.appendChild(title);
      svg.appendChild(dot);
    });

    box.appendChild(svg);
  }

  function renderProgressEntries() {
    var box = clear($("progress-entries"));
    if (!state.progress.length) {
      var empty = el("div", "empty-state");
      empty.style.padding = "28px 12px";
      empty.appendChild(el("p", "muted",
        "No entries yet. Log your weight once or twice a week — the trend " +
        "matters far more than any single day."));
      box.appendChild(empty);
      return;
    }

    var list = el("ul", "entry-list");
    state.progress.slice().reverse().forEach(function (entry, index, arr) {
      var row = el("li", "entry-row");
      row.appendChild(el("span", "entry-date", entry.date));
      row.appendChild(el("span", "entry-weight", entry.weight + " kg"));

      var previous = arr[index + 1];
      if (previous) {
        var delta = round(entry.weight - previous.weight, 1);
        var chip = el("span", "entry-delta " + (delta <= 0 ? "down" : "up"),
          (delta > 0 ? "+" : "") + delta + " kg");
        row.appendChild(chip);
      }
      if (entry.adherence) {
        row.appendChild(el("span", "chip", titleCase(entry.adherence)));
      }
      row.appendChild(el("span", "entry-note", entry.note || ""));

      var del = el("button", "entry-del", "×");
      del.type = "button";
      del.setAttribute("aria-label", "Delete entry for " + entry.date);
      del.addEventListener("click", function () {
        state.progress = state.progress.filter(function (e) { return e.date !== entry.date; });
        saveProgress();
        renderProgress();
      });
      row.appendChild(del);
      list.appendChild(row);
    });
    box.appendChild(list);
  }

  /* =====================================================================
     Assistant
     ===================================================================== */

  var SUGGESTIONS = [
    "What can I replace paneer with?",
    "I don't have oats today.",
    "Give me a high-protein vegetarian dinner.",
    "Can I replace rice with roti?",
    "Make today's dinner cheaper."
  ];

  function renderSuggestions() {
    var box = clear($("chat-suggestions"));
    SUGGESTIONS.forEach(function (text) {
      var button = el("button", "suggestion", text);
      button.type = "button";
      button.addEventListener("click", function () {
        $("chat-input").value = text;
        $("chat-input").focus();
      });
      box.appendChild(button);
    });
  }

  function renderChatEmpty() {
    var log = clear($("chat-log"));
    log.appendChild(el("p", "chat-empty",
      "Ask about swaps, portions or what to cook when an ingredient runs out. " +
      "Answers always stay inside your allergy and diet settings."));
  }

  function appendBubble(role, text, meta) {
    var log = $("chat-log");
    var empty = log.querySelector(".chat-empty");
    if (empty) log.removeChild(empty);

    var bubble = el("div", "bubble bubble-" + (role === "user" ? "user" : "bot"), text);
    if (meta) bubble.appendChild(el("div", "bubble-meta", meta));
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }

  function appendTyping() {
    var log = $("chat-log");
    var bubble = el("div", "bubble bubble-bot");
    var dots = el("div", "bubble-typing");
    dots.appendChild(el("i")); dots.appendChild(el("i")); dots.appendChild(el("i"));
    bubble.appendChild(dots);
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }

  function sendChat(event) {
    event.preventDefault();
    var input = $("chat-input");
    var message = input.value.trim();
    var errorNode = $("chat-error");
    errorNode.textContent = "";

    if (!message) return;
    if (!state.profile) {
      errorNode.textContent = "Generate a plan first so the assistant knows your targets.";
      return;
    }

    appendBubble("user", message);
    input.value = "";
    var button = $("chat-send");
    setLoading(button, true);
    var typing = appendTyping();

    api.chat({
      profile: state.profile,
      message: message,
      history: state.chatHistory.slice(-8),
      plan: state.plan
        ? { days: [state.plan.days[state.activeDay]] }
        : null
    })
      .then(function (data) {
        if (typing.parentNode) typing.parentNode.removeChild(typing);
        appendBubble("assistant", data.reply,
          data.mode === "claude" ? "Claude" : "Local rules · Claude not connected");
        state.chatHistory.push({ role: "user", content: message });
        state.chatHistory.push({ role: "assistant", content: data.reply });
        state.chatHistory = state.chatHistory.slice(-16);
      })
      .catch(function (error) {
        if (typing.parentNode) typing.parentNode.removeChild(typing);
        errorNode.textContent = error.message;
        toast(error.message, "error", 6000);
      })
      .then(function () {
        setLoading(button, false);
        input.focus();
      });
  }

  /* =====================================================================
     Tabs
     ===================================================================== */

  function initTabs() {
    var tabs = [
      { tab: "tab-plan", view: "view-plan" },
      { tab: "tab-grocery", view: "view-grocery" },
      { tab: "tab-progress", view: "view-progress" },
      { tab: "tab-assistant", view: "view-assistant" }
    ];

    function activate(index) {
      tabs.forEach(function (entry, i) {
        var tab = $(entry.tab);
        tab.classList.toggle("is-active", i === index);
        tab.setAttribute("aria-selected", i === index ? "true" : "false");
        show($(entry.view), i === index);
      });
    }

    tabs.forEach(function (entry, index) {
      var tab = $(entry.tab);
      tab.addEventListener("click", function () { activate(index); });
      tab.addEventListener("keydown", function (event) {
        var next = null;
        if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
        if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
        if (next !== null) {
          event.preventDefault();
          activate(next);
          $(tabs[next].tab).focus();
        }
      });
    });
  }

  /* =====================================================================
     Sample data & form restore
     ===================================================================== */

  function fillSample() {
    $("age").value = 29;
    $("gender").value = "male";
    $("height_cm").value = 176;
    $("weight_kg").value = 84;
    $("target_weight_kg").value = 76;
    $("activity_level").value = "moderate";
    $("diet").value = "vegetarian";
    $("cuisine").value = "indian";
    $("meals_per_day").value = "4";
    $("budget").value = "medium";
    $("avoid_foods").value = "mushroom";
    $("dislikes").value = "okra";
    $("notes").value = "I train four evenings a week and cook once a day.";
    var loss = document.querySelector("input[name='goal'][value='weight_loss']");
    if (loss) loss.checked = true;
    clearFieldErrors();
    toast("Sample profile filled in.", "info");
  }

  function restoreProfile() {
    var saved = storageGet(STORAGE.profile, null);
    if (!saved) return;
    ["age", "gender", "height_cm", "weight_kg", "target_weight_kg",
     "activity_level", "diet", "cuisine", "budget", "avoid_foods",
     "dislikes", "notes"].forEach(function (key) {
      var input = $(key);
      if (input && saved[key] !== null && saved[key] !== undefined) {
        input.value = saved[key];
      }
    });
    if (saved.meals_per_day) $("meals_per_day").value = String(saved.meals_per_day);
    if (saved.goal) {
      var radio = document.querySelector("input[name='goal'][value='" + saved.goal + "']");
      if (radio) radio.checked = true;
    }
    (saved.allergies || []).forEach(function (allergen) {
      var input = document.querySelector("#allergies input[value='" + allergen + "']");
      if (input) input.checked = true;
    });
  }

  /* =====================================================================
     Wiring
     ===================================================================== */

  function initEvents() {
    $("profile-form").addEventListener("submit", function (event) {
      event.preventDefault();
      generatePlan(readForm(), $("generate-btn"), {});
    });

    $("reset-btn").addEventListener("click", function () {
      $("profile-form").reset();
      clearFieldErrors();
      toast("Form reset.", "info");
    });

    $("demo-btn").addEventListener("click", fillSample);

    $("edit-profile-btn").addEventListener("click", function () {
      scrollTo($("profile-panel"), "start");
      $("age").focus();
    });

    $("regenerate-plan-btn").addEventListener("click", function () {
      generatePlan(readForm(), $("regenerate-plan-btn"), {
        regenerate: true, keepResults: true,
        seed: Math.floor(Math.random() * 1e9)
      });
    });

    $("grocery-clear-btn").addEventListener("click", function () {
      state.groceryChecked = {};
      storageSet(STORAGE.grocery, state.groceryChecked);
      renderGrocery();
      toast("Ticks cleared.", "info");
    });

    $("grocery-copy-btn").addEventListener("click", function () {
      var text = groceryAsText();
      if (!text) return;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text)
          .then(function () { toast("Grocery list copied.", "success"); })
          .catch(function () { toast("Could not copy to clipboard.", "error"); });
      } else {
        toast("Clipboard is unavailable in this browser.", "error");
      }
    });

    $("progress-form").addEventListener("submit", addProgressEntry);
    $("chat-form").addEventListener("submit", sendChat);
    $("chat-clear-btn").addEventListener("click", function () {
      state.chatHistory = [];
      renderChatEmpty();
    });

    var today = new Date();
    $("log-date").value = today.toISOString().slice(0, 10);
    $("log-date").max = today.toISOString().slice(0, 10);
  }

  function boot() {
    initTheme();
    initTabs();
    initEvents();
    renderSuggestions();
    renderChatEmpty();
    renderProgress();

    api.meta()
      .then(function (data) {
        state.meta = data;
        buildFormOptions(data);
        renderAiBadge(data.ai);
        restoreProfile();
      })
      .catch(function (error) {
        var badge = $("ai-badge");
        badge.className = "badge badge-local";
        $("ai-badge-text").textContent = "Backend offline";
        badge.title = error.message;
        showFieldErrors({}, error.message);
        toast(error.message, "error", 9000);
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
