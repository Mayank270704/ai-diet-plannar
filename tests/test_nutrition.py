"""Tests for the deterministic nutrition engine."""

import unittest

from backend import nutrition
from backend.nutrition import (ACTIVITY_FACTORS, bmi, bmi_category, bmr,
                               calorie_target, compute, macro_targets, tdee)


def profile(**overrides):
    base = {
        "age": 30, "height_cm": 175, "weight_kg": 75, "gender": "male",
        "activity_level": "moderate", "goal": "maintain",
        "diet": "vegetarian", "cuisine": "any", "budget": "medium",
        "meals_per_day": 4, "allergies": [], "avoid_foods": [], "dislikes": [],
        "target_weight_kg": None, "notes": "",
    }
    base.update(overrides)
    return base


class TestBMR(unittest.TestCase):
    def test_mifflin_st_jeor_male(self):
        # 10*75 + 6.25*175 - 5*30 + 5 = 1698.75
        self.assertAlmostEqual(bmr(75, 175, 30, "male"), 1698.75)

    def test_mifflin_st_jeor_female(self):
        # 10*65 + 6.25*165 - 5*30 - 161 = 1370.25
        self.assertAlmostEqual(bmr(65, 165, 30, "female"), 1370.25)

    def test_other_sits_between_male_and_female(self):
        male = bmr(70, 170, 30, "male")
        female = bmr(70, 170, 30, "female")
        other = bmr(70, 170, 30, "other")
        self.assertTrue(female < other < male)

    def test_bmr_falls_with_age(self):
        self.assertGreater(bmr(75, 175, 25, "male"), bmr(75, 175, 55, "male"))


class TestTDEE(unittest.TestCase):
    def test_activity_multiplies_bmr(self):
        self.assertAlmostEqual(tdee(1700, "sedentary"), 1700 * 1.2)
        self.assertAlmostEqual(tdee(1700, "very_active"), 1700 * 1.9)

    def test_factors_increase_monotonically(self):
        order = ["sedentary", "light", "moderate", "active", "very_active"]
        values = [ACTIVITY_FACTORS[k] for k in order]
        self.assertEqual(values, sorted(values))

    def test_unknown_activity_falls_back(self):
        self.assertAlmostEqual(tdee(1700, "teleporting"), 1700 * 1.375)


class TestCalorieTarget(unittest.TestCase):
    def test_weight_loss_creates_a_deficit(self):
        result = calorie_target(2500, "weight_loss", "male", 1700)
        self.assertLess(result["target"], 2500)
        self.assertGreaterEqual(result["target"], 1700)

    def test_weight_gain_creates_a_surplus(self):
        result = calorie_target(2500, "weight_gain", "male", 1700)
        self.assertGreater(result["target"], 2500)

    def test_maintain_stays_at_tdee(self):
        result = calorie_target(2500, "maintain", "male", 1700)
        self.assertAlmostEqual(result["target"], 2500, delta=10)

    def test_deficit_is_capped_in_absolute_terms(self):
        # 20% of 5000 would be -1000; the cap holds it at -600.
        result = calorie_target(5000, "weight_loss", "male", 1900)
        self.assertEqual(result["adjustment"], -600)

    def test_floor_prevents_starvation_targets(self):
        # A tiny TDEE with a deficit must not drop below the floor.
        result = calorie_target(1400, "weight_loss", "female", 1150)
        self.assertGreaterEqual(result["target"], 1200)
        self.assertTrue(result["clamped"])

    def test_never_prescribes_below_bmr(self):
        result = calorie_target(2000, "weight_loss", "male", 1900)
        self.assertGreaterEqual(result["target"], 1900)

    def test_ceiling_applies(self):
        result = calorie_target(6000, "weight_gain", "male", 2500)
        self.assertLessEqual(result["target"], nutrition.CALORIE_CEILING)


class TestMacros(unittest.TestCase):
    def test_macro_calories_reconcile_with_target(self):
        for calories in (1300, 1800, 2400, 3200):
            macros = macro_targets(calories, 75, 175, "maintain")
            total = sum(m["calories"] for m in macros.values())
            self.assertAlmostEqual(total, calories, delta=calories * 0.02)

    def test_percentages_sum_to_about_100(self):
        macros = macro_targets(2200, 75, 175, "weight_loss")
        self.assertAlmostEqual(sum(m["percent"] for m in macros.values()), 100,
                               delta=2)

    def test_protein_scales_with_bodyweight(self):
        light = macro_targets(2200, 55, 165, "maintain")["protein"]["grams"]
        heavy = macro_targets(2200, 85, 185, "maintain")["protein"]["grams"]
        self.assertGreater(heavy, light)

    def test_protein_uses_adjusted_weight_at_high_bmi(self):
        # 140 kg at 170 cm (BMI 48) must not be prescribed 1.6 g/kg of 140 kg.
        grams = macro_targets(2500, 140, 170, "maintain")["protein"]["grams"]
        self.assertLess(grams, 1.6 * 140)
        self.assertGreater(grams, 80)

    def test_carbs_keep_a_minimum_share(self):
        macros = macro_targets(1300, 90, 165, "weight_loss")
        self.assertGreaterEqual(macros["carbs"]["percent"], 25)

    def test_all_macros_are_positive(self):
        for weight in (45, 75, 140):
            for goal in ("weight_loss", "maintain", "weight_gain"):
                macros = macro_targets(1600, weight, 170, goal)
                for key, value in macros.items():
                    self.assertGreater(value["grams"], 0, "%s %s" % (key, goal))


class TestBMI(unittest.TestCase):
    def test_known_value(self):
        self.assertAlmostEqual(bmi(70, 175), 22.9, places=1)

    def test_categories(self):
        self.assertEqual(bmi_category(17.0), "underweight")
        self.assertEqual(bmi_category(22.0), "healthy")
        self.assertEqual(bmi_category(27.0), "overweight")
        self.assertEqual(bmi_category(33.0), "obese")


class TestSafety(unittest.TestCase):
    def test_extreme_deficit_is_flagged_and_clamped(self):
        calc = compute(profile(weight_kg=45, height_cm=155, gender="female",
                               age=25, goal="weight_loss",
                               activity_level="sedentary"))
        self.assertGreaterEqual(calc["daily_calories"], 1200)
        levels = {n["level"] for n in calc["notices"]}
        self.assertTrue(levels & {"caution", "warning"})

    def test_minor_never_gets_a_deliberate_deficit(self):
        calc = compute(profile(age=15, goal="weight_loss"))
        self.assertEqual(calc["goal_applied"], "maintain")
        self.assertTrue(any("adolescence" in n["message"]
                            for n in calc["notices"]))

    def test_dangerous_target_weight_is_warned_about(self):
        calc = compute(profile(weight_kg=60, height_cm=170, target_weight_kg=42,
                               goal="weight_loss"))
        self.assertTrue(any(n["level"] == "warning" for n in calc["notices"]))

    def test_healthy_profile_has_no_warnings(self):
        calc = compute(profile(weight_kg=72, height_cm=178, age=28,
                               goal="maintain"))
        self.assertFalse([n for n in calc["notices"] if n["level"] == "warning"])

    def test_notices_never_claim_to_diagnose(self):
        calc = compute(profile(weight_kg=110, height_cm=170, goal="weight_loss"))
        joined = " ".join(n["message"] for n in calc["notices"]).lower()
        for word in ("diagnos", "prescrib", "cure", "treat your"):
            self.assertNotIn(word, joined)


class TestCompute(unittest.TestCase):
    def test_full_shape(self):
        calc = compute(profile())
        for key in ("bmr", "tdee", "bmi", "daily_calories", "macros",
                    "water_ml", "notices", "formula"):
            self.assertIn(key, calc)

    def test_goal_ordering(self):
        loss = compute(profile(goal="weight_loss"))["daily_calories"]
        keep = compute(profile(goal="maintain"))["daily_calories"]
        gain = compute(profile(goal="weight_gain"))["daily_calories"]
        self.assertLess(loss, keep)
        self.assertLess(keep, gain)

    def test_is_deterministic(self):
        self.assertEqual(compute(profile()), compute(profile()))

    def test_timeline_estimate(self):
        calc = compute(profile(weight_kg=90, target_weight_kg=80,
                               goal="weight_loss"))
        self.assertIsNotNone(calc["timeline"])
        self.assertGreater(calc["timeline"]["estimated_weeks"], 0)

    def test_no_timeline_when_maintaining(self):
        calc = compute(profile(goal="maintain", target_weight_kg=75))
        self.assertIsNone(calc["timeline"])


if __name__ == "__main__":
    unittest.main()
