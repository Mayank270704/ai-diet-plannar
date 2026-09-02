"""Flask application: routes, error handling, CORS and static hosting.

The frontend is served from this same app, so in normal use there is no
cross-origin request at all. CORS is still configured for the case where you
run the static files from a separate dev server (Live Server, `python -m
http.server`, Vite...).

Every handler returns structured JSON:

    success -> {"ok": true,  ...payload}
    failure -> {"ok": false, "error": {"code", "message", "fields"?}}

Internal exceptions are logged server-side and never returned to the client.
"""

import logging
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import date
from typing import Dict, Optional, Tuple

from flask import Flask, jsonify, request, send_from_directory

from . import ai_service, nutrition, planner
from .config import ROOT, settings
from .food_data import ALLERGENS, BUDGET_TIERS, CUISINES, DIET_LEVEL, all_foods
from .nutrition import ACTIVITY_FACTORS, ACTIVITY_LABELS, GOALS
from .validation import (GENDERS, LIMITS, ValidationError, validate_chat,
                         validate_index, validate_profile)

log = logging.getLogger("diet.api")

MAX_CONTENT_LENGTH = 128 * 1024      # a profile payload is a couple of KB
PLAN_DAYS = 7


# --------------------------------------------------------------------------
# Responses
# --------------------------------------------------------------------------

def ok(payload: Dict, status_code: int = 200):
    body = {"ok": True}
    body.update(payload)
    return jsonify(body), status_code


def fail(code: str, message: str, status_code: int = 400,
         fields: Optional[Dict[str, str]] = None):
    error = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return jsonify({"ok": False, "error": error}), status_code


# --------------------------------------------------------------------------
# Rate limiting (in-process, per IP - enough for a single-node deployment)
# --------------------------------------------------------------------------

class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.per_minute <= 0:
            return True
        now = time.time()
        with self._lock:
            bucket = self._hits[key]
            while bucket and now - bucket[0] > 60:
                bucket.popleft()
            if len(bucket) >= self.per_minute:
                return False
            bucket.append(now)
            if len(self._hits) > 2048:      # crude guard against unbounded growth
                for stale in [k for k, v in self._hits.items() if not v][:512]:
                    del self._hits[stale]
        return True


# --------------------------------------------------------------------------
# Request helpers
# --------------------------------------------------------------------------

class BadRequest(Exception):
    """A malformed request - distinct from a semantically invalid one."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def json_body() -> Dict:
    """Parse the request body. Raises BadRequest on anything unparseable."""
    if not request.data:
        raise BadRequest("Request body is empty. Send a JSON object.")
    data = request.get_json(silent=True)
    if data is None:
        raise BadRequest("Request body is not valid JSON.")
    if not isinstance(data, dict):
        raise BadRequest("Request body must be a JSON object.")
    return data


def profile_and_calc(body: Dict) -> Tuple[Dict, Dict]:
    profile = validate_profile(body.get("profile", body))
    return profile, nutrition.compute(profile)


def _parse_start_date(value) -> Optional[date]:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


# --------------------------------------------------------------------------
# App factory
# --------------------------------------------------------------------------

def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
    app.config["JSON_SORT_KEYS"] = False
    limiter = RateLimiter(settings.rate_limit_per_minute)

    logging.basicConfig(
        level=logging.DEBUG if settings.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # ---------------- CORS ----------------
    @app.after_request
    def add_cors_headers(response):
        origin = request.headers.get("Origin")
        if origin and origin in settings.cors_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Max-Age"] = "600"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.before_request
    def guard():
        if request.method == "OPTIONS":
            return ("", 204)
        if request.path.startswith("/api/") or request.path == "/diet-plan":
            client = request.headers.get("X-Forwarded-For", request.remote_addr or "?")
            if not limiter.allow(client.split(",")[0].strip()):
                return fail("rate_limited",
                            "Too many requests. Please wait a minute and retry.",
                            429)
        return None

    # ---------------- Error handlers ----------------
    @app.errorhandler(BadRequest)
    def handle_bad_request(exc: BadRequest):
        return fail("bad_request", exc.message, 400)

    @app.errorhandler(ValidationError)
    def handle_validation(exc: ValidationError):
        return fail("validation_error",
                    "Some of the details you entered need attention.",
                    422, fields=exc.errors)

    @app.errorhandler(404)
    def handle_404(_exc):
        if request.path.startswith("/api/"):
            return fail("not_found", "No such endpoint: %s" % request.path, 404)
        return fail("not_found", "Not found.", 404)

    @app.errorhandler(405)
    def handle_405(_exc):
        return fail("method_not_allowed",
                    "%s is not allowed on %s." % (request.method, request.path), 405)

    @app.errorhandler(413)
    def handle_413(_exc):
        return fail("payload_too_large", "That request body is too large.", 413)

    @app.errorhandler(Exception)
    def handle_unexpected(exc: Exception):
        # Let Flask's own HTTP exceptions (already handled above) pass through.
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            return fail("http_error", exc.description or "Request failed.",
                        exc.code or 500)
        ref = uuid.uuid4().hex[:8]
        log.exception("Unhandled error [ref=%s] on %s", ref, request.path)
        return fail("server_error",
                    "Something went wrong on our side. Reference %s." % ref, 500)

    # ==================================================================
    # Meta
    # ==================================================================

    @app.get("/api/health")
    def health():
        return ok({"status": "healthy", "ai": ai_service.status()["mode"]})

    @app.get("/api/ai-status")
    def ai_status():
        return ok({"ai": ai_service.status()})

    @app.get("/api/meta")
    def meta():
        """Everything the form needs to build itself. Keeps options in one place."""
        return ok({
            "genders": list(GENDERS),
            "goals": list(GOALS),
            "activity_levels": [{"value": k, "label": ACTIVITY_LABELS[k],
                                 "factor": v}
                                for k, v in ACTIVITY_FACTORS.items()],
            "diets": list(DIET_LEVEL.keys()),
            "cuisines": ["any"] + list(CUISINES),
            "budgets": list(BUDGET_TIERS.keys()),
            "allergens": list(ALLERGENS),
            "limits": LIMITS,
            "meals_per_day": [3, 4, 5, 6],
            "food_count": len(all_foods()),
            "ai": ai_service.status(),
            "disclaimer": ai_service.DISCLAIMER,
        })

    @app.get("/api/foods")
    def foods():
        """The nutrition table, for the food explorer and client-side search."""
        return ok({"foods": [
            {"id": f.id, "name": f.name, "group": f.group, "role": f.role,
             "per_100g": {"calories": f.kcal, "protein": f.protein,
                          "carbs": f.carbs, "fat": f.fat},
             "diet": f.diet, "cuisines": list(f.cuisines),
             "allergens": list(f.allergens), "budget": f.budget, "unit": f.unit}
            for f in all_foods()]})

    # ==================================================================
    # Planning
    # ==================================================================

    @app.post("/api/nutrition")
    def nutrition_only():
        """Targets without a plan - used for the live preview in the form."""
        body = json_body()
        profile, calc = profile_and_calc(body)
        return ok({"profile": profile, "nutrition": calc})

    @app.post("/api/plan")
    def create_plan():
        body = json_body()
        profile, calc = profile_and_calc(body)

        seed = body.get("seed")
        try:
            seed = int(seed) if seed is not None else None
        except (TypeError, ValueError):
            seed = None

        plan = planner.build_plan(profile, calc, days=PLAN_DAYS, seed=seed,
                                  start_date=_parse_start_date(body.get("start_date")))
        grocery = planner.build_grocery_list(plan)

        explanation = {"text": "", "mode": "local"}
        if body.get("explain", True):
            explanation = ai_service.explain_plan(profile, calc, plan)

        return ok({
            "profile": profile,
            "nutrition": calc,
            "plan": plan,
            "grocery_list": grocery,
            "explanation": explanation,
            "ai": ai_service.status(),
            "disclaimer": ai_service.DISCLAIMER,
        })

    @app.post("/api/plan/day")
    def regenerate_day():
        body = json_body()
        profile, calc = profile_and_calc(body)
        day_index = validate_index(body.get("day_index", 0), "day_index",
                                   0, PLAN_DAYS - 1)
        exclude = body.get("exclude_template_ids") or []
        if not isinstance(exclude, list):
            exclude = []
        seed = body.get("seed")
        try:
            seed = int(seed) if seed is not None else None
        except (TypeError, ValueError):
            seed = None

        day = planner.regenerate_day(
            profile, calc, day_index, seed=seed,
            exclude_template_ids=[str(x)[:64] for x in exclude[:50]],
            start_date=_parse_start_date(body.get("start_date")))
        return ok({"day": day})

    @app.post("/api/plan/meal")
    def swap_meal():
        body = json_body()
        profile, calc = profile_and_calc(body)
        day_index = validate_index(body.get("day_index", 0), "day_index",
                                   0, PLAN_DAYS - 1)
        meal_index = validate_index(body.get("meal_index", 0), "meal_index", 0, 5)
        exclude = body.get("exclude_template_ids") or []
        if not isinstance(exclude, list):
            exclude = []

        meal = planner.replace_meal(
            profile, calc, day_index, meal_index,
            exclude_template_ids=[str(x)[:64] for x in exclude[:50]])
        if meal is None:
            return fail("no_alternative",
                        "No alternative meal fits your constraints for that "
                        "slot. Try relaxing a dislike or the budget setting.",
                        409)
        return ok({"meal": meal})

    @app.post("/api/plan/recalculate")
    def recalculate():
        """Recompute a day's totals after client-side edits.

        The client may reorder or swap meals locally; totals must still be
        computed here so the numbers are always server-derived.
        """
        body = json_body()
        day = body.get("day")
        if not isinstance(day, dict) or not isinstance(day.get("meals"), list):
            raise ValidationError({"day": "A day object with a meals array is required."})
        for meal in day["meals"]:
            if not isinstance(meal, dict) or not isinstance(meal.get("items"), list):
                raise ValidationError({"day": "Each meal needs an items array."})
            planner._refresh_meal(meal)
        return ok({"day": planner.finalise_day(day)})

    @app.post("/api/grocery-list")
    def grocery_list():
        body = json_body()
        plan = body.get("plan")
        if not isinstance(plan, dict) or not isinstance(plan.get("days"), list):
            raise ValidationError({"plan": "A plan object with a days array is required."})
        try:
            return ok({"grocery_list": planner.build_grocery_list(plan)})
        except KeyError:
            raise ValidationError({"plan": "The plan contains an unknown food id."})

    @app.post("/api/substitutes")
    def substitutes():
        body = json_body()
        profile = validate_profile(body.get("profile", {}))
        food_id = str(body.get("food_id", ""))[:64]
        if not food_id:
            raise ValidationError({"food_id": "A food_id is required."})
        return ok({"substitutes": planner.suggest_substitutes(food_id, profile)})

    # ==================================================================
    # Assistant
    # ==================================================================

    @app.post("/api/chat")
    def chat():
        body = json_body()
        message = validate_chat(body)
        profile, calc = profile_and_calc(body)
        plan = body.get("plan") if isinstance(body.get("plan"), dict) else None
        result = ai_service.chat(message["message"], message["history"],
                                 profile, calc, plan)
        return ok(result)

    # ==================================================================
    # Legacy endpoint from the original prototype
    # ==================================================================

    @app.post("/diet-plan")
    def legacy_diet_plan():
        """Backwards-compatible with the original prototype's contract.

        Same request shape, same response keys, but the meals are now real
        generated meals instead of hard-coded strings.
        """
        body = json_body()
        profile, calc = profile_and_calc(body)
        plan = planner.build_plan(profile, calc, days=1)
        day = plan["days"][0]

        def meal_text(slot: str) -> str:
            picks = [m for m in day["meals"] if m["slot"] == slot]
            if not picks:
                return ""
            return "; ".join(
                "%s - %s" % (m["name"],
                             ", ".join("%s %s" % (i["portion"], i["name"])
                                       for i in m["items"]))
                for m in picks)

        return ok({
            "calories": calc["daily_calories"],
            "breakfast": meal_text("breakfast"),
            "lunch": meal_text("lunch"),
            "dinner": meal_text("dinner"),
            "snacks": meal_text("snack"),
            "explanation": ("Calories come from a Mifflin-St Jeor BMR of %d "
                            "kcal x an activity factor of %.3f, adjusted for "
                            "your goal. See /api/plan for the full 7-day plan."
                            % (calc["bmr"], calc["activity_factor"])),
            "deprecated": "Use POST /api/plan for the full 7-day response.",
        })

    # ==================================================================
    # Static frontend
    # ==================================================================

    @app.get("/")
    def index():
        return send_from_directory(ROOT, "index.html")

    @app.get("/<path:filename>")
    def static_files(filename: str):
        # The catch-all must never serve files for the API namespace, and it
        # must not swallow "right path, wrong method" into a generic 404.
        if filename.startswith("api/") or filename == "diet-plan":
            adapter = app.url_map.bind("localhost")
            try:
                adapter.match("/" + filename, method="POST")
            except Exception:
                return fail("not_found", "No such endpoint: /%s" % filename, 404)
            return fail("method_not_allowed",
                        "GET is not allowed on /%s. Use POST." % filename, 405)
        # send_from_directory rejects traversal outside ROOT itself.
        return send_from_directory(ROOT, filename)

    return app


app = create_app()
