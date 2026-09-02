# NutriPlan AI — Personalised Diet Planner

A full-stack diet planning application that turns a user profile into a
**7-day meal plan** with deterministic calorie and macro targets, a consolidated
grocery list, meal substitution, progress tracking and an AI assistant.

The guiding principle: **the computer does the arithmetic, the model does the
language.** Calories, macros and portions are calculated in Python from
published formulas and a structured food table. Claude is used only where
language actually helps — explaining the plan and answering questions — and the
app runs fully without it.

---

## Table of contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Folder structure](#folder-structure)
- [Installation](#installation)
- [Running the app](#running-the-app)
- [Environment variables](#environment-variables)
- [Configuring Claude](#configuring-claude)
- [API reference](#api-reference)
- [Example request / response](#example-request--response)
- [Nutrition methodology](#nutrition-methodology)
- [Safety model](#safety-model)
- [Security](#security)
- [Testing](#testing)
- [Development mode](#development-mode)
- [Known limitations](#known-limitations)
- [Future improvements](#future-improvements)
- [Disclaimer](#disclaimer)

---

## Features

**Profile & targets**
- Age, sex, height, current weight, optional target weight, activity level
- Goal: weight loss / maintenance / weight gain
- Dietary preference: vegan, vegetarian, eggitarian, non-vegetarian
- Cuisine preference, meals per day (3–6), budget tier
- Allergies (9 allergens), foods to avoid, disliked foods, free-text notes
- Deterministic BMR → TDEE → calorie target → protein/carb/fat split
- BMI, healthy weight range, hydration guide, rough time-to-target estimate

**Meal planning**
- 7 distinct days, each hitting the calorie target within a few percent
- 59 meal templates over a 102-food nutrition table (Indian, continental,
  Mediterranean, Asian)
- Portions scaled per meal to hit calorie *and* protein targets
- Hard constraints (diet level, allergens, avoided foods) are never violated;
  dislikes are soft and relaxed only when nothing else fits
- Per-meal: name, items, portions, calories, macros, prep guidance, timing
- Day-level protein/calorie rebalancing when templates alone fall short

**Interaction**
- Regenerate the whole plan, regenerate a single day, replace a single meal,
  or ask for another option — all without a page reload
- Consolidated grocery list grouped by aisle with combined quantities
- Progress tracker (weight, adherence, notes) with a trend chart
- AI assistant for swaps, portions and "I don't have X today" questions

**Quality**
- 163 automated tests
- Structured JSON API with meaningful status codes
- Loading / empty / error / success states throughout
- Responsive, accessible, light + dark themes, print stylesheet

---

## Architecture

```
Browser (index.html + styles.css + script.js)
   │  fetch() JSON
   ▼
Flask app  ──────────────────────────────────────────────┐
  backend/app.py         routes, errors, CORS, rate limit │
  backend/validation.py  input validation & normalisation │
  backend/nutrition.py   BMR/TDEE/macros  (deterministic) │
  backend/planner.py     meal selection, portioning,      │
                         substitution, grocery list       │
  backend/meal_templates.py  recipe shapes                │
  backend/food_data.py   nutrition table (per 100 g)      │
  backend/ai_service.py  Claude + local fallback          │
  backend/config.py      env loading, settings            │
                                                          │
              ┌───────────────────────────────────────────┘
              ▼
      Anthropic API (optional — falls back to local generation)
```

**Request flow for `POST /api/plan`:**

1. `validation.validate_profile` normalises and range-checks every field.
2. `nutrition.compute` derives BMR, TDEE, calorie target, macros and safety
   notices. Pure arithmetic, no model involved.
3. `planner.build_plan` filters templates against hard constraints, scores the
   survivors for cuisine/budget/variety, scales portions to the per-meal
   targets, then rebalances the day.
4. `planner.build_grocery_list` consolidates every portion into a shopping list.
5. `ai_service.explain_plan` writes the narrative — via Claude if configured,
   otherwise from a local template. The response says which was used.

Totals shown to the user are always summed from actual portions in step 3/4 —
never asserted by a model.

---

## Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.9+ · Flask | Small, readable, one dependency |
| AI | Anthropic Claude (optional) | Language tasks only |
| Frontend | Vanilla HTML/CSS/JS | No build step, no framework to learn |
| Data | In-process Python dataclasses | Swappable for a real nutrition API |
| Tests | `unittest` (stdlib) | Zero extra dependencies |

Runtime dependencies: **Flask** (required), **anthropic** (optional).

---

## Folder structure

```
ai diet plannar/
├── index.html               # Single-page UI
├── styles.css               # Design tokens, responsive layout, dark mode
├── script.js                # App logic, API client, safe DOM rendering
├── run.py                   # Entry point: serves API + frontend
├── mock_backend.py          # Deprecated shim → run.py (original entry point)
├── requirements.txt
├── .env.example             # Copy to .env
├── .gitignore
├── README.md
├── backend/
│   ├── __init__.py
│   ├── app.py               # Flask routes, error handling, CORS, rate limit
│   ├── config.py            # .env loader + Settings
│   ├── validation.py        # Request validation
│   ├── nutrition.py         # BMR, TDEE, macros, safety review
│   ├── food_data.py         # 102-food nutrition table
│   ├── meal_templates.py    # 59 meal templates
│   ├── planner.py           # Selection, portioning, substitution, grocery
│   └── ai_service.py        # Claude client + local fallback
└── tests/
    ├── test_nutrition.py    # Formulas, macros, safety boundaries
    ├── test_planner.py      # Templates, constraints, variety, grocery
    ├── test_api.py          # HTTP endpoints, errors, AI integration
    └── test_frontend.py     # Markup, XSS guards, API contract
```

---

## Installation

Requires **Python 3.9 or newer**.

```bash
# 1. Get the code
cd "ai diet plannar"

# 2. (Recommended) create a virtual environment
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. (Optional) configure Claude
cp .env.example .env      # Windows: copy .env.example .env
# then edit .env and paste your ANTHROPIC_API_KEY
```

`anthropic` is listed in `requirements.txt` but is **not required** — if it is
missing or no key is set, the app runs in local mode and says so.

---

## Running the app

```bash
python run.py
```

Then open **<http://127.0.0.1:8000>**.

That is the whole thing — Flask serves the API *and* the frontend, so there is
no separate frontend server and no CORS to configure.

```
==============================================================
  AI Diet Planner
  App        http://127.0.0.1:8000
  API        http://127.0.0.1:8000/api/health
  AI mode    LOCAL - No ANTHROPIC_API_KEY configured. ...
==============================================================
```

**Different port:**

```bash
# macOS / Linux
PORT=8080 python run.py
# Windows PowerShell
$env:PORT=8080; python run.py
```

**Serving the frontend separately** (Live Server, `python -m http.server`, a
CDN): add the frontend's origin to `CORS_ALLOWED_ORIGINS` in `.env`, then point
the page at the API either by setting `window.NUTRIPLAN_API_BASE` before
`script.js` loads, or by opening `index.html?api=http://127.0.0.1:8000`.

---

## Environment variables

All optional — the app has working defaults for every one.

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | *(empty)* | Enables the live Claude integration |
| `ANTHROPIC_MODEL` | `claude-sonnet-4-5` | Model used for text generation |
| `AI_ENABLED` | `true` | Set `false` to force local mode |
| `AI_MAX_TOKENS` | `1200` | Cap on generated tokens |
| `AI_TIMEOUT_SECONDS` | `30` | Per-request timeout |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `8000` | Bind port |
| `DEBUG` | `false` | Flask debug + auto-reload |
| `CORS_ALLOWED_ORIGINS` | localhost:8000/5500 | Comma-separated allowlist |
| `RATE_LIMIT_PER_MINUTE` | `60` | Per-IP API request cap |

Values already in the real environment always win over `.env`.

---

## Configuring Claude

1. Create a key at <https://console.anthropic.com/settings/keys>
2. `cp .env.example .env`
3. Set `ANTHROPIC_API_KEY=sk-ant-...`
4. `pip install anthropic` (already in `requirements.txt`)
5. Restart: `python run.py`

Verify it took effect:

```bash
curl http://127.0.0.1:8000/api/ai-status
```

`mode` is one of three honest values:

| `mode` | Meaning |
|---|---|
| `claude` | Connected; explanations and chat come from Claude |
| `degraded` | Key configured but the last call failed — falling back locally |
| `local` | No key / no SDK / `AI_ENABLED=false` — local generation |

The badge in the top-right of the UI shows the same thing, and every generated
block is individually labelled ("Written by Claude" vs "Generated locally").

**What Claude is used for:** the plan narrative, meal descriptions, and the diet
assistant. **What it is never used for:** calories, macros, portions, totals or
any substitution filter — those are deterministic Python. Allergy filtering is
enforced in code both before the prompt and after the reply.

---

## API reference

All responses are JSON. Success is `{"ok": true, ...}`, failure is
`{"ok": false, "error": {"code", "message", "fields"?}}`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness + AI mode |
| `GET` | `/api/meta` | Every form option, limits, AI status, disclaimer |
| `GET` | `/api/ai-status` | Detailed AI connection state |
| `GET` | `/api/foods` | The full nutrition table |
| `POST` | `/api/nutrition` | Targets only, no plan |
| `POST` | `/api/plan` | Full 7-day plan + grocery list + explanation |
| `POST` | `/api/plan/day` | Regenerate one day |
| `POST` | `/api/plan/meal` | Replace one meal |
| `POST` | `/api/plan/recalculate` | Recompute a day's totals server-side |
| `POST` | `/api/grocery-list` | Grocery list from a plan |
| `POST` | `/api/substitutes` | Comparable swaps for one food |
| `POST` | `/api/chat` | Diet assistant |
| `POST` | `/diet-plan` | **Deprecated** — original prototype contract |

**Status codes:** `200` OK · `400` malformed JSON · `404` unknown endpoint ·
`405` wrong method · `409` no alternative meal fits · `413` body too large ·
`422` validation failed (with per-field messages) · `429` rate limited ·
`500` unexpected (returns a reference id; details stay in the server log).

---

## Example request / response

**Request**

```bash
curl -X POST http://127.0.0.1:8000/api/plan \
  -H "Content-Type: application/json" \
  -d '{
    "age": 29,
    "gender": "male",
    "height_cm": 176,
    "weight_kg": 84,
    "target_weight_kg": 76,
    "activity_level": "moderate",
    "goal": "weight_loss",
    "diet": "vegetarian",
    "cuisine": "indian",
    "meals_per_day": 4,
    "budget": "medium",
    "allergies": ["peanut"],
    "avoid_foods": "mushroom",
    "dislikes": "okra"
  }'
```

**Response** (abridged)

```json
{
  "ok": true,
  "nutrition": {
    "bmr": 1800,
    "tdee": 2790,
    "activity_factor": 1.55,
    "bmi": 27.1,
    "bmi_category": "overweight",
    "ideal_weight_range": { "min": 57.3, "max": 77.1 },
    "calorie_target": { "target": 2230, "raw": 2232, "adjustment": -558,
                        "floor": 1800, "clamped": false },
    "daily_calories": 2230,
    "macros": {
      "protein": { "grams": 142, "calories": 568, "percent": 26 },
      "carbs":   { "grams": 265, "calories": 1060, "percent": 47 },
      "fat":     { "grams": 67,  "calories": 603, "percent": 27 }
    },
    "water_ml": 3250,
    "timeline": { "kg_to_change": -8.0, "kg_per_week": 0.51,
                  "estimated_weeks": 16 },
    "notices": [
      { "level": "info", "message": "Your BMI of 27.1 ..." }
    ]
  },
  "plan": {
    "seed": 174829384712,
    "variety": { "distinct_meals": 23, "distinct_foods": 46 },
    "days": [
      {
        "index": 0,
        "day_name": "Monday",
        "date": "2026-09-02",
        "calorie_target": 2230,
        "macro_target": { "protein": 142, "carbs": 265, "fat": 67 },
        "meals": [
          {
            "id": "d0-m0",
            "slot": "breakfast",
            "label": "Breakfast",
            "time": "08:00",
            "name": "Paneer Bhurji with Roti",
            "template_id": "paneer_bhurji_roti",
            "calories": 597,
            "protein": 30.1,
            "carbs": 58.4,
            "fat": 26.2,
            "items": [
              { "food_id": "paneer", "name": "Paneer", "grams": 100,
                "portion": "100 g", "group": "Dairy",
                "calories": 265, "protein": 18.0, "carbs": 3.6, "fat": 20.8 }
            ],
            "prep": "Crumble paneer into a masala of onion, tomato ..."
          }
        ],
        "totals": { "calories": 2244, "protein": 136.8,
                    "carbs": 268.1, "fat": 69.4 },
        "accuracy": { "calorie_diff": 14, "calorie_percent": 101,
                      "protein_percent": 96 }
      }
    ]
  },
  "grocery_list": {
    "item_count": 51,
    "days_covered": 7,
    "groups": [
      { "group": "Grains & Cereals",
        "items": [ { "food_id": "rice_white", "name": "Cooked white rice",
                     "total_grams": 1050, "quantity": "1.1 kg",
                     "used_on_days": [0, 2, 4] } ] }
    ]
  },
  "explanation": { "text": "Your plan targets 2230 kcal a day ...",
                   "mode": "local" },
  "ai": { "mode": "local", "connected": false, "model": null,
          "detail": "No ANTHROPIC_API_KEY configured. ..." },
  "disclaimer": "General nutrition information, not medical advice. ..."
}
```

**Validation error** (`422`)

```json
{
  "ok": false,
  "error": {
    "code": "validation_error",
    "message": "Some of the details you entered need attention.",
    "fields": {
      "age": "Must be between 13 and 100.",
      "gender": "This field is required."
    }
  }
}
```

---

## Nutrition methodology

**BMR** — Mifflin-St Jeor (1990):

```
male:    10·kg + 6.25·cm − 5·age + 5
female:  10·kg + 6.25·cm − 5·age − 161
other:   10·kg + 6.25·cm − 5·age − 78     (midpoint of the two constants)
```

**TDEE** — BMR × activity factor: sedentary 1.20 · light 1.375 ·
moderate 1.55 · active 1.725 · very active 1.90

**Calorie target** — TDEE ± a goal adjustment, then clamped:

| Goal | Adjustment | Cap |
|---|---|---|
| Weight loss | −20% of TDEE | max −600 kcal |
| Maintain | 0 | — |
| Weight gain | +12% of TDEE | max +400 kcal |

Floors: 1500 kcal (male), 1200 (female), 1300 (other) — and never below BMR.
Ceiling: 4500 kcal.

**Macros**

- **Protein** — 1.8 g/kg (loss & gain) or 1.6 g/kg (maintain), capped at 2.2
  g/kg and at 35% of calories. Above BMI 27 an *adjusted* body weight is used
  (the weight at BMI 25 plus a quarter of the excess) so protein is not
  over-prescribed at high body weight.
- **Fat** — 27–28% of calories, minimum 0.6 g/kg.
- **Carbohydrate** — the remainder, never squeezed below 30% of calories
  (fat is clawed back first if protein + fat would crowd it out).

**Timeline** — 1 kg body weight ≈ 7700 kcal. Presented as an estimate only.

---

## Safety model

This is a nutrition planning tool, not a medical device. Concretely:

- Calorie targets are **clamped** to safe floors; the response says when
  clamping happened and why.
- Users **under 18** never receive a deliberate deficit — the goal is silently
  downgraded to maintenance and a notice explains it.
- Implausible target weights (BMI < 17.5) produce a warning and the plan does
  not chase them.
- Rates faster than ~1 kg/week raise a caution.
- BMI extremes, age 65+, and goal/target-weight contradictions raise notices.
- The AI system prompt forbids diagnosis, medication talk, very-low-calorie
  diets, fasting protocols and "detox" regimes.
- **Allergies are enforced in code, not by the model** — filtered out of the
  candidate pool before generation, and any reply naming a declared allergen is
  withheld rather than shown.
- No medical history is collected. The notes field explicitly asks users not to
  enter medical details.

---

## Security

- **Secrets** — read from environment variables only; `.env` is gitignored and
  the key is never sent to the browser (there is a test asserting this).
- **Input validation** — every field type-checked, range-checked and
  allowlisted; free-text lists are stripped of odd characters, length-capped
  and item-capped.
- **Output safety** — the frontend never assigns `innerHTML`; all API and user
  data reaches the DOM via `textContent`. Tests assert no `innerHTML`,
  `insertAdjacentHTML`, `eval` or `document.write` exists in `script.js`.
- **Error handling** — unexpected exceptions log a reference id server-side and
  return a generic message; no traceback, path or secret reaches the client.
- **CORS** — explicit origin allowlist, not `*`.
- **Rate limiting** — 60 requests/minute per IP by default.
- **Request size** — bodies over 128 KB are rejected.
- **Headers** — `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`.
- **Logging** — failures log exception *types*, never user profiles or payloads.
- **Progress data** stays in the browser's `localStorage`; weight history is
  never transmitted to or stored on the server.

---

## Testing

```bash
python -m unittest discover -s tests -t .
```

```
Ran 163 tests in 0.6s
OK
```

| File | Tests | Covers |
|---|---|---|
| `test_nutrition.py` | 32 | BMR/TDEE against hand-computed values, goal ordering, deficit caps, floors, macro reconciliation, adjusted body weight, safety notices, determinism |
| `test_planner.py` | 47 | Food-table integrity (4/4/9 reconciliation), template derivation, 7 distinct days, calorie accuracy across profiles, diet/allergy/exclusion/budget compliance, seeded reproducibility, replacement, grocery consolidation |
| `test_api.py` | 59 | Every endpoint, per-field validation errors, malformed JSON, wrong method, oversized bodies, CORS, security headers, legacy contract, and the Claude path with a stubbed client (success, failure, empty output, allergen suppression, degraded status) |
| `test_frontend.py` | 25 | Element wiring, label coverage, XSS guards, no hard-coded secrets or hosts, and that a live API response contains every field the renderer reads |

Run one file: `python -m unittest tests.test_planner -v`

The full browser journey (form → plan → day nav → replace meal → regenerate →
grocery → progress → chat → XSS attempt → offline error state) was additionally
verified end-to-end in a jsdom DOM against a running server during development;
`test_frontend.py` keeps the durable invariants from that run in the suite.

---

## Development mode

```bash
# macOS / Linux
DEBUG=true python run.py
# Windows PowerShell
$env:DEBUG="true"; python run.py
```

Enables Flask auto-reload and debug logging. **Never enable in production** —
the debugger allows arbitrary code execution.

Force local AI mode while a key is configured: `AI_ENABLED=false`.

The frontend has no build step — edit `script.js` / `styles.css` and reload.

---

## Known limitations

- **No live Claude verification.** No `ANTHROPIC_API_KEY` was available in this
  environment, so the Claude integration is exercised through a stubbed client
  (request shape, response parsing, failure fallback, allergen suppression,
  degraded status) rather than against the live API. Add a key and the same code
  path runs for real; `/api/ai-status` will report `claude`.
- **Nutrition data is a curated table, not a database.** 102 foods with rounded
  reference values, good for planning but not clinical work. Regional recipe
  variation is not captured. `food_data.Food` is the seam to swap in USDA FDC,
  IFCT or Nutritionix.
- **No persistence or accounts.** Plans live in browser memory; profile,
  progress and grocery ticks live in `localStorage`. Clearing site data loses
  them, and nothing syncs across devices.
- **Rate limiting is in-process.** Fine for one node; a multi-process or
  multi-instance deployment needs a shared store (Redis).
- **Protein targets are not always reachable** on low-calorie plant-based plans.
  The engine gets close and reports the shortfall via
  `accuracy.protein_percent` rather than pretending it hit the number.
- **Micronutrients are not modelled** — no vitamins, minerals or fibre targets.
- **Development server only.** `run.py` uses Flask's built-in server; production
  needs gunicorn/waitress behind a reverse proxy.
- **Cost/budget is a tier, not a price.** There are no actual currency amounts.

---

## Future improvements

- Swap `food_data.py` for a real nutrition API behind the same `Food` interface
- User accounts + a database so plans and progress persist and sync
- Micronutrient and fibre tracking with deficiency warnings
- Recipe steps with images and cook times; shopping-list export to a store API
- Weekly adaptive re-planning driven by logged progress
- Streaming chat responses; per-meal "make this cheaper / higher protein" actions
- Barcode scanning and a food-logging diary to compare planned vs actual
- i18n and regional food packs

---

## Disclaimer

This application provides **general nutrition information for healthy adults.
It is not medical advice, diagnosis or treatment.** Calorie and macro figures
are estimates from population-level formulas and will not be right for
everyone. Talk to a doctor or registered dietitian before changing your diet,
and especially if you have a medical condition, take medication, are pregnant
or breastfeeding, have a history of disordered eating, or are under 18.
