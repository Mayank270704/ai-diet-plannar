"""Static guards on the frontend and its contract with the API.

These run without node or a browser. A full DOM walkthrough (jsdom) was used
during development; these tests keep the cheap, high-value invariants in CI:
element wiring, XSS safety, no hard-coded secrets or hosts, and that the API
still returns every field the renderer reads.
"""

import json
import re
import unittest
from pathlib import Path

from backend.app import create_app
from backend.config import ROOT

HTML = (Path(ROOT) / "index.html").read_text(encoding="utf-8")
JS = (Path(ROOT) / "script.js").read_text(encoding="utf-8")
CSS = (Path(ROOT) / "styles.css").read_text(encoding="utf-8")

HTML_IDS = set(re.findall(r'\bid="([^"]+)"', HTML))

PROFILE = {
    "age": 29, "gender": "male", "height_cm": 176, "weight_kg": 84,
    "target_weight_kg": 76, "activity_level": "moderate", "goal": "weight_loss",
    "diet": "vegetarian", "cuisine": "indian", "meals_per_day": 4,
    "budget": "medium", "allergies": ["peanut"],
}


class TestMarkup(unittest.TestCase):
    def test_element_ids_are_unique(self):
        ids = re.findall(r'\bid="([^"]+)"', HTML)
        duplicates = {i for i in ids if ids.count(i) > 1}
        self.assertEqual(duplicates, set())

    def test_every_id_the_script_looks_up_exists(self):
        referenced = set(re.findall(r'\$\("([^"]+)"\)', JS))
        self.assertTrue(referenced, "no $() lookups found - did the script move?")
        self.assertEqual(referenced - HTML_IDS, set())

    def test_every_input_has_a_label(self):
        """Accessibility: labelled controls, or an explicit aria-label."""
        controls = re.findall(
            r'<(?:input|select|textarea)\b[^>]*\bid="([^"]+)"[^>]*>', HTML)
        labelled = set(re.findall(r'<label[^>]*\bfor="([^"]+)"', HTML))
        aria = set(re.findall(
            r'<(?:input|select|textarea)\b[^>]*\bid="([^"]+)"[^>]*aria-label=', HTML))
        for control in controls:
            self.assertTrue(control in labelled or control in aria,
                            "%s has no label" % control)

    def test_viewport_and_charset_are_set(self):
        self.assertIn('name="viewport"', HTML)
        self.assertIn('charset="UTF-8"', HTML)

    def test_disclaimer_is_present(self):
        self.assertIn("not medical advice", HTML.lower())

    def test_required_fields_are_marked(self):
        for field in ("age", "height_cm", "weight_kg", "gender"):
            pattern = r'<(?:input|select)[^>]*\bid="%s"[^>]*required' % field
            self.assertRegex(HTML, pattern, "%s is not marked required" % field)

    def test_css_is_responsive(self):
        self.assertIn("@media (max-width: 720px)", CSS)
        self.assertIn("prefers-reduced-motion", CSS)


class TestScriptSafety(unittest.TestCase):
    def test_no_innerhtml_assignment(self):
        """Server/user data must only ever reach the DOM via textContent."""
        self.assertNotRegex(JS, r"\.innerHTML\s*=")
        self.assertNotRegex(JS, r"\.outerHTML\s*=")
        self.assertNotRegex(JS, r"insertAdjacentHTML")
        self.assertNotRegex(JS, r"document\.write")

    def test_no_eval_or_dynamic_function(self):
        self.assertNotRegex(JS, r"\beval\s*\(")
        self.assertNotRegex(JS, r"new\s+Function\s*\(")

    def test_no_secrets_in_the_bundle(self):
        for token in ("sk-ant", "ANTHROPIC_API_KEY", "anthropic_api_key",
                      "api_key", "Bearer "):
            self.assertNotIn(token, JS, "possible secret in script.js: " + token)
            self.assertNotIn(token, HTML)

    def test_api_base_is_not_hard_coded_to_a_fixed_host(self):
        """It must derive from the serving origin so deployment works."""
        self.assertIn("window.location.origin", JS)
        self.assertIn("NUTRIPLAN_API_BASE", JS)

    def test_calls_the_current_api_not_the_prototype_endpoint(self):
        for path in ("/api/meta", "/api/plan", "/api/plan/day", "/api/plan/meal",
                     "/api/grocery-list", "/api/chat"):
            self.assertIn(path, JS, "frontend does not call " + path)
        self.assertNotRegex(JS, r'"\s*/diet-plan\s*"')

    def test_requests_have_a_timeout(self):
        self.assertIn("AbortController", JS)

    def test_localstorage_access_is_guarded(self):
        """Private mode / disabled storage must not break the app."""
        for match in re.finditer(r"localStorage\.(getItem|setItem)", JS):
            window = JS[max(0, match.start() - 260):match.end() + 60]
            self.assertIn("try", window,
                          "unguarded localStorage access near: " + window[-90:])


class TestApiContract(unittest.TestCase):
    """Every field the renderer reads must exist in a real API response."""

    @classmethod
    def setUpClass(cls):
        app = create_app()
        app.config["TESTING"] = True
        cls.client = app.test_client()
        cls.plan = cls.client.post("/api/plan", json=PROFILE).get_json()
        cls.meta = cls.client.get("/api/meta").get_json()

    def test_meta_drives_the_form(self):
        for key in ("activity_levels", "diets", "cuisines", "meals_per_day",
                    "budgets", "allergens", "limits", "ai", "disclaimer",
                    "food_count"):
            self.assertIn(key, self.meta)
        for level in self.meta["activity_levels"]:
            self.assertIn("value", level)
            self.assertIn("label", level)

    def test_limits_cover_every_numeric_input(self):
        for field in ("age", "height_cm", "weight_kg", "target_weight_kg"):
            self.assertIn(field, self.meta["limits"])
            self.assertEqual(len(self.meta["limits"][field]), 2)

    def test_nutrition_fields_the_summary_renders(self):
        calc = self.plan["nutrition"]
        for key in ("daily_calories", "tdee", "bmr", "bmi", "bmi_category",
                    "activity_factor", "ideal_weight_range", "water_ml",
                    "macros", "notices", "calorie_target"):
            self.assertIn(key, calc)
        for macro in ("protein", "carbs", "fat"):
            for field in ("grams", "calories", "percent"):
                self.assertIn(field, calc["macros"][macro])
        for field in ("adjustment", "raw", "clamped", "target"):
            self.assertIn(field, calc["calorie_target"])
        for field in ("min", "max"):
            self.assertIn(field, calc["ideal_weight_range"])

    def test_timeline_fields_when_a_target_weight_is_given(self):
        timeline = self.plan["nutrition"]["timeline"]
        self.assertIsNotNone(timeline)
        for field in ("kg_to_change", "kg_per_week", "estimated_weeks"):
            self.assertIn(field, timeline)

    def test_day_and_meal_fields_the_cards_render(self):
        for day in self.plan["plan"]["days"]:
            for key in ("index", "day_name", "date", "calorie_target",
                        "macro_target", "meals", "totals", "accuracy"):
                self.assertIn(key, day)
            for key in ("protein", "carbs", "fat"):
                self.assertIn(key, day["macro_target"])
                self.assertIn(key, day["totals"])
            self.assertIn("calorie_percent", day["accuracy"])
            for meal in day["meals"]:
                for key in ("id", "slot", "label", "time", "name", "prep",
                            "items", "calories", "protein", "carbs", "fat",
                            "template_id", "cuisines", "tags"):
                    self.assertIn(key, meal)
                for item in meal["items"]:
                    for key in ("food_id", "name", "portion", "group",
                                "calories", "protein", "carbs", "fat"):
                        self.assertIn(key, item)

    def test_grocery_fields_the_list_renders(self):
        grocery = self.plan["grocery_list"]
        for key in ("groups", "item_count", "days_covered"):
            self.assertIn(key, grocery)
        for group in grocery["groups"]:
            self.assertIn("group", group)
            for item in group["items"]:
                for key in ("food_id", "name", "quantity", "total_grams"):
                    self.assertIn(key, item)

    def test_notice_levels_map_to_css_classes(self):
        for level in ("info", "caution", "warning"):
            self.assertIn(".notice-" + level, CSS)

    def test_ai_status_fields_the_badge_renders(self):
        for key in ("mode", "connected", "model", "detail"):
            self.assertIn(key, self.plan["ai"])
        self.assertIn("mode", self.plan["explanation"])
        self.assertIn("text", self.plan["explanation"])

    def test_chat_response_fields(self):
        data = self.client.post("/api/chat", json={
            "profile": PROFILE, "message": "What can I replace paneer with?",
        }).get_json()
        for key in ("reply", "mode", "disclaimer"):
            self.assertIn(key, data)

    def test_error_envelope_matches_what_the_client_parses(self):
        body = self.client.post("/api/plan", json={"age": 5}).get_json()
        self.assertFalse(body["ok"])
        self.assertIn("message", body["error"])
        self.assertIn("code", body["error"])
        self.assertIn("fields", body["error"])
        # The client maps field keys onto "<field>-error" elements.
        for field in body["error"]["fields"]:
            self.assertIn(field + "-error", HTML_IDS, field)

    def test_plan_payload_is_json_round_trippable(self):
        self.assertEqual(json.loads(json.dumps(self.plan))["ok"], True)


if __name__ == "__main__":
    unittest.main()
