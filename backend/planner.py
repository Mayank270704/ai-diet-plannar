"""Meal planning engine.

Given a validated profile and the deterministic nutrition targets, this module
builds a structured 7-day plan:

1. **Filter**  - drop every template that breaks a hard constraint (diet level,
   allergen, avoided food, budget ceiling).
2. **Score**   - rank the survivors on cuisine fit, macro fit, budget and how
   recently they were used, so the week has variety.
3. **Portion** - scale each template's components to hit that meal's calorie and
   protein target, respecting each component's min/max window.
4. **Total**   - sum the actual portions. The totals shown to the user are
   always computed from the portions, never asserted by a model.

Everything is seeded, so "regenerate" produces a genuinely different plan while
the same seed always reproduces the same one.
"""

import hashlib
import random
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .food_data import (BUDGET_TIERS, DIET_LEVEL, Food, get_food, search_foods)
from .meal_templates import MealTemplate, all_templates, templates_for_slot

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
             "Saturday", "Sunday"]

# Share of the daily calorie budget per meal, by meals-per-day setting.
MEAL_SPLITS: Dict[int, List[Tuple[str, str, str, float]]] = {
    # (slot, label, suggested time, share)
    3: [
        ("breakfast", "Breakfast", "08:00", 0.30),
        ("lunch", "Lunch", "13:00", 0.40),
        ("dinner", "Dinner", "20:00", 0.30),
    ],
    4: [
        ("breakfast", "Breakfast", "08:00", 0.27),
        ("lunch", "Lunch", "13:00", 0.33),
        ("snack", "Evening Snack", "17:00", 0.13),
        ("dinner", "Dinner", "20:00", 0.27),
    ],
    5: [
        ("breakfast", "Breakfast", "08:00", 0.24),
        ("snack", "Mid-Morning Snack", "11:00", 0.10),
        ("lunch", "Lunch", "13:00", 0.30),
        ("snack", "Evening Snack", "17:00", 0.11),
        ("dinner", "Dinner", "20:00", 0.25),
    ],
    6: [
        ("breakfast", "Breakfast", "08:00", 0.22),
        ("snack", "Mid-Morning Snack", "11:00", 0.09),
        ("lunch", "Lunch", "13:00", 0.27),
        ("snack", "Evening Snack", "17:00", 0.10),
        ("dinner", "Dinner", "20:00", 0.23),
        ("snack", "Light Bedtime Snack", "21:30", 0.09),
    ],
}

BUDGET_CEILING = {"low": 2, "medium": 3, "high": 3}

# Foods that only make sense in whole units.
WHOLE_PIECE_FOODS = {"egg", "egg_white", "banana", "apple", "orange"}


# ==========================================================================
# Constraints
# ==========================================================================

class Constraints:
    """Resolved, reusable view of everything the user rules out."""

    def __init__(self, profile: Dict):
        self.diet = profile.get("diet", "vegetarian")
        self.diet_level = DIET_LEVEL.get(self.diet, 1)
        self.allergies: Set[str] = set(profile.get("allergies") or [])
        self.cuisine = profile.get("cuisine", "any")
        self.budget = profile.get("budget", "medium")
        self.budget_ceiling = BUDGET_CEILING.get(self.budget, 3)

        self.avoid_terms: List[str] = list(profile.get("avoid_foods") or [])
        self.dislike_terms: List[str] = list(profile.get("dislikes") or [])
        self.avoid_food_ids = self._resolve(self.avoid_terms)
        self.dislike_food_ids = self._resolve(self.dislike_terms)

    @staticmethod
    def _resolve(terms: Sequence[str]) -> Set[str]:
        ids: Set[str] = set()
        for term in terms:
            for food in search_foods(term):
                ids.add(food.id)
        return ids

    def food_allowed(self, food: Food, *, soft: bool = True) -> bool:
        if DIET_LEVEL[food.diet] > self.diet_level:
            return False
        if self.allergies.intersection(food.allergens):
            return False
        if food.id in self.avoid_food_ids:
            return False
        if soft and food.id in self.dislike_food_ids:
            return False
        return True

    def template_allowed(self, tpl: MealTemplate, *, soft: bool = True) -> bool:
        if DIET_LEVEL[tpl.diet] > self.diet_level:
            return False
        if self.allergies.intersection(tpl.allergens):
            return False
        if tpl.food_ids & self.avoid_food_ids:
            return False
        if tpl.budget > self.budget_ceiling:
            return False
        if soft and (tpl.food_ids & self.dislike_food_ids):
            return False
        return True

    def describe(self) -> Dict:
        return {
            "diet": self.diet,
            "allergies": sorted(self.allergies),
            "avoid_foods": self.avoid_terms,
            "dislikes": self.dislike_terms,
            "cuisine": self.cuisine,
            "budget": self.budget,
        }


def candidate_templates(slot: str, constraints: Constraints) -> Tuple[List[MealTemplate], bool]:
    """Templates usable for a slot. Falls back to relaxing dislikes (only) when
    hard constraints leave too few options. Allergies are never relaxed."""
    pool = [t for t in templates_for_slot(slot) if constraints.template_allowed(t)]
    relaxed = False
    if len(pool) < 3:
        pool = [t for t in templates_for_slot(slot)
                if constraints.template_allowed(t, soft=False)]
        relaxed = True
    if len(pool) < 2:
        # Last resort: ignore the budget ceiling too, still never allergens/diet.
        pool = [t for t in templates_for_slot(slot)
                if DIET_LEVEL[t.diet] <= constraints.diet_level
                and not constraints.allergies.intersection(t.allergens)
                and not (t.food_ids & constraints.avoid_food_ids)]
        relaxed = True
    return pool, relaxed


# ==========================================================================
# Portion scaling
# ==========================================================================

def _round_portion(food: Food, grams: float) -> float:
    if food.piece_g:
        step = food.piece_g if food.id in WHOLE_PIECE_FOODS else food.piece_g / 2.0
        rounded = round(grams / step) * step
        return max(step, rounded)
    if grams < 20:
        return max(1.0, round(grams))
    return max(5.0, round(grams / 5.0) * 5.0)


def _totals(items: List[Dict]) -> Dict[str, float]:
    return {
        "calories": sum(i["calories"] for i in items),
        "protein": sum(i["protein"] for i in items),
        "carbs": sum(i["carbs"] for i in items),
        "fat": sum(i["fat"] for i in items),
    }


def portion_text(food: Food, grams: float) -> str:
    """Human-friendly portion, e.g. '2 rotis (80 g)' or '150 ml'."""
    unit = food.unit
    if food.piece_g:
        pieces = grams / food.piece_g
        if abs(pieces - round(pieces)) < 0.01:
            count = int(round(pieces))
        else:
            count = round(pieces * 2) / 2
        label = food.piece_name if count == 1 else food.piece_name + "s"
        return "%g %s (%g %s)" % (count, label, round(grams), unit)
    if grams >= 1000:
        return "%.1f %s" % (grams / 1000.0, "kg" if unit == "g" else "l")
    return "%g %s" % (round(grams), unit)


def scale_meal(tpl: MealTemplate, kcal_target: float,
               protein_target: float) -> List[Dict]:
    """Scale a template's components to land near the calorie/protein target."""
    comps = list(tpl.components)
    foods = {c.food_id: get_food(c.food_id) for c in comps}

    base_kcal = sum(foods[c.food_id].kcal * c.base_g / 100.0 for c in comps)
    if base_kcal <= 0:
        base_kcal = 1.0

    factor = max(0.45, min(2.6, kcal_target / base_kcal))
    grams: Dict[str, float] = {}
    for c in comps:
        if c.scalable:
            g = c.base_g * factor
        else:
            # Oils and condiments move a little, not proportionally.
            g = c.base_g * (1 + (factor - 1) * 0.35)
        grams[c.food_id] = min(max(g, c.min_g), c.max_g)

    def current_kcal() -> float:
        return sum(foods[fid].kcal * g / 100.0 for fid, g in grams.items())

    # Redistribute the residual across components that still have headroom.
    for _ in range(8):
        residual = kcal_target - current_kcal()
        if abs(residual) < 12:
            break
        movable = [c for c in comps if c.scalable and
                   ((residual > 0 and grams[c.food_id] < c.max_g - 0.5) or
                    (residual < 0 and grams[c.food_id] > c.min_g + 0.5))]
        if not movable:
            break
        weight_total = sum(foods[c.food_id].kcal * grams[c.food_id] for c in movable)
        if weight_total <= 0:
            break
        for c in movable:
            food = foods[c.food_id]
            if food.kcal <= 0:
                continue
            share = (food.kcal * grams[c.food_id]) / weight_total
            delta_g = residual * share / (food.kcal / 100.0)
            grams[c.food_id] = min(max(grams[c.food_id] + delta_g, c.min_g), c.max_g)

    # Protein top-up: nudge the protein component up, pay for it from the grain.
    protein_now = sum(foods[fid].protein * g / 100.0 for fid, g in grams.items())
    pc = tpl.protein_component()
    if pc and protein_target > 0 and protein_now < protein_target * 0.88:
        food = foods[pc.food_id]
        if food.protein > 0:
            need = protein_target * 0.95 - protein_now
            # The extra protein has to be paid for out of the carbohydrate and
            # fat carriers, or the meal blows past its calorie target. Only buy
            # as much as those carriers can actually refund.
            carriers = [c for c in comps
                        if c.scalable and c.food_id != pc.food_id
                        and get_food(c.food_id).role in ("grain", "fruit", "fat")]
            refundable_kcal = sum(
                max(0.0, grams[c.food_id] - c.min_g) * foods[c.food_id].kcal / 100.0
                for c in carriers)
            extra_g = min(need / (food.protein / 100.0),
                          pc.max_g - grams[pc.food_id],
                          refundable_kcal / (food.kcal / 100.0) if food.kcal else 0.0)
            if extra_g > 1:
                grams[pc.food_id] += extra_g
                added_kcal = food.kcal * extra_g / 100.0
                for c in carriers:
                    if added_kcal <= 0:
                        break
                    cf = foods[c.food_id]
                    if cf.kcal <= 0:
                        continue
                    removable_g = max(0.0, grams[c.food_id] - c.min_g)
                    cut_g = min(removable_g, added_kcal / (cf.kcal / 100.0))
                    grams[c.food_id] -= cut_g
                    added_kcal -= cf.kcal * cut_g / 100.0

    items: List[Dict] = []
    for c in comps:
        food = foods[c.food_id]
        g = _round_portion(food, grams[c.food_id])
        item = {
            "food_id": food.id,
            "name": food.name,
            "grams": round(g, 1),
            "unit": food.unit,
            "group": food.group,
            "role": food.role,
            "min_g": c.min_g,
            "max_g": c.max_g,
            "scalable": c.scalable,
        }
        items.append(_recompute_item(item))
    return items


def _recompute_item(item: Dict) -> Dict:
    """Refresh an item's portion text and macros from its `grams`."""
    food = get_food(item["food_id"])
    macros = food.macros_for(item["grams"])
    item["portion"] = portion_text(food, item["grams"])
    item["calories"] = round(macros["calories"], 1)
    item["protein"] = round(macros["protein"], 1)
    item["carbs"] = round(macros["carbs"], 1)
    item["fat"] = round(macros["fat"], 1)
    return item


def _refresh_meal(meal: Dict) -> Dict:
    totals = _totals(meal["items"])
    meal["calories"] = int(round(totals["calories"]))
    meal["protein"] = round(totals["protein"], 1)
    meal["carbs"] = round(totals["carbs"], 1)
    meal["fat"] = round(totals["fat"], 1)
    return meal


def build_meal(tpl: MealTemplate, slot: str, label: str, time: str,
               kcal_target: float, protein_target: float,
               meal_id: str) -> Dict:
    items = scale_meal(tpl, kcal_target, protein_target)
    totals = _totals(items)
    return {
        "id": meal_id,
        "slot": slot,
        "label": label,
        "time": time,
        "template_id": tpl.id,
        "name": tpl.name,
        "cuisines": list(tpl.cuisines),
        "tags": list(tpl.tags),
        "prep": tpl.prep,
        "items": items,
        "target_calories": int(round(kcal_target)),
        "calories": int(round(totals["calories"])),
        "protein": round(totals["protein"], 1),
        "carbs": round(totals["carbs"], 1),
        "fat": round(totals["fat"], 1),
    }


# ==========================================================================
# Day-level protein rebalancing
# ==========================================================================

# Protein top-ups, whole foods first and supplements last. The second value is
# the largest sensible single-day addition of that food.
PROTEIN_TOPUPS = [
    ("paneer", 100), ("egg", 100), ("chicken_breast", 130), ("greek_yogurt", 200),
    ("soya_chunks", 130), ("tofu", 160), ("roasted_chana", 50), ("curd", 200),
    ("sprouts_moong", 150), ("tuna_canned", 100), ("lentils_brown", 180),
    ("milk_toned", 250), ("whey_protein", 35),
]

# Energy-dense additions used when the template windows cannot reach a large
# calorie target (common for weight-gain profiles).
ENERGY_TOPUPS = [
    ("peanuts", 40), ("almonds", 40), ("peanut_butter", 40), ("dates", 60),
    ("cashews", 40), ("walnuts", 30), ("banana", 118), ("milk_toned", 250),
    ("coconut_grated", 40), ("bread_wholewheat", 60), ("rice_white", 150),
    ("roti", 80), ("olive_oil", 10), ("mustard_oil", 10),
]

TOPUP_NOTE = "top-up to hit the daily target"


def _trim_calories(day: Dict, excess_kcal: float) -> None:
    """Shave `excess_kcal` off the day's carb/fat carriers, respecting minimums."""
    carriers = [item for meal in day["meals"] for item in meal["items"]
                if item.get("scalable", True)
                and item.get("role") in ("grain", "fruit", "fat")
                and item["grams"] > item.get("min_g", 0)]
    for _ in range(4):
        if excess_kcal <= 5 or not carriers:
            return
        headroom = sum((i["grams"] - i.get("min_g", 0)) * get_food(i["food_id"]).kcal / 100.0
                       for i in carriers)
        if headroom <= 0:
            return
        share = min(1.0, excess_kcal / headroom)
        for item in carriers:
            food = get_food(item["food_id"])
            if food.kcal <= 0:
                continue
            cut_g = (item["grams"] - item.get("min_g", 0)) * share
            new_g = _round_portion(food, max(item.get("min_g", 0),
                                             item["grams"] - cut_g))
            excess_kcal -= (item["grams"] - new_g) * food.kcal / 100.0
            item["grams"] = round(new_g, 1)
            _recompute_item(item)
        carriers = [i for i in carriers if i["grams"] > i.get("min_g", 0)]


def _add_to_meal(day: Dict, food: Food, grams: float, max_g: float,
                 prefer: str = "protein") -> float:
    """Add (or grow) a portion of `food` in the most suitable meal.

    Returns the grams actually added.
    """
    if not day["meals"] or grams <= 0:
        return 0.0
    if prefer == "protein":
        host = min(day["meals"], key=lambda m: m["protein"])
    else:
        host = min(day["meals"], key=lambda m: m["calories"])

    existing = next((i for i in host["items"] if i["food_id"] == food.id), None)
    if existing:
        room = max(0.0, max(existing.get("max_g", 0), max_g) - existing["grams"])
        grams = min(grams, room)
        if grams <= 0:
            return 0.0
        existing["grams"] = round(existing["grams"] + grams, 1)
        existing["max_g"] = max(existing.get("max_g", 0), existing["grams"])
        _recompute_item(existing)
    else:
        host["items"].append(_recompute_item({
            "food_id": food.id, "name": food.name, "grams": round(grams, 1),
            "unit": food.unit, "group": food.group, "role": food.role,
            "min_g": 0.0, "max_g": max_g, "scalable": True, "note": TOPUP_NOTE,
        }))
    _refresh_meal(host)
    return grams


def _trimmable_kcal(day: Dict) -> float:
    """How many calories the day's carb/fat carriers could still give back."""
    return sum((i["grams"] - i.get("min_g", 0)) * get_food(i["food_id"]).kcal / 100.0
               for meal in day["meals"] for i in meal["items"]
               if i.get("scalable", True)
               and i.get("role") in ("grain", "fruit", "fat")
               and i["grams"] > i.get("min_g", 0))


def rebalance_day(day: Dict, constraints: Constraints) -> Dict:
    """Close the gap between what the templates produced and the day's targets.

    Templates alone often land short of an ambitious protein target (especially
    on plant-based diets) or of a large calorie target (weight gain). Rather
    than quietly under-delivering, we add real portions of constraint-safe
    foods, then reconcile calories by trimming the day's carb/fat carriers.
    Allergies, diet level and avoided foods are respected throughout.
    """
    if not day["meals"]:
        return finalise_day(day)

    protein_target = day["macro_target"]["protein"]
    calorie_target = day["calorie_target"]

    def day_calories() -> float:
        return sum(m["calories"] for m in day["meals"])

    # --- 1. protein -------------------------------------------------------
    # A top-up may only spend calories the day can still absorb: the headroom
    # under the target plus whatever the carb/fat carriers can give back.
    for food_id, max_g in PROTEIN_TOPUPS:
        current = sum(m["protein"] for m in day["meals"])
        deficit = protein_target * 0.95 - current
        if deficit <= 3:
            break
        food = get_food(food_id)
        if not constraints.food_allowed(food) or food.protein <= 0:
            continue
        budget_kcal = (calorie_target * 1.02 - day_calories()) + _trimmable_kcal(day)
        if budget_kcal <= 40:
            break
        grams = min(max_g,
                    deficit / (food.protein / 100.0),
                    budget_kcal / (food.kcal / 100.0) if food.kcal else max_g)
        grams = _round_portion(food, grams)
        if food.protein * grams / 100.0 < 3:
            continue
        _add_to_meal(day, food, grams, max_g, prefer="protein")

    # --- 2. calories ------------------------------------------------------

    gap = calorie_target - day_calories()
    if gap > calorie_target * 0.04:
        for food_id, max_g in ENERGY_TOPUPS:
            gap = calorie_target - day_calories()
            if gap <= calorie_target * 0.03:
                break
            food = get_food(food_id)
            if not constraints.food_allowed(food) or food.kcal <= 0:
                continue
            grams = _round_portion(food, min(max_g, gap / (food.kcal / 100.0)))
            if food.kcal * grams / 100.0 < 30:
                continue
            _add_to_meal(day, food, grams, max_g, prefer="calories")

    excess = day_calories() - calorie_target
    if excess > calorie_target * 0.02:
        _trim_calories(day, excess)

    for meal in day["meals"]:
        _refresh_meal(meal)
    return finalise_day(day)


# ==========================================================================
# Selection & scoring
# ==========================================================================

def _score(tpl: MealTemplate, constraints: Constraints, kcal_target: float,
           usage: Dict[str, int], yesterday_foods: Set[str],
           day_foods: Set[str]) -> float:
    score = 10.0

    if constraints.cuisine != "any":
        score += 4.0 if constraints.cuisine in tpl.cuisines else -1.5

    # Budget fit: prefer cheaper templates on a low budget.
    preferred = BUDGET_TIERS.get(constraints.budget, 2)
    score -= 1.2 * max(0, tpl.budget - preferred)

    # Variety.
    score -= 4.5 * usage.get(tpl.id, 0)
    overlap_yesterday = len(tpl.food_ids & yesterday_foods)
    score -= 0.6 * overlap_yesterday
    score -= 2.0 * len(tpl.food_ids & day_foods)

    # Soft dislike penalty (only reachable when the pool had to be relaxed).
    if tpl.food_ids & constraints.dislike_food_ids:
        score -= 6.0

    # Reachability: a template whose window cannot span the target is a poor fit.
    lo = sum(get_food(c.food_id).kcal * c.min_g / 100.0 for c in tpl.components)
    hi = sum(get_food(c.food_id).kcal * c.max_g / 100.0 for c in tpl.components)
    if kcal_target < lo:
        score -= (lo - kcal_target) / 40.0
    elif kcal_target > hi:
        score -= (kcal_target - hi) / 40.0

    return score


def pick_template(pool: List[MealTemplate], constraints: Constraints,
                  kcal_target: float, usage: Dict[str, int],
                  yesterday_foods: Set[str], day_foods: Set[str],
                  rng: random.Random,
                  exclude: Optional[Set[str]] = None) -> Optional[MealTemplate]:
    exclude = exclude or set()
    options = [t for t in pool if t.id not in exclude] or list(pool)
    if not options:
        return None
    scored = sorted(
        ((_score(t, constraints, kcal_target, usage, yesterday_foods, day_foods), t)
         for t in options),
        key=lambda pair: pair[0], reverse=True)
    # Sample from the strongest few so plans vary without becoming random.
    top = scored[:max(3, min(6, len(scored)))]
    weights = [max(0.6, s - top[-1][0] + 1.0) for s, _ in top]
    return rng.choices([t for _, t in top], weights=weights, k=1)[0]


# ==========================================================================
# Plan assembly
# ==========================================================================

def profile_seed(profile: Dict, salt: str = "") -> int:
    key = "|".join(str(profile.get(k)) for k in sorted(profile)) + "|" + salt
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:12], 16)


def meal_targets(calc: Dict, meals_per_day: int) -> List[Dict]:
    split = MEAL_SPLITS.get(meals_per_day, MEAL_SPLITS[4])
    calories = calc["daily_calories"]
    protein = calc["macros"]["protein"]["grams"]
    out = []
    for slot, label, time, share in split:
        out.append({
            "slot": slot,
            "label": label,
            "time": time,
            "share": share,
            "calories": calories * share,
            "protein": protein * share,
        })
    return out


def build_day(profile: Dict, calc: Dict, constraints: Constraints,
              day_index: int, rng: random.Random,
              usage: Optional[Dict[str, int]] = None,
              yesterday_foods: Optional[Set[str]] = None,
              start_date: Optional[date] = None) -> Dict:
    usage = usage if usage is not None else {}
    yesterday_foods = yesterday_foods or set()
    targets = meal_targets(calc, profile.get("meals_per_day", 4))

    meals: List[Dict] = []
    day_foods: Set[str] = set()
    day_template_ids: Set[str] = set()

    for i, target in enumerate(targets):
        pool, relaxed = candidate_templates(target["slot"], constraints)
        tpl = pick_template(pool, constraints, target["calories"], usage,
                            yesterday_foods, day_foods, rng,
                            exclude=day_template_ids)
        if tpl is None:
            continue
        meal = build_meal(tpl, target["slot"], target["label"], target["time"],
                          target["calories"], target["protein"],
                          meal_id="d%d-m%d" % (day_index, i))
        meal["constraints_relaxed"] = relaxed
        meals.append(meal)
        usage[tpl.id] = usage.get(tpl.id, 0) + 1
        day_template_ids.add(tpl.id)
        day_foods |= tpl.food_ids

    day_date = (start_date or date.today()) + timedelta(days=day_index)
    return rebalance_day({
        "index": day_index,
        "day_name": DAY_NAMES[day_index % 7],
        "date": day_date.isoformat(),
        "calorie_target": calc["daily_calories"],
        "macro_target": {
            "protein": calc["macros"]["protein"]["grams"],
            "carbs": calc["macros"]["carbs"]["grams"],
            "fat": calc["macros"]["fat"]["grams"],
        },
        "meals": meals,
    }, constraints)


def finalise_day(day: Dict) -> Dict:
    """Recompute a day's totals from its meals. Call after any mutation."""
    totals = {
        "calories": sum(m["calories"] for m in day["meals"]),
        "protein": sum(m["protein"] for m in day["meals"]),
        "carbs": sum(m["carbs"] for m in day["meals"]),
        "fat": sum(m["fat"] for m in day["meals"]),
    }
    target = day["calorie_target"] or 1
    day["totals"] = {
        "calories": int(round(totals["calories"])),
        "protein": round(totals["protein"], 1),
        "carbs": round(totals["carbs"], 1),
        "fat": round(totals["fat"], 1),
    }
    protein_target = day.get("macro_target", {}).get("protein") or 0
    day["accuracy"] = {
        "calorie_diff": int(round(totals["calories"] - target)),
        "calorie_percent": int(round(totals["calories"] / target * 100)),
        "protein_percent": (int(round(totals["protein"] / protein_target * 100))
                            if protein_target else None),
    }
    return day


def build_plan(profile: Dict, calc: Dict, days: int = 7,
               seed: Optional[int] = None,
               start_date: Optional[date] = None) -> Dict:
    constraints = Constraints(profile)
    seed = seed if seed is not None else profile_seed(profile)
    rng = random.Random(seed)

    usage: Dict[str, int] = {}
    plan_days: List[Dict] = []
    yesterday_foods: Set[str] = set()

    for i in range(days):
        day = build_day(profile, calc, constraints, i, rng, usage,
                        yesterday_foods, start_date)
        plan_days.append(day)
        yesterday_foods = {item["food_id"]
                           for meal in day["meals"] for item in meal["items"]}

    return {
        "seed": seed,
        "days": plan_days,
        "constraints": constraints.describe(),
        "variety": {
            "distinct_meals": len(usage),
            "distinct_foods": len({item["food_id"] for d in plan_days
                                   for m in d["meals"] for item in m["items"]}),
        },
    }


def regenerate_day(profile: Dict, calc: Dict, day_index: int,
                   seed: Optional[int] = None,
                   exclude_template_ids: Optional[Sequence[str]] = None,
                   start_date: Optional[date] = None) -> Dict:
    constraints = Constraints(profile)
    seed = seed if seed is not None else profile_seed(profile, "day%d" % day_index)
    rng = random.Random(seed)
    usage = {tid: 1 for tid in (exclude_template_ids or [])}
    return build_day(profile, calc, constraints, day_index, rng, usage,
                     set(), start_date)


def replace_meal(profile: Dict, calc: Dict, day_index: int, meal_index: int,
                 exclude_template_ids: Optional[Sequence[str]] = None,
                 seed: Optional[int] = None) -> Optional[Dict]:
    """Generate an alternative for one meal slot, honouring every constraint."""
    constraints = Constraints(profile)
    targets = meal_targets(calc, profile.get("meals_per_day", 4))
    if not (0 <= meal_index < len(targets)):
        return None
    target = targets[meal_index]

    seed = seed if seed is not None else profile_seed(
        profile, "swap%d-%d-%s" % (day_index, meal_index,
                                   ",".join(exclude_template_ids or [])))
    rng = random.Random(seed)

    pool, relaxed = candidate_templates(target["slot"], constraints)
    exclude = set(exclude_template_ids or [])
    tpl = pick_template(pool, constraints, target["calories"], {}, set(), set(),
                        rng, exclude=exclude)
    if tpl is None:
        return None
    meal = build_meal(tpl, target["slot"], target["label"], target["time"],
                      target["calories"], target["protein"],
                      meal_id="d%d-m%d" % (day_index, meal_index))
    meal["constraints_relaxed"] = relaxed
    return meal


# ==========================================================================
# Grocery list
# ==========================================================================

def _quantity_text(food: Food, grams: float) -> str:
    if food.piece_g:
        pieces = grams / food.piece_g
        count = int(round(pieces)) if pieces >= 1 else 1
        label = food.piece_name if count == 1 else food.piece_name + "s"
        return "%d %s (~%g %s)" % (count, label, round(grams), food.unit)
    if grams >= 1000:
        return "%.1f %s" % (grams / 1000.0, "kg" if food.unit == "g" else "l")
    return "%g %s" % (round(grams / 5.0) * 5, food.unit)


def build_grocery_list(plan: Dict) -> Dict:
    """Consolidate every portion in the plan into one shopping list."""
    totals: Dict[str, float] = {}
    day_count: Dict[str, Set[int]] = {}

    for day in plan.get("days", []):
        for meal in day.get("meals", []):
            for item in meal.get("items", []):
                fid = item["food_id"]
                totals[fid] = totals.get(fid, 0.0) + float(item["grams"])
                day_count.setdefault(fid, set()).add(day["index"])

    groups: Dict[str, List[Dict]] = {}
    for fid, grams in totals.items():
        food = get_food(fid)
        groups.setdefault(food.group, []).append({
            "food_id": fid,
            "name": food.name,
            "total_grams": round(grams, 1),
            "quantity": _quantity_text(food, grams),
            "used_on_days": sorted(day_count[fid]),
            "budget": food.budget,
        })

    from .food_data import GROCERY_GROUPS
    ordered = []
    for group in GROCERY_GROUPS:
        if group in groups:
            ordered.append({
                "group": group,
                "items": sorted(groups[group], key=lambda i: -i["total_grams"]),
            })
    # Any group not in the canonical order (defensive).
    for group, items in groups.items():
        if group not in [g["group"] for g in ordered]:
            ordered.append({"group": group, "items": items})

    return {
        "groups": ordered,
        "item_count": len(totals),
        "days_covered": len(plan.get("days", [])),
    }


# ==========================================================================
# Substitution suggestions (used by the assistant's local mode)
# ==========================================================================

def suggest_substitutes(food_id: str, profile: Dict, limit: int = 5) -> List[Dict]:
    """Nutritionally comparable, constraint-safe alternatives for one food."""
    constraints = Constraints(profile)
    try:
        target = get_food(food_id)
    except KeyError:
        return []

    from .food_data import all_foods
    scored = []
    for food in all_foods():
        if food.id == target.id or food.role != target.role:
            continue
        if not constraints.food_allowed(food):
            continue
        # Compare per-100 kcal macro shape so portions stay interchangeable.
        denom_a = max(target.kcal, 1)
        denom_b = max(food.kcal, 1)
        distance = (
            abs(target.protein / denom_a - food.protein / denom_b) * 300
            + abs(target.carbs / denom_a - food.carbs / denom_b) * 100
            + abs(target.fat / denom_a - food.fat / denom_b) * 150
            + abs(target.kcal - food.kcal) / 120.0
        )
        if constraints.cuisine != "any" and constraints.cuisine in food.cuisines:
            distance -= 1.0
        scored.append((distance, food))

    scored.sort(key=lambda pair: pair[0])
    out = []
    for _, food in scored[:limit]:
        equivalent = (target.kcal / food.kcal * 100) if food.kcal else 100
        out.append({
            "food_id": food.id,
            "name": food.name,
            "per_100g": {"calories": food.kcal, "protein": food.protein,
                         "carbs": food.carbs, "fat": food.fat},
            "equivalent_grams": int(round(equivalent / 5.0) * 5),
            "note": "%g %s of %s matches 100 %s of %s in calories."
                    % (round(equivalent / 5.0) * 5, food.unit, food.name,
                       target.unit, target.name),
        })
    return out
