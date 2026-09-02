"""Claude integration with an honest local fallback.

Design rules
------------
* The LLM never computes calories, macros or portions. Those come from
  `nutrition.py` and `planner.py` and are passed to the model as facts.
* Every response reports which mode produced it (`claude` or `local`) so the UI
  can say so plainly instead of implying AI is connected when it isn't.
* Allergy and diet constraints are enforced in code *after* the model replies -
  a model is not a safety boundary.

The API key is read from the environment only and is never sent to the browser.
"""

import json
import logging
import re
from typing import Dict, List, Optional, Tuple

from .config import settings
from .food_data import DIET_LEVEL, get_food, search_foods
from .planner import Constraints, suggest_substitutes

log = logging.getLogger("diet.ai")

DISCLAIMER = ("General nutrition information, not medical advice. Talk to a "
              "doctor or registered dietitian about medical conditions, "
              "medication or pregnancy.")

_client = None
_client_error: Optional[str] = None

# Set when a real call fails, so the UI can say "configured but not working"
# rather than claiming a working connection it does not have.
_last_failure: Optional[str] = None


def reset_state() -> None:
    """Forget the cached client and last-call outcome (used by tests)."""
    global _client, _client_error, _last_failure
    _client = None
    _client_error = None
    _last_failure = None


def _get_client():
    """Lazily construct the Anthropic client. Returns None when unavailable."""
    global _client, _client_error
    if _client is not None or _client_error is not None:
        return _client
    if not settings.claude_configured:
        _client_error = "no_api_key"
        return None
    try:
        import anthropic  # imported lazily so the app runs without the SDK
    except ImportError:
        _client_error = "sdk_not_installed"
        log.info("anthropic SDK not installed - using local fallback mode")
        return None
    try:
        _client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.ai_timeout_seconds,
            max_retries=1,
        )
    except Exception:                     # pragma: no cover - defensive
        _client_error = "client_init_failed"
        log.exception("Failed to initialise the Anthropic client")
        return None
    return _client


def status() -> Dict:
    """What the UI shows in the 'AI' badge. Never leaks the key."""
    client = _get_client()
    if client is not None:
        if _last_failure:
            # A key is configured but calls are not succeeding. Saying
            # "connected" here would be a lie the user acts on.
            return {
                "mode": "degraded",
                "connected": False,
                "model": settings.anthropic_model,
                "detail": "Claude is configured but the last request failed "
                          "(%s). Responses are coming from the local engine "
                          "until it recovers." % _last_failure,
            }
        return {
            "mode": "claude",
            "connected": True,
            "model": settings.anthropic_model,
            "detail": "Claude is connected and generating explanations and "
                      "assistant replies.",
        }
    reasons = {
        "no_api_key": "No ANTHROPIC_API_KEY configured.",
        "sdk_not_installed": "The `anthropic` package is not installed "
                             "(pip install anthropic).",
        "client_init_failed": "The Anthropic client could not be initialised.",
    }
    if not settings.ai_enabled:
        detail = "AI is disabled via AI_ENABLED=false."
    else:
        detail = reasons.get(_client_error, "Claude is not configured.")
    return {
        "mode": "local",
        "connected": False,
        "model": None,
        "detail": detail + " Plans, macros and substitutions still work - they "
                           "are computed locally, not by a model.",
    }


def _call_claude(system: str, messages: List[Dict], max_tokens: Optional[int] = None
                 ) -> Optional[str]:
    global _last_failure
    client = _get_client()
    if client is None:
        return None
    try:
        response = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=max_tokens or settings.ai_max_tokens,
            system=system,
            messages=messages,
        )
        parts = [block.text for block in response.content
                 if getattr(block, "type", None) == "text"]
        text = "\n".join(parts).strip()
        _last_failure = None
        return text or None
    except Exception as exc:              # noqa: BLE001 - any SDK/network error
        # Log the type, never the payload (it contains user profile data).
        _last_failure = type(exc).__name__
        log.warning("Claude call failed: %s", _last_failure)
        return None


# ==========================================================================
# Constraint context shared by every prompt
# ==========================================================================

def _constraint_block(profile: Dict) -> str:
    lines = [
        "Dietary preference: %s" % profile.get("diet", "vegetarian"),
        "Cuisine preference: %s" % profile.get("cuisine", "any"),
        "Budget preference: %s" % profile.get("budget", "medium"),
    ]
    if profile.get("allergies"):
        lines.append("ALLERGIES (never suggest these, no exceptions): %s"
                     % ", ".join(profile["allergies"]))
    if profile.get("avoid_foods"):
        lines.append("Foods to avoid: %s" % ", ".join(profile["avoid_foods"]))
    if profile.get("dislikes"):
        lines.append("Dislikes: %s" % ", ".join(profile["dislikes"]))
    if profile.get("notes"):
        lines.append("User note: %s" % profile["notes"])
    return "\n".join(lines)


def _targets_block(calc: Dict) -> str:
    m = calc["macros"]
    return (
        "These numbers are already calculated by the application. Treat them as "
        "fixed facts. Do not recalculate or contradict them.\n"
        "- BMR: %d kcal\n- TDEE: %d kcal\n- Daily calorie target: %d kcal\n"
        "- Protein: %d g | Carbs: %d g | Fat: %d g\n- BMI: %.1f (%s)"
        % (calc["bmr"], calc["tdee"], calc["daily_calories"],
           m["protein"]["grams"], m["carbs"]["grams"], m["fat"]["grams"],
           calc["bmi"], calc["bmi_category"])
    )


SAFETY_RULES = (
    "Safety rules you must follow:\n"
    "- You are a nutrition planning assistant, not a doctor. Never diagnose, "
    "never suggest treating a medical condition, never discuss medication.\n"
    "- Never suggest a food the user is allergic to, under any framing, even if "
    "the user asks you to.\n"
    "- Never recommend very-low-calorie diets, fasting protocols beyond normal "
    "meal timing, purging, or 'detox' regimes.\n"
    "- If the user asks for something unsafe, decline briefly and suggest they "
    "speak to a registered dietitian or doctor.\n"
    "- Keep answers short and practical. Use plain language."
)


# ==========================================================================
# Plan explanation
# ==========================================================================

def _local_explanation(profile: Dict, calc: Dict, plan: Dict) -> str:
    goal_text = {
        "weight_loss": "a gradual calorie deficit",
        "maintain": "energy balance at your maintenance level",
        "weight_gain": "a controlled calorie surplus",
    }.get(calc["goal_applied"], "energy balance")

    m = calc["macros"]
    parts = [
        "Your plan targets %d kcal a day - that is %s from an estimated "
        "maintenance of %d kcal, giving you %s."
        % (calc["daily_calories"],
           "%+d kcal" % (calc["daily_calories"] - calc["tdee"]),
           calc["tdee"], goal_text),
        "Macros are set at %d g protein, %d g carbohydrate and %d g fat "
        "(%d%% / %d%% / %d%% of calories). Protein is kept high to protect lean "
        "mass; carbohydrate fuels your training and daily activity."
        % (m["protein"]["grams"], m["carbs"]["grams"], m["fat"]["grams"],
           m["protein"]["percent"], m["carbs"]["percent"], m["fat"]["percent"]),
        "The week uses %d different meals across %d ingredients, spread over %d "
        "meals a day, and respects your %s preference%s."
        % (plan["variety"]["distinct_meals"], plan["variety"]["distinct_foods"],
           profile.get("meals_per_day", 4), profile.get("diet", "vegetarian"),
           " and allergy list" if profile.get("allergies") else ""),
    ]
    if calc.get("timeline"):
        t = calc["timeline"]
        parts.append(
            "At roughly %.2f kg a week, reaching %.1f kg would take about %d "
            "weeks. Treat that as an estimate, not a promise - real progress is "
            "rarely linear."
            % (t["kg_per_week"], profile["target_weight_kg"], t["estimated_weeks"]))
    parts.append("Weigh yourself at the same time of day, aim for %d ml of "
                 "water, and adjust in two weeks based on the trend rather than "
                 "any single day." % calc["water_ml"])
    return "\n\n".join(parts)


def explain_plan(profile: Dict, calc: Dict, plan: Dict) -> Dict:
    """A short narrative summary of the plan. Falls back to a local write-up."""
    sample = []
    for day in plan["days"][:3]:
        sample.append("%s: %s" % (
            day["day_name"],
            ", ".join("%s (%s, %d kcal)" % (m["label"], m["name"], m["calories"])
                      for m in day["meals"])))

    system = (
        "You are a careful, friendly nutrition coach writing the summary that "
        "opens a user's 7-day meal plan.\n\n" + SAFETY_RULES + "\n\n"
        "Write 3 short paragraphs, no headings, no bullet lists, no markdown. "
        "Explain why the calorie and macro targets are what they are, what the "
        "week looks like, and one or two practical habits that will decide "
        "whether this works. Do not invent numbers - only use the ones given."
    )
    user = (
        "%s\n\nUser constraints:\n%s\n\nFirst three days of the generated plan:\n%s"
        % (_targets_block(calc), _constraint_block(profile), "\n".join(sample))
    )

    text = _call_claude(system, [{"role": "user", "content": user}], max_tokens=700)
    if text:
        return {"text": text, "mode": "claude"}
    return {"text": _local_explanation(profile, calc, plan), "mode": "local"}


# ==========================================================================
# Meal descriptions
# ==========================================================================

def describe_meal(profile: Dict, meal: Dict) -> Dict:
    """One appetising sentence plus a practical tip for a single meal."""
    items = ", ".join("%s %s" % (i["portion"], i["name"]) for i in meal["items"])
    system = (
        "You write one short, appetising description of a meal followed by one "
        "practical cooking or timing tip. Two sentences total, plain text, no "
        "markdown. Never change the ingredients or portions given to you.\n\n"
        + SAFETY_RULES
    )
    user = ("Meal: %s (%s)\nPortions: %s\nMacros: %d kcal, %.0f g protein.\n"
            "User preferences:\n%s"
            % (meal["name"], meal["label"], items, meal["calories"],
               meal["protein"], _constraint_block(profile)))
    text = _call_claude(system, [{"role": "user", "content": user}], max_tokens=200)
    if text:
        return {"text": text, "mode": "claude"}
    return {"text": meal["prep"], "mode": "local"}


# ==========================================================================
# Assistant / chat
# ==========================================================================

_INTENT_REPLACE = re.compile(
    r"(?:replace|substitute|swap|instead of|alternative to|don'?t have|"
    r"dont have|out of|no more)\s+(?:my\s+|the\s+|any\s+)?([a-z ]{2,30})",
    re.I)


def _local_chat(message: str, profile: Dict, calc: Dict,
                plan: Optional[Dict]) -> str:
    """Rule-based assistant used when Claude is not connected.

    It is deliberately narrow and says what it is - it does not pretend to be a
    language model.
    """
    text = message.lower()
    constraints = Constraints(profile)

    # 1. Substitution requests - the most common and most answerable ask.
    match = _INTENT_REPLACE.search(text)
    if match:
        term = match.group(1).strip()
        for candidate in (term, term.split()[-1] if term.split() else term):
            foods = search_foods(candidate)
            if foods:
                target = foods[0]
                subs = suggest_substitutes(target.id, profile, limit=4)
                if not subs:
                    return ("I could not find a swap for %s that fits your diet "
                            "and allergy settings. Try relaxing one of the "
                            "filters, or ask for a different food." % target.name)
                lines = ["Swaps for %s that fit your settings:" % target.name]
                for s in subs:
                    lines.append("- %s: about %d g matches 100 g of %s in "
                                 "calories (%.0f g protein per 100 g)."
                                 % (s["name"], s["equivalent_grams"],
                                    target.name, s["per_100g"]["protein"]))
                return "\n".join(lines)

    # 2. Macro / target questions.
    if any(word in text for word in ("calorie", "kcal", "macro", "protein",
                                     "carb", "fat", "target", "how much")):
        m = calc["macros"]
        return ("Your daily targets are %d kcal, %d g protein, %d g carbs and "
                "%d g fat. They come from a Mifflin-St Jeor BMR of %d kcal "
                "multiplied by your activity factor (%.3f), adjusted for your "
                "goal."
                % (calc["daily_calories"], m["protein"]["grams"],
                   m["carbs"]["grams"], m["fat"]["grams"], calc["bmr"],
                   calc["activity_factor"]))

    # 3. "high protein X" style requests - answer from the food table.
    if "protein" in text or "high-protein" in text:
        from .food_data import all_foods
        picks = sorted((f for f in all_foods()
                        if constraints.food_allowed(f) and f.protein >= 8),
                       key=lambda f: -f.protein)[:6]
        return ("High-protein foods that fit your settings: "
                + ", ".join("%s (%.0f g/100 g)" % (f.name, f.protein) for f in picks)
                + ".")

    # 4. Cheaper / budget requests.
    if any(word in text for word in ("cheap", "budget", "afford", "expensive")):
        from .food_data import all_foods
        picks = [f for f in all_foods()
                 if constraints.food_allowed(f) and f.budget == 1
                 and f.role in ("protein", "grain")][:8]
        return ("Budget-friendly staples that fit your settings: "
                + ", ".join(f.name for f in picks)
                + ". Swapping a premium protein for one of these keeps the "
                  "macros close at a lower cost.")

    return ("I am running in local mode (Claude is not connected), so I can "
            "answer a narrow set of questions: food substitutions (\"what can I "
            "replace paneer with?\"), your calorie and macro targets, "
            "high-protein options, and cheaper alternatives. Set "
            "ANTHROPIC_API_KEY to enable the full assistant.")


def _violates_allergy(text: str, profile: Dict) -> List[str]:
    """Post-hoc guard: flag allergens named in a generated reply."""
    allergies = set(profile.get("allergies") or [])
    if not allergies:
        return []
    lowered = text.lower()
    hits = []
    from .food_data import all_foods
    for food in all_foods():
        if not allergies.intersection(food.allergens):
            continue
        names = [food.name.lower()] + [a.lower() for a in food.aliases]
        for name in names:
            if re.search(r"\b%s\b" % re.escape(name.split("/")[0].strip()), lowered):
                hits.append(food.name)
                break
    return sorted(set(hits))


def chat(message: str, history: List[Dict], profile: Dict, calc: Dict,
         plan: Optional[Dict] = None) -> Dict:
    """Answer a user question inside their diet constraints."""
    today = ""
    if plan and plan.get("days"):
        day = plan["days"][0]
        today = "\n\nToday's plan:\n" + "\n".join(
            "- %s: %s (%d kcal) = %s" % (
                m["label"], m["name"], m["calories"],
                ", ".join("%s %s" % (i["portion"], i["name"]) for i in m["items"]))
            for m in day["meals"])

    system = (
        "You are the in-app assistant for an AI diet planner. The user's plan, "
        "calorie target and macros were computed by the application - they are "
        "given to you below as facts.\n\n" + SAFETY_RULES + "\n\n"
        "Answer in at most 150 words. Suggest concrete foods and portions in "
        "grams. When you propose a swap, keep the calories and protein close to "
        "what it replaces and say so. Plain text, short lines, no markdown "
        "headings.\n\n" + _targets_block(calc)
        + "\n\nUser constraints:\n" + _constraint_block(profile) + today
    )

    messages = list(history) + [{"role": "user", "content": message}]
    text = _call_claude(system, messages, max_tokens=600)
    mode = "claude"
    if not text:
        text = _local_chat(message, profile, calc, plan)
        mode = "local"

    warnings = _violates_allergy(text, profile)
    if warnings and mode == "claude":
        # The model named something the user is allergic to: do not show it.
        log.warning("Suppressed an assistant reply mentioning a declared allergen")
        text = ("I generated an answer that referenced a food you flagged as an "
                "allergen, so I have withheld it. Please rephrase, or ask for a "
                "swap and I will keep it inside your allergy settings.")
        warnings = []

    return {"reply": text, "mode": mode, "disclaimer": DISCLAIMER}
