"""Request validation.

Hand-rolled rather than pydantic/marshmallow: the schema is small, and keeping
the dependency list to (Flask + optionally anthropic) makes the project trivial
to run. `ValidationError` carries per-field messages so the frontend can show
them next to the right input.
"""

from typing import Dict, Iterable, List, Optional, Sequence

from .food_data import ALLERGENS, BUDGET_TIERS, CUISINES, DIET_LEVEL
from .nutrition import ACTIVITY_FACTORS, GOALS

GENDERS = ("male", "female", "other")
DIETS = tuple(DIET_LEVEL.keys())

LIMITS = {
    "age": (13, 100),
    "height_cm": (120, 230),
    "weight_kg": (30, 300),
    "target_weight_kg": (30, 300),
    "meals_per_day": (3, 6),
}

MAX_LIST_ITEMS = 25
MAX_ITEM_LEN = 60
MAX_TEXT_LEN = 500


class ValidationError(Exception):
    def __init__(self, errors: Dict[str, str]):
        super().__init__("Validation failed")
        self.errors = errors


def _num(value, field: str, errors: Dict[str, str],
         required: bool = True, integer: bool = False) -> Optional[float]:
    if value is None or value == "":
        if required:
            errors[field] = "This field is required."
        return None
    if isinstance(value, bool):
        errors[field] = "Must be a number."
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        errors[field] = "Must be a number."
        return None
    if num != num or num in (float("inf"), float("-inf")):
        errors[field] = "Must be a finite number."
        return None
    lo, hi = LIMITS[field]
    if not (lo <= num <= hi):
        errors[field] = "Must be between %g and %g." % (lo, hi)
        return None
    return int(round(num)) if integer else round(num, 1)


def _choice(value, field: str, options: Sequence[str], errors: Dict[str, str],
            default: Optional[str] = None) -> Optional[str]:
    if value in (None, ""):
        if default is not None:
            return default
        errors[field] = "This field is required."
        return None
    text = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    if text not in options:
        errors[field] = "Must be one of: %s." % ", ".join(options)
        return None
    return text


def clean_list(value, allowed: Optional[Iterable[str]] = None) -> List[str]:
    """Normalise a free-text or array field into a short list of clean strings.

    Accepts either a JSON array or a comma-separated string (what the form
    sends). Values are lower-cased, de-duplicated and length-capped; anything
    outside `allowed` is dropped when a whitelist is supplied.
    """
    if value is None:
        return []
    if isinstance(value, str):
        items = [part for part in value.replace("\n", ",").split(",")]
    elif isinstance(value, (list, tuple)):
        items = [str(part) for part in value]
    else:
        return []

    allowed_set = set(allowed) if allowed is not None else None
    out: List[str] = []
    for raw in items:
        item = " ".join(str(raw).strip().lower().split())[:MAX_ITEM_LEN]
        # Strip characters that have no business in a food name.
        item = "".join(ch for ch in item if ch.isalnum() or ch in " -_&'/")
        item = item.strip()
        if not item or item in out:
            continue
        if allowed_set is not None and item not in allowed_set:
            continue
        out.append(item)
        if len(out) >= MAX_LIST_ITEMS:
            break
    return out


def validate_profile(payload) -> Dict:
    """Validate and normalise a user profile. Raises `ValidationError`."""
    if not isinstance(payload, dict):
        raise ValidationError({"_": "Request body must be a JSON object."})

    errors: Dict[str, str] = {}
    profile: Dict = {}

    profile["age"] = _num(payload.get("age"), "age", errors, integer=True)
    profile["height_cm"] = _num(payload.get("height_cm"), "height_cm", errors)
    profile["weight_kg"] = _num(payload.get("weight_kg"), "weight_kg", errors)
    profile["gender"] = _choice(payload.get("gender"), "gender", GENDERS, errors)
    profile["activity_level"] = _choice(
        payload.get("activity_level"), "activity_level",
        tuple(ACTIVITY_FACTORS.keys()), errors, default="moderate")
    profile["goal"] = _choice(payload.get("goal"), "goal", GOALS, errors,
                              default="maintain")
    profile["diet"] = _choice(payload.get("diet"), "diet", DIETS, errors,
                              default="vegetarian")
    profile["cuisine"] = _choice(payload.get("cuisine"), "cuisine",
                                 tuple(CUISINES) + ("any",), errors, default="any")
    profile["budget"] = _choice(payload.get("budget"), "budget",
                                tuple(BUDGET_TIERS.keys()), errors, default="medium")

    target_weight = _num(payload.get("target_weight_kg"), "target_weight_kg",
                         errors, required=False)
    profile["target_weight_kg"] = target_weight

    meals = _num(payload.get("meals_per_day"), "meals_per_day", errors,
                 required=False, integer=True)
    profile["meals_per_day"] = meals or 4

    profile["allergies"] = clean_list(payload.get("allergies"), allowed=ALLERGENS)
    profile["avoid_foods"] = clean_list(payload.get("avoid_foods"))
    profile["dislikes"] = clean_list(payload.get("dislikes"))

    note = payload.get("notes")
    profile["notes"] = (" ".join(str(note).split())[:MAX_TEXT_LEN]) if note else ""

    if errors:
        raise ValidationError(errors)

    # Cross-field checks, only meaningful once the individual fields are valid.
    if target_weight is not None:
        delta = abs(target_weight - profile["weight_kg"])
        if delta > 100:
            errors["target_weight_kg"] = (
                "That is more than 100 kg from your current weight. Please set a "
                "nearer milestone target.")
    if errors:
        raise ValidationError(errors)

    return profile


def validate_chat(payload) -> Dict:
    if not isinstance(payload, dict):
        raise ValidationError({"_": "Request body must be a JSON object."})
    errors: Dict[str, str] = {}

    message = payload.get("message")
    if not isinstance(message, str) or not message.strip():
        errors["message"] = "Please type a question."
    elif len(message) > 1000:
        errors["message"] = "Please keep questions under 1000 characters."
    if errors:
        raise ValidationError(errors)

    history = payload.get("history")
    clean_history = []
    if isinstance(history, list):
        for turn in history[-8:]:
            if not isinstance(turn, dict):
                continue
            role = turn.get("role")
            content = turn.get("content")
            if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                clean_history.append({"role": role, "content": content[:1500]})

    return {"message": " ".join(message.split())[:1000], "history": clean_history}


def validate_index(value, field: str, lo: int, hi: int) -> int:
    try:
        idx = int(value)
    except (TypeError, ValueError):
        raise ValidationError({field: "Must be a whole number."})
    if not (lo <= idx <= hi):
        raise ValidationError({field: "Must be between %d and %d." % (lo, hi)})
    return idx
