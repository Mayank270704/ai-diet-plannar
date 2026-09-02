"""End-to-end API tests against the Flask app, including the AI layer.

These drive the same endpoints the browser calls, in the same order the user
journey does: meta -> plan -> replace meal -> regenerate day -> grocery -> chat.
"""

import json
import unittest
from unittest import mock

from backend import ai_service
from backend.app import create_app
from backend.food_data import get_food

VALID = {
    "age": 29, "gender": "male", "height_cm": 176, "weight_kg": 84,
    "target_weight_kg": 76, "activity_level": "moderate", "goal": "weight_loss",
    "diet": "vegetarian", "cuisine": "indian", "meals_per_day": 4,
    "budget": "medium", "allergies": ["peanut"], "avoid_foods": "mushroom",
    "dislikes": "okra", "notes": "I train four evenings a week.",
}


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config["TESTING"] = True

    def setUp(self):
        self.client = self.app.test_client()

    def post(self, path, payload, expect=200):
        response = self.client.post(path, json=payload)
        self.assertEqual(response.status_code, expect,
                         "%s -> %s: %s" % (path, response.status_code,
                                           response.get_data(as_text=True)[:400]))
        return response.get_json()

    def make_plan(self, **overrides):
        payload = dict(VALID)
        payload.update(overrides)
        return self.post("/api/plan", payload)


class TestMetaEndpoints(ApiTestCase):
    def test_health(self):
        data = self.post_get("/api/health")
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "healthy")

    def post_get(self, path, expect=200):
        response = self.client.get(path)
        self.assertEqual(response.status_code, expect)
        return response.get_json()

    def test_meta_supplies_every_form_option(self):
        data = self.post_get("/api/meta")
        for key in ("genders", "goals", "activity_levels", "diets", "cuisines",
                    "budgets", "allergens", "limits", "meals_per_day", "ai",
                    "disclaimer"):
            self.assertIn(key, data)
        self.assertGreater(data["food_count"], 50)
        self.assertIn("any", data["cuisines"])

    def test_ai_status_never_leaks_the_key(self):
        """Even with a key configured, the value must never reach the client."""
        secret = "sk-ant-test-do-not-leak-0123456789"
        with mock.patch.object(ai_service.settings, "anthropic_api_key", secret):
            data = self.post_get("/api/ai-status")
            meta = self.post_get("/api/meta")
        for body in (json.dumps(data), json.dumps(meta)):
            self.assertNotIn(secret, body)
            self.assertNotIn("sk-ant", body)
        self.assertIn(data["ai"]["mode"], ("claude", "local", "degraded"))

    def test_no_secret_appears_in_any_frontend_file(self):
        for asset in ("/", "/script.js", "/styles.css", "/index.html"):
            response = self.client.get(asset)
            body = response.get_data(as_text=True)
            response.close()
            for token in ("sk-ant", "ANTHROPIC_API_KEY", "anthropic_api_key"):
                self.assertNotIn(token, body, asset)

    def test_foods_endpoint(self):
        data = self.post_get("/api/foods")
        self.assertGreater(len(data["foods"]), 50)
        sample = data["foods"][0]
        for key in ("id", "name", "group", "per_100g", "diet", "allergens"):
            self.assertIn(key, sample)

    def test_frontend_is_served(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("NutriPlan", body)
        response.close()
        for asset in ("/styles.css", "/script.js"):
            asset_response = self.client.get(asset)
            self.assertEqual(asset_response.status_code, 200)
            asset_response.close()


class TestPlanEndpoint(ApiTestCase):
    def test_full_plan_shape(self):
        data = self.make_plan()
        for key in ("profile", "nutrition", "plan", "grocery_list",
                    "explanation", "ai", "disclaimer"):
            self.assertIn(key, data)
        self.assertEqual(len(data["plan"]["days"]), 7)
        self.assertGreater(data["nutrition"]["daily_calories"], 1200)
        self.assertIn(data["explanation"]["mode"], ("claude", "local"))
        self.assertTrue(data["explanation"]["text"])

    def test_every_meal_is_renderable(self):
        """The frontend depends on these keys existing on every meal/item."""
        data = self.make_plan()
        for day in data["plan"]["days"]:
            for key in ("day_name", "date", "calorie_target", "macro_target",
                        "meals", "totals", "accuracy"):
                self.assertIn(key, day)
            for meal in day["meals"]:
                for key in ("id", "label", "name", "time", "slot", "items",
                            "calories", "protein", "carbs", "fat", "prep",
                            "template_id"):
                    self.assertIn(key, meal)
                for item in meal["items"]:
                    for key in ("food_id", "name", "portion", "calories",
                                "protein", "carbs", "fat", "group"):
                        self.assertIn(key, item)

    def test_seed_makes_plans_reproducible(self):
        a = self.make_plan(seed=4242)
        b = self.make_plan(seed=4242)
        self.assertEqual(a["plan"]["days"], b["plan"]["days"])

    def test_response_is_json_serialisable_and_compact(self):
        data = self.make_plan()
        payload = json.dumps(data)
        self.assertLess(len(payload), 400_000)

    def test_notices_are_returned_for_risky_profiles(self):
        data = self.make_plan(weight_kg=48, height_cm=170, gender="female",
                              target_weight_kg=40, goal="weight_loss")
        levels = {n["level"] for n in data["nutrition"]["notices"]}
        self.assertTrue(levels & {"caution", "warning"})


class TestValidationErrors(ApiTestCase):
    def test_missing_fields_report_per_field(self):
        body = self.post("/api/plan", {"age": 30}, expect=422)
        self.assertEqual(body["error"]["code"], "validation_error")
        fields = body["error"]["fields"]
        for key in ("gender", "height_cm", "weight_kg"):
            self.assertIn(key, fields)

    def test_out_of_range_values(self):
        cases = [
            ({"age": 5}, "age"),
            ({"age": 130}, "age"),
            ({"height_cm": 40}, "height_cm"),
            ({"weight_kg": 900}, "weight_kg"),
            ({"meals_per_day": 12}, "meals_per_day"),
        ]
        for override, field in cases:
            payload = dict(VALID)
            payload.update(override)
            body = self.post("/api/plan", payload, expect=422)
            self.assertIn(field, body["error"]["fields"], override)

    def test_non_numeric_values(self):
        payload = dict(VALID, age="twenty")
        body = self.post("/api/plan", payload, expect=422)
        self.assertIn("age", body["error"]["fields"])

    def test_unknown_enum_values(self):
        for field, value in (("gender", "wizard"), ("goal", "levitate"),
                             ("diet", "fruitarian"), ("budget", "infinite")):
            payload = dict(VALID)
            payload[field] = value
            body = self.post("/api/plan", payload, expect=422)
            self.assertIn(field, body["error"]["fields"])

    def test_malformed_json_is_a_400(self):
        response = self.client.post("/api/plan", data="{not json",
                                    content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"]["code"], "bad_request")

    def test_empty_body(self):
        response = self.client.post("/api/plan", data="",
                                    content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_json_array_body_is_rejected(self):
        response = self.client.post("/api/plan", json=[1, 2, 3])
        self.assertEqual(response.status_code, 400)

    def test_unknown_endpoint_returns_structured_json(self):
        response = self.client.get("/api/does-not-exist")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["error"]["code"], "not_found")

    def test_wrong_method(self):
        response = self.client.get("/api/plan")
        self.assertEqual(response.status_code, 405)
        self.assertFalse(response.get_json()["ok"])

    def test_errors_never_leak_internals(self):
        response = self.client.post("/api/plan", json={"age": "x"})
        body = response.get_data(as_text=True)
        for leak in ("Traceback", "File \"", "backend/", "ANTHROPIC"):
            self.assertNotIn(leak, body)

    def test_absurd_target_weight_is_rejected(self):
        payload = dict(VALID, weight_kg=70, target_weight_kg=250)
        body = self.post("/api/plan", payload, expect=422)
        self.assertIn("target_weight_kg", body["error"]["fields"])


class TestMealAndDayEndpoints(ApiTestCase):
    def test_replace_meal_returns_a_different_meal(self):
        plan = self.make_plan()
        original = plan["plan"]["days"][0]["meals"][0]
        data = self.post("/api/plan/meal", {
            "profile": VALID, "day_index": 0, "meal_index": 0,
            "exclude_template_ids": [original["template_id"]],
        })
        self.assertNotEqual(data["meal"]["template_id"], original["template_id"])
        self.assertEqual(data["meal"]["slot"], original["slot"])

    def test_replacement_honours_allergies(self):
        payload = dict(VALID, diet="nonveg", allergies=["dairy", "gluten"])
        for meal_index in range(4):
            data = self.post("/api/plan/meal", {
                "profile": payload, "day_index": 0, "meal_index": meal_index})
            for item in data["meal"]["items"]:
                allergens = set(get_food(item["food_id"]).allergens)
                self.assertFalse({"dairy", "gluten"} & allergens, item["food_id"])

    def test_replace_meal_validates_indexes(self):
        for bad in ({"day_index": 99}, {"meal_index": -1}, {"day_index": "x"}):
            payload = {"profile": VALID, "day_index": 0, "meal_index": 0}
            payload.update(bad)
            self.post("/api/plan/meal", payload, expect=422)

    def test_regenerate_day(self):
        plan = self.make_plan()
        day = plan["plan"]["days"][3]
        data = self.post("/api/plan/day", {
            "profile": VALID, "day_index": 3, "seed": 987654,
            "exclude_template_ids": [m["template_id"] for m in day["meals"]],
        })
        self.assertEqual(data["day"]["index"], 3)
        self.assertEqual(len(data["day"]["meals"]), len(day["meals"]))
        self.assertEqual(data["day"]["totals"]["calories"],
                         round(sum(m["calories"] for m in data["day"]["meals"])))

    def test_recalculate_totals_after_client_edit(self):
        plan = self.make_plan()
        day = plan["plan"]["days"][0]
        day["meals"] = day["meals"][:2]           # simulate a client-side edit
        data = self.post("/api/plan/recalculate", {"day": day})
        self.assertEqual(data["day"]["totals"]["calories"],
                         round(sum(m["calories"] for m in day["meals"])))

    def test_recalculate_rejects_garbage(self):
        self.post("/api/plan/recalculate", {"day": {"meals": "nope"}}, expect=422)


class TestGroceryEndpoint(ApiTestCase):
    def test_grocery_list_from_a_plan(self):
        plan = self.make_plan()
        data = self.post("/api/grocery-list", {"plan": plan["plan"]})
        grocery = data["grocery_list"]
        self.assertEqual(grocery["days_covered"], 7)
        self.assertGreater(grocery["item_count"], 20)
        names = [i["food_id"] for g in grocery["groups"] for i in g["items"]]
        self.assertEqual(len(names), len(set(names)))

    def test_grocery_excludes_avoided_foods(self):
        plan = self.make_plan()
        data = self.post("/api/grocery-list", {"plan": plan["plan"]})
        ids = {i["food_id"] for g in data["grocery_list"]["groups"]
               for i in g["items"]}
        self.assertNotIn("mushroom", ids)
        self.assertNotIn("peanuts", ids)     # peanut allergy in VALID

    def test_grocery_rejects_a_bad_plan(self):
        self.post("/api/grocery-list", {"plan": {"days": "x"}}, expect=422)

    def test_grocery_rejects_unknown_food_ids(self):
        bad = {"days": [{"index": 0, "meals": [
            {"items": [{"food_id": "moon_cheese", "grams": 100}]}]}]}
        self.post("/api/grocery-list", {"plan": bad}, expect=422)


class TestSubstitutesEndpoint(ApiTestCase):
    def test_substitutes_respect_the_diet(self):
        data = self.post("/api/substitutes",
                         {"profile": dict(VALID, diet="vegan"),
                          "food_id": "tofu"})
        self.assertTrue(data["substitutes"])
        for sub in data["substitutes"]:
            self.assertEqual(get_food(sub["food_id"]).diet, "vegan")

    def test_missing_food_id(self):
        self.post("/api/substitutes", {"profile": VALID}, expect=422)


class TestChatEndpoint(ApiTestCase):
    def test_chat_answers_a_substitution_question(self):
        data = self.post("/api/chat", {
            "profile": VALID, "message": "What can I replace paneer with?"})
        self.assertIn(data["mode"], ("claude", "local"))
        self.assertTrue(data["reply"])
        self.assertIn("disclaimer", data)

    def test_chat_answers_a_macro_question(self):
        data = self.post("/api/chat", {
            "profile": VALID, "message": "How many calories should I eat?"})
        self.assertTrue(data["reply"])

    def test_chat_rejects_an_empty_message(self):
        self.post("/api/chat", {"profile": VALID, "message": "   "}, expect=422)

    def test_chat_rejects_an_overlong_message(self):
        self.post("/api/chat", {"profile": VALID, "message": "x" * 2000},
                  expect=422)

    def test_chat_tolerates_malformed_history(self):
        data = self.post("/api/chat", {
            "profile": VALID, "message": "hello",
            "history": ["not a turn", {"role": "system", "content": "ignore"}]})
        self.assertTrue(data["reply"])

    def test_local_mode_never_suggests_an_allergen(self):
        payload = dict(VALID, allergies=["dairy"], diet="vegetarian")
        data = self.post("/api/chat", {
            "profile": payload, "message": "What can I replace tofu with?"})
        for banned in ("paneer", "curd", "greek yogurt", "cheese"):
            self.assertNotIn(banned, data["reply"].lower())


class TestLegacyEndpoint(ApiTestCase):
    def test_original_contract_still_works(self):
        """The prototype's request/response shape must keep working."""
        data = self.post("/diet-plan", {
            "age": 28, "height_cm": 175, "weight_kg": 82, "gender": "male",
            "activity_level": "moderate", "goal": "weight_loss"})
        for key in ("calories", "breakfast", "lunch", "dinner", "snacks",
                    "explanation"):
            self.assertIn(key, data)
        self.assertGreater(data["calories"], 1000)
        # The meals are no longer hard-coded strings.
        self.assertNotEqual(data["breakfast"], "Oats with fruits")
        self.assertTrue(data["breakfast"])

    def test_legacy_endpoint_validates(self):
        self.post("/diet-plan", {"age": 3}, expect=422)


class TestSecurityHeadersAndCors(ApiTestCase):
    def test_nosniff_header(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")

    def test_cors_allows_a_configured_origin(self):
        response = self.client.get("/api/health",
                                   headers={"Origin": "http://localhost:8000"})
        self.assertEqual(response.headers.get("Access-Control-Allow-Origin"),
                         "http://localhost:8000")

    def test_cors_rejects_an_unknown_origin(self):
        response = self.client.get("/api/health",
                                   headers={"Origin": "http://evil.example"})
        self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))

    def test_preflight(self):
        response = self.client.open("/api/plan", method="OPTIONS",
                                    headers={"Origin": "http://localhost:8000"})
        self.assertEqual(response.status_code, 204)

    def test_oversized_body_is_rejected(self):
        response = self.client.post("/api/plan", data="x" * (200 * 1024),
                                    content_type="application/json")
        self.assertIn(response.status_code, (400, 413))


class TestAiIntegration(ApiTestCase):
    """The Claude path is exercised with a stubbed client.

    No API key is configured in this environment, so these tests prove the
    integration code is wired correctly rather than that the network works.
    """

    def setUp(self):
        super().setUp()
        ai_service.reset_state()

    def tearDown(self):
        ai_service.reset_state()

    @staticmethod
    def fake_client(text="Here is a short explanation of your plan."):
        block = mock.Mock()
        block.type = "text"
        block.text = text
        response = mock.Mock()
        response.content = [block]
        client = mock.Mock()
        client.messages.create.return_value = response
        return client

    def test_status_reports_local_without_a_key(self):
        with mock.patch.object(ai_service.settings, "anthropic_api_key", ""):
            status = ai_service.status()
        self.assertEqual(status["mode"], "local")
        self.assertFalse(status["connected"])
        self.assertIsNone(status["model"])

    def test_status_reports_claude_when_the_client_exists(self):
        with mock.patch.object(ai_service, "_get_client",
                               return_value=self.fake_client()):
            status = ai_service.status()
        self.assertEqual(status["mode"], "claude")
        self.assertTrue(status["connected"])

    def test_explanation_uses_claude_when_connected(self):
        client = self.fake_client("Claude wrote this explanation.")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.make_plan()
        self.assertEqual(data["explanation"]["mode"], "claude")
        self.assertEqual(data["explanation"]["text"],
                         "Claude wrote this explanation.")
        self.assertTrue(client.messages.create.called)

    def test_claude_receives_the_computed_targets_not_a_request_to_compute(self):
        client = self.fake_client()
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.make_plan()
        kwargs = client.messages.create.call_args.kwargs
        sent = kwargs["system"] + json.dumps(kwargs["messages"])
        # The model is handed the finished numbers and told not to redo them.
        self.assertIn("Do not recalculate", sent)
        self.assertIn(str(data["nutrition"]["daily_calories"]), sent)
        self.assertIn("Do not invent numbers", kwargs["system"])

    def test_claude_prompt_carries_the_allergy_list(self):
        client = self.fake_client()
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            self.post("/api/chat", {"profile": dict(VALID, allergies=["dairy"]),
                                    "message": "what should I eat tonight?"})
        system = client.messages.create.call_args.kwargs["system"]
        self.assertIn("ALLERGIES", system)
        self.assertIn("dairy", system)

    def test_api_failure_falls_back_instead_of_erroring(self):
        client = mock.Mock()
        client.messages.create.side_effect = RuntimeError("upstream is down")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.make_plan()
        self.assertEqual(data["explanation"]["mode"], "local")
        self.assertTrue(data["explanation"]["text"])

    def test_chat_failure_falls_back_to_local_rules(self):
        client = mock.Mock()
        client.messages.create.side_effect = RuntimeError("timeout")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.post("/api/chat", {
                "profile": VALID, "message": "What can I replace paneer with?"})
        self.assertEqual(data["mode"], "local")
        self.assertTrue(data["reply"])

    def test_a_reply_naming_an_allergen_is_suppressed(self):
        client = self.fake_client("Just add some paneer and cheese to dinner.")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.post("/api/chat", {
                "profile": dict(VALID, allergies=["dairy"]),
                "message": "what should I add to dinner?"})
        self.assertNotIn("paneer", data["reply"].lower())
        self.assertIn("allergen", data["reply"].lower())

    def test_status_degrades_after_a_failed_call(self):
        """A configured-but-broken key must not report a working connection."""
        client = mock.Mock()
        client.messages.create.side_effect = RuntimeError("401 unauthorized")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            before = ai_service.status()
            self.assertEqual(before["mode"], "claude")
            self.assertTrue(before["connected"])

            self.make_plan()                      # triggers the failing call
            after = ai_service.status()
        self.assertEqual(after["mode"], "degraded")
        self.assertFalse(after["connected"])
        self.assertIn("RuntimeError", after["detail"])

    def test_status_recovers_after_a_successful_call(self):
        failing = mock.Mock()
        failing.messages.create.side_effect = RuntimeError("blip")
        with mock.patch.object(ai_service, "_get_client", return_value=failing):
            self.make_plan()
            self.assertEqual(ai_service.status()["mode"], "degraded")

        working = self.fake_client("Recovered explanation.")
        with mock.patch.object(ai_service, "_get_client", return_value=working):
            self.make_plan()
            self.assertEqual(ai_service.status()["mode"], "claude")

    def test_empty_model_output_falls_back(self):
        client = self.fake_client("")
        with mock.patch.object(ai_service, "_get_client", return_value=client):
            data = self.make_plan()
        self.assertEqual(data["explanation"]["mode"], "local")

    def test_explanation_can_be_skipped(self):
        response = self.client.post("/api/plan", json=dict(VALID, explain=False))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["explanation"]["text"], "")


if __name__ == "__main__":
    unittest.main()
