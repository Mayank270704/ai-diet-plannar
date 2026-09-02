"""Tests for the meal planning engine, food data and constraint handling."""

import unittest

from backend import nutrition, planner
from backend.food_data import DIET_LEVEL, FOODS, all_foods, get_food
from backend.meal_templates import SLOTS, all_templates, templates_for_slot
from backend.planner import (Constraints, build_grocery_list, build_plan,
                             portion_text, replace_meal, suggest_substitutes)
from backend.validation import validate_profile

BASE = {
    "age": 30, "height_cm": 175, "weight_kg": 78, "gender": "male",
    "activity_level": "moderate", "goal": "weight_loss",
    "diet": "vegetarian", "cuisine": "indian", "meals_per_day": 4,
    "budget": "medium",
}


def make(**overrides):
    payload = dict(BASE)
    payload.update(overrides)
    profile = validate_profile(payload)
    return profile, nutrition.compute(profile)


def all_items(plan):
    return [item for day in plan["days"] for meal in day["meals"]
            for item in meal["items"]]


class TestFoodData(unittest.TestCase):
    def test_ids_are_unique_and_match_keys(self):
        self.assertEqual(len(FOODS), len(all_foods()))
        for key, food in FOODS.items():
            self.assertEqual(key, food.id)

    def test_macro_calories_are_plausible(self):
        """4/4/9 reconstruction should be within tolerance of the stated kcal."""
        for food in all_foods():
            derived = food.protein * 4 + food.carbs * 4 + food.fat * 9
            if food.kcal < 30:
                continue
            self.assertAlmostEqual(derived, food.kcal, delta=max(35, food.kcal * 0.25),
                                   msg="%s: %d vs derived %.0f"
                                       % (food.id, food.kcal, derived))

    def test_diet_labels_are_known(self):
        for food in all_foods():
            self.assertIn(food.diet, DIET_LEVEL)

    def test_dairy_foods_are_not_vegan(self):
        for food in all_foods():
            if "dairy" in food.allergens:
                self.assertNotEqual(food.diet, "vegan", food.id)

    def test_scaling_is_linear(self):
        food = get_food("rice_white")
        self.assertAlmostEqual(food.macros_for(200)["calories"],
                               food.macros_for(100)["calories"] * 2)


class TestTemplates(unittest.TestCase):
    def test_every_slot_has_options_for_every_diet(self):
        for slot in SLOTS:
            for diet, level in DIET_LEVEL.items():
                pool = [t for t in templates_for_slot(slot)
                        if DIET_LEVEL[t.diet] <= level]
                self.assertGreaterEqual(len(pool), 3,
                                        "%s / %s only has %d templates"
                                        % (slot, diet, len(pool)))

    def test_component_windows_are_sane(self):
        for tpl in all_templates():
            for comp in tpl.components:
                self.assertLessEqual(comp.min_g, comp.base_g, tpl.id)
                self.assertLessEqual(comp.base_g, comp.max_g, tpl.id)
                self.assertGreater(comp.min_g, 0, tpl.id)

    def test_derived_diet_matches_components(self):
        for tpl in all_templates():
            expected = max(DIET_LEVEL[f.diet] for f in tpl.foods())
            self.assertEqual(DIET_LEVEL[tpl.diet], expected, tpl.id)

    def test_derived_allergens_match_components(self):
        for tpl in all_templates():
            expected = {a for f in tpl.foods() for a in f.allergens}
            self.assertEqual(set(tpl.allergens), expected, tpl.id)

    def test_every_template_has_prep_guidance(self):
        for tpl in all_templates():
            self.assertGreater(len(tpl.prep), 30, tpl.id)


class TestPlanStructure(unittest.TestCase):
    def test_seven_distinct_days(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        self.assertEqual(len(plan["days"]), 7)
        self.assertEqual([d["index"] for d in plan["days"]], list(range(7)))

    def test_meal_count_matches_preference(self):
        for count in (3, 4, 5, 6):
            profile, calc = make(meals_per_day=count)
            plan = build_plan(profile, calc)
            for day in plan["days"]:
                self.assertEqual(len(day["meals"]), count)

    def test_every_day_has_the_core_meals(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for day in plan["days"]:
            slots = {m["slot"] for m in day["meals"]}
            self.assertIn("breakfast", slots)
            self.assertIn("lunch", slots)
            self.assertIn("dinner", slots)

    def test_meals_carry_full_nutrition_and_prep(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for meal in plan["days"][0]["meals"]:
            for key in ("name", "items", "calories", "protein", "carbs", "fat",
                        "prep", "time", "label"):
                self.assertIn(key, meal)
            self.assertTrue(meal["items"])
            self.assertGreater(len(meal["prep"]), 20)
            for item in meal["items"]:
                self.assertGreater(item["grams"], 0)
                self.assertTrue(item["portion"])

    def test_days_are_not_all_identical(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        signatures = {tuple(m["template_id"] for m in d["meals"])
                      for d in plan["days"]}
        self.assertGreaterEqual(len(signatures), 5)
        self.assertGreaterEqual(plan["variety"]["distinct_meals"], 10)

    def test_no_meal_repeats_inside_one_day(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for day in plan["days"]:
            ids = [m["template_id"] for m in day["meals"]]
            self.assertEqual(len(ids), len(set(ids)), day["day_name"])


class TestTotals(unittest.TestCase):
    def test_day_totals_equal_the_sum_of_meals(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for day in plan["days"]:
            self.assertAlmostEqual(day["totals"]["calories"],
                                   sum(m["calories"] for m in day["meals"]),
                                   delta=1)
            self.assertAlmostEqual(day["totals"]["protein"],
                                   sum(m["protein"] for m in day["meals"]),
                                   delta=0.5)

    def test_meal_totals_equal_the_sum_of_items(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for meal in plan["days"][0]["meals"]:
            self.assertAlmostEqual(meal["calories"],
                                   sum(i["calories"] for i in meal["items"]),
                                   delta=1)

    def test_calories_land_near_the_target(self):
        cases = [
            dict(goal="weight_loss", diet="vegetarian", cuisine="indian"),
            dict(goal="maintain", diet="nonveg", cuisine="continental"),
            dict(goal="weight_gain", diet="vegan", cuisine="indian"),
            dict(goal="weight_loss", diet="eggitarian", cuisine="any",
                 gender="female", weight_kg=62, height_cm=162),
        ]
        for case in cases:
            profile, calc = make(**case)
            plan = build_plan(profile, calc)
            for day in plan["days"]:
                percent = day["accuracy"]["calorie_percent"]
                self.assertTrue(88 <= percent <= 112,
                                "%s day %s hit %d%% of target"
                                % (case, day["day_name"], percent))


class TestConstraints(unittest.TestCase):
    def test_vegan_plan_contains_no_animal_products(self):
        profile, calc = make(diet="vegan")
        plan = build_plan(profile, calc)
        for item in all_items(plan):
            self.assertEqual(get_food(item["food_id"]).diet, "vegan",
                             "%s is not vegan" % item["food_id"])

    def test_vegetarian_plan_contains_no_meat_or_egg(self):
        profile, calc = make(diet="vegetarian")
        plan = build_plan(profile, calc)
        for item in all_items(plan):
            self.assertLessEqual(DIET_LEVEL[get_food(item["food_id"]).diet], 1,
                                 item["food_id"])

    def test_eggitarian_allows_egg_but_not_meat(self):
        profile, calc = make(diet="eggitarian")
        plan = build_plan(profile, calc)
        for item in all_items(plan):
            self.assertLessEqual(DIET_LEVEL[get_food(item["food_id"]).diet], 2,
                                 item["food_id"])

    def test_allergens_are_never_present(self):
        for allergen in ("dairy", "gluten", "nuts", "peanut", "soy"):
            profile, calc = make(diet="nonveg", allergies=[allergen])
            plan = build_plan(profile, calc)
            for item in all_items(plan):
                self.assertNotIn(allergen, get_food(item["food_id"]).allergens,
                                 "%s appeared with a %s allergy"
                                 % (item["food_id"], allergen))

    def test_multiple_allergies_at_once(self):
        profile, calc = make(diet="nonveg", allergies=["dairy", "gluten", "nuts"])
        plan = build_plan(profile, calc)
        banned = {"dairy", "gluten", "nuts"}
        for item in all_items(plan):
            self.assertFalse(banned & set(get_food(item["food_id"]).allergens),
                             item["food_id"])

    def test_avoided_foods_are_excluded(self):
        profile, calc = make(avoid_foods="paneer, mushroom")
        plan = build_plan(profile, calc)
        ids = {i["food_id"] for i in all_items(plan)}
        self.assertNotIn("paneer", ids)
        self.assertNotIn("mushroom", ids)

    def test_disliked_foods_are_avoided_when_possible(self):
        profile, calc = make(dislikes="okra, brinjal, pumpkin")
        plan = build_plan(profile, calc)
        ids = {i["food_id"] for i in all_items(plan)}
        self.assertFalse({"okra", "brinjal", "pumpkin"} & ids)

    def test_cuisine_preference_dominates_the_plan(self):
        profile, calc = make(cuisine="indian", diet="nonveg")
        plan = build_plan(profile, calc)
        meals = [m for d in plan["days"] for m in d["meals"]]
        indian = [m for m in meals if "indian" in m["cuisines"]]
        self.assertGreater(len(indian) / len(meals), 0.7)

    def test_low_budget_avoids_premium_ingredients(self):
        profile, calc = make(budget="low", diet="nonveg")
        plan = build_plan(profile, calc)
        premium = [i for i in all_items(plan) if get_food(i["food_id"]).budget == 3]
        self.assertEqual(premium, [], [i["food_id"] for i in premium])

    def test_heavily_constrained_profile_still_produces_a_plan(self):
        profile, calc = make(diet="vegan", allergies=["nuts", "peanut", "soy",
                                                      "gluten", "sesame"],
                             avoid_foods="mushroom, brinjal", budget="low")
        plan = build_plan(profile, calc)
        self.assertEqual(len(plan["days"]), 7)
        for day in plan["days"]:
            self.assertTrue(day["meals"])
            for item in all_items(plan):
                food = get_food(item["food_id"])
                self.assertEqual(food.diet, "vegan")
                self.assertFalse({"nuts", "peanut", "soy", "gluten", "sesame"}
                                 & set(food.allergens), food.id)


class TestDeterminism(unittest.TestCase):
    def test_same_seed_reproduces_the_plan(self):
        profile, calc = make()
        a = build_plan(profile, calc, seed=1234)
        b = build_plan(profile, calc, seed=1234)
        self.assertEqual(a["days"], b["days"])

    def test_different_seeds_change_the_plan(self):
        profile, calc = make()
        a = build_plan(profile, calc, seed=1)
        b = build_plan(profile, calc, seed=99999)
        sig_a = [m["template_id"] for d in a["days"] for m in d["meals"]]
        sig_b = [m["template_id"] for d in b["days"] for m in d["meals"]]
        self.assertNotEqual(sig_a, sig_b)


class TestReplacement(unittest.TestCase):
    def test_replacement_differs_and_fits_the_slot(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        original = plan["days"][0]["meals"][0]
        new = replace_meal(profile, calc, 0, 0,
                           exclude_template_ids=[original["template_id"]])
        self.assertIsNotNone(new)
        self.assertNotEqual(new["template_id"], original["template_id"])
        self.assertEqual(new["slot"], original["slot"])
        self.assertEqual(new["label"], original["label"])

    def test_replacement_stays_near_the_calorie_target(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        for index, original in enumerate(plan["days"][0]["meals"]):
            new = replace_meal(profile, calc, 0, index,
                               exclude_template_ids=[original["template_id"]])
            self.assertIsNotNone(new)
            self.assertAlmostEqual(new["calories"], new["target_calories"],
                                   delta=new["target_calories"] * 0.35)

    def test_replacement_respects_allergies(self):
        profile, calc = make(diet="nonveg", allergies=["dairy", "nuts"])
        for index in range(4):
            for attempt in range(6):
                meal = replace_meal(profile, calc, 0, index, seed=attempt)
                self.assertIsNotNone(meal)
                for item in meal["items"]:
                    allergens = set(get_food(item["food_id"]).allergens)
                    self.assertFalse({"dairy", "nuts"} & allergens, item["food_id"])

    def test_recalculating_after_a_swap(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        day = plan["days"][0]
        before = day["totals"]["calories"]
        day["meals"][0] = replace_meal(profile, calc, 0, 0,
                                       exclude_template_ids=[day["meals"][0]["template_id"]])
        planner.finalise_day(day)
        self.assertEqual(day["totals"]["calories"],
                         int(round(sum(m["calories"] for m in day["meals"]))))
        self.assertNotEqual(day["totals"]["calories"], before)


class TestRegenerateDay(unittest.TestCase):
    def test_regenerated_day_keeps_the_same_shape(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        original = plan["days"][2]
        fresh = planner.regenerate_day(profile, calc, 2, seed=777)
        self.assertEqual(fresh["index"], 2)
        self.assertEqual(len(fresh["meals"]), len(original["meals"]))
        self.assertEqual(fresh["calorie_target"], original["calorie_target"])

    def test_excluded_templates_are_not_reused(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        exclude = [m["template_id"] for m in plan["days"][0]["meals"]]
        fresh = planner.regenerate_day(profile, calc, 0, seed=42,
                                       exclude_template_ids=exclude)
        overlap = {m["template_id"] for m in fresh["meals"]} & set(exclude)
        self.assertLessEqual(len(overlap), 1)


class TestGroceryList(unittest.TestCase):
    def test_groups_and_consolidation(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        grocery = build_grocery_list(plan)
        self.assertGreater(len(grocery["groups"]), 3)
        self.assertEqual(grocery["days_covered"], 7)

        listed = [item for g in grocery["groups"] for item in g["items"]]
        ids = [i["food_id"] for i in listed]
        self.assertEqual(len(ids), len(set(ids)), "an ingredient was duplicated")
        self.assertEqual(len(ids), grocery["item_count"])

    def test_quantities_match_the_plan(self):
        profile, calc = make()
        plan = build_plan(profile, calc)
        grocery = build_grocery_list(plan)
        expected = {}
        for item in all_items(plan):
            expected[item["food_id"]] = expected.get(item["food_id"], 0) + item["grams"]
        for group in grocery["groups"]:
            for entry in group["items"]:
                self.assertAlmostEqual(entry["total_grams"],
                                       expected[entry["food_id"]], delta=0.5)

    def test_every_item_has_a_readable_quantity(self):
        profile, calc = make()
        grocery = build_grocery_list(build_plan(profile, calc))
        for group in grocery["groups"]:
            for entry in group["items"]:
                self.assertTrue(entry["quantity"])
                self.assertTrue(entry["used_on_days"])


class TestSubstitutes(unittest.TestCase):
    def test_suggestions_respect_diet(self):
        profile, _ = make(diet="vegan")
        for sub in suggest_substitutes("tofu", profile):
            self.assertEqual(get_food(sub["food_id"]).diet, "vegan")

    def test_suggestions_respect_allergies(self):
        profile, _ = make(diet="nonveg", allergies=["dairy"])
        for sub in suggest_substitutes("chicken_breast", profile):
            self.assertNotIn("dairy", get_food(sub["food_id"]).allergens)

    def test_never_suggests_the_same_food(self):
        profile, _ = make()
        for sub in suggest_substitutes("paneer", profile):
            self.assertNotEqual(sub["food_id"], "paneer")

    def test_unknown_food_returns_empty(self):
        profile, _ = make()
        self.assertEqual(suggest_substitutes("unobtainium", profile), [])


class TestPortionText(unittest.TestCase):
    def test_countable_foods_show_pieces(self):
        self.assertIn("roti", portion_text(get_food("roti"), 80))
        self.assertIn("2", portion_text(get_food("roti"), 80))

    def test_gram_foods_show_grams(self):
        self.assertEqual(portion_text(get_food("rice_white"), 150), "150 g")

    def test_millilitre_foods_show_ml(self):
        self.assertIn("ml", portion_text(get_food("milk_toned"), 200))


if __name__ == "__main__":
    unittest.main()
