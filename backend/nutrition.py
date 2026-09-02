"""Deterministic nutrition engine.

Everything in this module is pure arithmetic with documented constants. The LLM
is never asked to compute a calorie or macro target - it only ever *describes*
what this module decided.

Formulas
--------
BMR      Mifflin-St Jeor (1990), the standard for healthy adults.
TDEE     BMR x activity factor.
Target   TDEE +/- a goal adjustment, then clamped by safety floors/ceilings.
Macros   Protein from body weight (adjusted for high BMI), fat as a share of
         calories with a minimum of 0.6 g/kg, carbohydrate as the remainder.
"""

from typing import Dict, List, Optional

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

ACTIVITY_FACTORS = {
    "sedentary": 1.20,      # desk job, little deliberate movement
    "light": 1.375,         # light exercise 1-3 days / week
    "moderate": 1.55,       # moderate exercise 3-5 days / week
    "active": 1.725,        # hard exercise 6-7 days / week
    "very_active": 1.90,    # physical job or two-a-day training
}

ACTIVITY_LABELS = {
    "sedentary": "Sedentary - desk work, little exercise",
    "light": "Lightly active - 1-3 workouts a week",
    "moderate": "Moderately active - 3-5 workouts a week",
    "active": "Very active - 6-7 workouts a week",
    "very_active": "Extremely active - physical job or twice-daily training",
}

GOALS = ("weight_loss", "maintain", "weight_gain")

# Goal adjustment as a share of TDEE, capped in absolute kcal.
GOAL_ADJUSTMENT = {
    "weight_loss": {"pct": -0.20, "cap": -600},
    "maintain":    {"pct": 0.00,  "cap": 0},
    "weight_gain": {"pct": 0.12,  "cap": 400},
}

# Absolute daily-calorie floors. Sustained intake below these is not something
# a self-serve planner should generate.
CALORIE_FLOOR = {"male": 1500, "female": 1200, "other": 1300}
CALORIE_CEILING = 4500

# Macro policy
PROTEIN_G_PER_KG = {"weight_loss": 1.8, "maintain": 1.6, "weight_gain": 1.8}
PROTEIN_G_PER_KG_MAX = 2.2
FAT_CALORIE_SHARE = {"weight_loss": 0.27, "maintain": 0.28, "weight_gain": 0.28}
FAT_MIN_G_PER_KG = 0.6
CARB_MIN_CALORIE_SHARE = 0.30   # never squeeze carbs below this share

KCAL_PER_G = {"protein": 4, "carbs": 4, "fat": 9}

# 1 kg of body fat is conventionally modelled as ~7700 kcal.
KCAL_PER_KG_BODYWEIGHT = 7700

# Healthy BMI band used for context and target-weight sanity checks.
BMI_HEALTHY = (18.5, 24.9)


# --------------------------------------------------------------------------
# Core calculations
# --------------------------------------------------------------------------

def bmi(weight_kg: float, height_cm: float) -> float:
    h = height_cm / 100.0
    return round(weight_kg / (h * h), 1)


def bmi_category(value: float) -> str:
    if value < 18.5:
        return "underweight"
    if value < 25:
        return "healthy"
    if value < 30:
        return "overweight"
    return "obese"


def bmr(weight_kg: float, height_cm: float, age: int, gender: str) -> float:
    """Mifflin-St Jeor. For 'other' we use the midpoint of the two constants."""
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    offset = {"male": 5, "female": -161}.get(gender, -78)
    return base + offset


def tdee(bmr_value: float, activity_level: str) -> float:
    return bmr_value * ACTIVITY_FACTORS.get(activity_level, 1.375)


def ideal_weight_range(height_cm: float) -> Dict[str, float]:
    h = height_cm / 100.0
    return {
        "min": round(BMI_HEALTHY[0] * h * h, 1),
        "max": round(BMI_HEALTHY[1] * h * h, 1),
    }


def _reference_weight(weight_kg: float, height_cm: float) -> float:
    """Weight used for protein/fat targets.

    Prescribing 1.8 g/kg of *actual* body weight to someone with a very high BMI
    over-states protein need, so above BMI 27 we use the weight that would put
    the person at BMI 25 plus a quarter of the excess. Standard adjusted-body-
    weight practice, expressed in BMI terms.
    """
    h = height_cm / 100.0
    weight_at_bmi_25 = 25 * h * h
    if weight_kg <= 27 * h * h:
        return weight_kg
    return weight_at_bmi_25 + 0.25 * (weight_kg - weight_at_bmi_25)


def calorie_target(tdee_value: float, goal: str, gender: str,
                   bmr_value: float) -> Dict[str, object]:
    """Apply the goal adjustment and clamp into a safe band.

    Returns the target plus the raw (unclamped) value and whether clamping
    happened, so the API can be honest about it.
    """
    policy = GOAL_ADJUSTMENT.get(goal, GOAL_ADJUSTMENT["maintain"])
    adjustment = tdee_value * policy["pct"]
    if policy["pct"] < 0:
        adjustment = max(adjustment, policy["cap"])   # cap the deficit
    elif policy["pct"] > 0:
        adjustment = min(adjustment, policy["cap"])   # cap the surplus

    raw = tdee_value + adjustment

    floor = CALORIE_FLOOR.get(gender, CALORIE_FLOOR["other"])
    # Never prescribe below resting metabolic rate either.
    floor = max(floor, round(bmr_value))
    target = min(max(raw, floor), CALORIE_CEILING)

    return {
        "target": int(round(target / 10.0) * 10),
        "raw": int(round(raw)),
        "adjustment": int(round(adjustment)),
        "floor": int(round(floor)),
        "clamped": abs(raw - target) > 1,
    }


def macro_targets(calories: float, weight_kg: float, height_cm: float,
                  goal: str) -> Dict[str, Dict[str, float]]:
    """Split the calorie target into protein / fat / carbohydrate grams."""
    ref_weight = _reference_weight(weight_kg, height_cm)

    protein_g = PROTEIN_G_PER_KG.get(goal, 1.6) * ref_weight
    protein_g = min(protein_g, PROTEIN_G_PER_KG_MAX * ref_weight)
    # Protein should not eat more than 35% of a small calorie budget.
    protein_g = min(protein_g, calories * 0.35 / KCAL_PER_G["protein"])

    fat_g = calories * FAT_CALORIE_SHARE.get(goal, 0.28) / KCAL_PER_G["fat"]
    fat_g = max(fat_g, FAT_MIN_G_PER_KG * ref_weight)

    used = protein_g * KCAL_PER_G["protein"] + fat_g * KCAL_PER_G["fat"]
    carb_cal = calories - used

    # If protein + fat crowded out carbohydrate, claw fat back first.
    min_carb_cal = calories * CARB_MIN_CALORIE_SHARE
    if carb_cal < min_carb_cal:
        deficit_cal = min_carb_cal - carb_cal
        fat_g = max(fat_g - deficit_cal / KCAL_PER_G["fat"],
                    calories * 0.20 / KCAL_PER_G["fat"])
        used = protein_g * KCAL_PER_G["protein"] + fat_g * KCAL_PER_G["fat"]
        carb_cal = max(calories - used, 0)

    carb_g = carb_cal / KCAL_PER_G["carbs"]

    def pack(grams: float, key: str) -> Dict[str, float]:
        kcal = grams * KCAL_PER_G[key]
        return {
            "grams": int(round(grams)),
            "calories": int(round(kcal)),
            "percent": int(round(kcal / calories * 100)) if calories else 0,
        }

    return {
        "protein": pack(protein_g, "protein"),
        "carbs": pack(carb_g, "carbs"),
        "fat": pack(fat_g, "fat"),
    }


def water_target_ml(weight_kg: float, activity_level: str) -> int:
    """~33 ml/kg, plus an allowance for training days. Guidance, not a rule."""
    base = 33 * weight_kg
    extra = {"sedentary": 0, "light": 250, "moderate": 500,
             "active": 750, "very_active": 1000}.get(activity_level, 250)
    return int(round((base + extra) / 50.0) * 50)


# --------------------------------------------------------------------------
# Safety layer
# --------------------------------------------------------------------------

def _weekly_rate(daily_adjustment: float) -> float:
    return abs(daily_adjustment) * 7 / KCAL_PER_KG_BODYWEIGHT


def safety_review(profile: Dict, calc: Dict) -> List[Dict[str, str]]:
    """Return a list of {level, message} notices.

    `level` is one of "info" | "caution" | "warning". Nothing here is medical
    advice; the goal is to refuse to silently produce an implausible plan.
    """
    notices: List[Dict[str, str]] = []
    weight = profile["weight_kg"]
    height = profile["height_cm"]
    age = profile["age"]
    goal = profile["goal"]
    target_weight = profile.get("target_weight_kg")

    b = calc["bmi"]
    cat = bmi_category(b)

    def add(level: str, message: str) -> None:
        notices.append({"level": level, "message": message})

    if cat == "underweight":
        add("caution",
            "Your BMI of %.1f is below the healthy range. If weight loss is the "
            "goal, please talk to a doctor or registered dietitian first." % b)
    elif cat == "obese":
        add("info",
            "Your BMI of %.1f is in the obese range. A gradual, sustained "
            "deficit works better than an aggressive one - and a check-in with "
            "a clinician is worthwhile." % b)

    if age < 18:
        add("caution",
            "Nutrition needs during adolescence are different from adult needs. "
            "This plan is intentionally conservative; please review it with a "
            "paediatrician or dietitian.")
    elif age >= 65:
        add("info",
            "Protein needs often stay high after 65 while calorie needs fall. "
            "The plan reflects that, but a clinician's input is valuable.")

    if calc["calorie_target"]["clamped"]:
        raw = calc["calorie_target"]["raw"]
        tgt = calc["calorie_target"]["target"]
        if raw < tgt:
            add("warning",
                "The requested deficit would have put you at %d kcal/day, below "
                "the safe floor for your profile. The plan uses %d kcal/day "
                "instead." % (raw, tgt))
        else:
            add("info",
                "The calculated surplus was capped at %d kcal/day to keep the "
                "rate of gain reasonable." % tgt)

    if goal == "weight_loss" and cat in ("underweight", "healthy") and b < 20:
        add("caution",
            "You are already at a healthy weight. Consider a body-composition "
            "goal (maintain calories, raise protein and train) rather than a "
            "calorie deficit.")

    if target_weight:
        target_bmi = bmi(target_weight, height)
        delta = target_weight - weight
        if target_bmi < 17.5:
            add("warning",
                "A target weight of %.1f kg puts your BMI at %.1f, which is "
                "clinically underweight. The plan will not chase that number; "
                "please seek professional guidance."
                % (target_weight, target_bmi))
        elif target_bmi > 32 and delta > 0:
            add("caution",
                "A target weight of %.1f kg (BMI %.1f) is above the healthy "
                "range. Consider a lean-gain target instead."
                % (target_weight, target_bmi))
        if goal == "weight_loss" and delta > 0:
            add("info",
                "Your target weight is above your current weight but your goal "
                "is weight loss. Double-check the goal setting.")
        elif goal == "weight_gain" and delta < 0:
            add("info",
                "Your target weight is below your current weight but your goal "
                "is weight gain. Double-check the goal setting.")

    rate = _weekly_rate(calc["calorie_target"]["target"] - calc["tdee"])
    if rate > 1.0:
        add("caution",
            "This works out to roughly %.1f kg per week, which is faster than "
            "the commonly recommended 0.25-0.75 kg. Progress slower if you feel "
            "fatigued." % rate)

    return notices


def timeline(weight_kg: float, target_weight_kg: Optional[float],
             daily_delta: float) -> Optional[Dict[str, object]]:
    """Rough time-to-target estimate. Deliberately labelled as an estimate."""
    if not target_weight_kg or abs(daily_delta) < 50:
        return None
    change = target_weight_kg - weight_kg
    if abs(change) < 0.5:
        return None
    if (change < 0) != (daily_delta < 0):
        return None  # goal and adjustment point in opposite directions
    weekly = _weekly_rate(daily_delta)
    if weekly <= 0:
        return None
    weeks = abs(change) / weekly
    return {
        "kg_to_change": round(change, 1),
        "kg_per_week": round(weekly, 2),
        "estimated_weeks": int(round(weeks)),
    }


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------

def compute(profile: Dict) -> Dict:
    """Full deterministic nutrition calculation for a validated profile."""
    weight = profile["weight_kg"]
    height = profile["height_cm"]
    age = profile["age"]
    gender = profile["gender"]
    activity = profile["activity_level"]
    goal = profile["goal"]

    bmr_value = bmr(weight, height, age, gender)
    tdee_value = tdee(bmr_value, activity)

    # Adolescents never get a deliberate deficit from this tool.
    effective_goal = "maintain" if (age < 18 and goal == "weight_loss") else goal

    cal = calorie_target(tdee_value, effective_goal, gender, bmr_value)
    macros = macro_targets(cal["target"], weight, height, effective_goal)

    calc = {
        "bmr": int(round(bmr_value)),
        "tdee": int(round(tdee_value)),
        "activity_factor": ACTIVITY_FACTORS.get(activity, 1.375),
        "bmi": bmi(weight, height),
        "bmi_category": bmi_category(bmi(weight, height)),
        "ideal_weight_range": ideal_weight_range(height),
        "calorie_target": cal,
        "daily_calories": cal["target"],
        "macros": macros,
        "water_ml": water_target_ml(weight, activity),
        "goal_applied": effective_goal,
        "formula": "Mifflin-St Jeor BMR x activity factor, goal-adjusted",
    }
    calc["timeline"] = timeline(weight, profile.get("target_weight_kg"),
                                cal["target"] - tdee_value)
    calc["notices"] = safety_review(profile, calc)
    return calc
