import json
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from requests import Timeout
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from .models import CalShalProfile, Intake, IntakeItem
from weight.models import Profile as TraccProfile, WeightLog


User = get_user_model()


@override_settings(SIMPLE_JWT={**django_settings.SIMPLE_JWT, "SIGNING_KEY": "test-only-jwt-signing-key-long-enough-for-hs256"})
class FoodApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="alice", email="alice@example.com", password="correct horse battery staple"
        )
        self.other_user = User.objects.create_user(
            username="bob", email="bob@example.com", password="another correct password"
        )
        self.client = APIClient()
        self.authenticate_as(self.user)

    def authenticate_as(self, user):
        refresh = RefreshToken.for_user(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
        return str(refresh)

    def create_payload(self, logged_at="2026-12-09T13:30:00+05:30"):
        return {
            "meal_type": "lunch",
            "logged_at": logged_at,
            "user_log": "2 chapatis and aloo gobi",
            "llm_response": {"model": "estimate-preview"},
            "items": [
                {
                    "food": "Chapati", "quantity": 2, "unit": "pieces",
                    "calorie": 220, "protein": 6,
                    "other_macros": {"carbs": 42, "fat": 3, "fiber": 5},
                },
                {
                    "food": "Aloo gobi", "quantity": 250, "unit": "g",
                    "calorie": 280, "protein": 7,
                    "other_macros": {"carbs": 30.5, "fat": 9.25},
                },
            ],
        }

    def create_intake(self, user, logged_at, calories=200, protein=8):
        intake = Intake.objects.create(
            user=user, logged_at=logged_at, meal_type="lunch",
            user_log="test meal", total_calories=calories, total_protein=protein,
        )
        IntakeItem.objects.create(
            intake=intake, food="Test food", quantity=1, unit="portion",
            calorie=calories, protein=protein, other_macros={},
        )
        return intake

    def test_login_returns_access_refresh_and_safe_user_fields(self):
        response = self.client.post(
            "/api/auth/login/",
            {"username": "alice", "password": "correct horse battery staple"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["access"])
        self.assertTrue(data["refresh"])
        self.assertEqual(data["user"], {
            "id": self.user.pk,
            "username": "alice",
            "email": "alice@example.com",
        })
        self.assertNotIn("password", data["user"])

    def test_login_rejects_invalid_credentials(self):
        response = self.client.post(
            "/api/auth/login/", {"username": "alice", "password": "wrong"}, format="json"
        )
        self.assertEqual(response.status_code, 401)

    def test_refresh_returns_access_token_and_rejects_invalid_token(self):
        refresh = str(RefreshToken.for_user(self.user))
        response = self.client.post("/api/token/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["access"])
        invalid = self.client.post(
            "/api/token/refresh/", {"refresh": "not-a-jwt"}, format="json"
        )
        self.assertEqual(invalid.status_code, 401)
        expired = RefreshToken.for_user(self.user)
        expired.set_exp(from_time=timezone.now() - timedelta(days=8))
        expired_response = self.client.post(
            "/api/token/refresh/", {"refresh": str(expired)}, format="json"
        )
        self.assertEqual(expired_response.status_code, 401)

    def test_intake_apis_require_jwt(self):
        response = APIClient().get("/api/intakes/")
        self.assertEqual(response.status_code, 401)

    def test_create_saves_nested_items_and_recalculates_totals(self):
        payload = self.create_payload()
        payload["total_calories"] = 1
        payload["total_protein"] = 1
        response = self.client.post("/api/intakes/", payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Intake.objects.exists())

        payload.pop("total_calories")
        payload.pop("total_protein")
        response = self.client.post("/api/intakes/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(response.data["items"]), 2)
        self.assertEqual(response.data["total_calories"], 500)
        self.assertEqual(response.data["total_protein"], 13)
        json_result = response.json()
        self.assertIsInstance(json_result["total_calories"], (int, float))
        self.assertIsInstance(json_result["items"][0]["calorie"], (int, float))
        self.assertEqual(response.data["user_log"], payload["user_log"])
        self.assertEqual(response.data["llm_response"], payload["llm_response"])
        self.assertEqual(Intake.objects.get().user, self.user)

    def test_create_rejects_invalid_meal_type_and_negative_nutrition(self):
        payload = self.create_payload()
        payload["meal_type"] = "brunch"
        self.assertEqual(self.client.post("/api/intakes/", payload, format="json").status_code, 400)
        payload = self.create_payload()
        payload["meal_type"] = ""
        self.assertEqual(self.client.post("/api/intakes/", payload, format="json").status_code, 400)
        payload = self.create_payload()
        payload["items"][0]["calorie"] = -1
        self.assertEqual(self.client.post("/api/intakes/", payload, format="json").status_code, 400)
        self.assertFalse(Intake.objects.exists())

    def test_list_supports_single_date_and_inclusive_date_range(self):
        self.create_intake(self.user, timezone.make_aware(datetime(2026, 12, 9, 8, 0)))
        self.create_intake(self.user, timezone.make_aware(datetime(2026, 12, 15, 8, 0)))
        self.create_intake(self.user, timezone.make_aware(datetime(2026, 12, 19, 8, 0)))
        self.create_intake(self.other_user, timezone.make_aware(datetime(2026, 12, 9, 9, 0)))

        one_day = self.client.get("/api/intakes/?date=2026-12-09")
        self.assertEqual(one_day.status_code, 200)
        self.assertEqual(len(one_day.data), 1)
        self.assertEqual(len(one_day.data[0]["items"]), 1)

        date_range = self.client.get("/api/intakes/?from=2026-12-09&to=2026-12-18")
        self.assertEqual(date_range.status_code, 200)
        self.assertEqual(len(date_range.data), 2)
        self.assertGreaterEqual(date_range.data[0]["logged_at"], date_range.data[1]["logged_at"])
        self.assertEqual(self.client.get("/api/intakes/?from=bad&to=2026-12-18").status_code, 400)

    def test_retrieve_enforces_owner_isolation(self):
        own = self.create_intake(self.user, timezone.now())
        other = self.create_intake(self.other_user, timezone.now())
        self.assertEqual(self.client.get(f"/api/intakes/{own.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/intakes/{other.pk}/").status_code, 404)
        self.assertEqual(
            self.client.patch(f"/api/intakes/{other.pk}/", {"user_log": "intrusion"}, format="json").status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/api/intakes/{other.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/api/intakes/999999/").status_code, 404)

    def test_patch_replaces_items_and_recalculates_totals(self):
        intake = self.create_intake(self.user, timezone.now())
        response = self.client.patch(
            f"/api/intakes/{intake.pk}/",
            {
                "meal_type": "dinner",
                "user_log": "Updated meal",
                "items": [
                    {"food": "Rice", "quantity": 100, "unit": "g", "calorie": 130, "protein": 2.7, "other_macros": {}},
                    {"food": "Dal", "quantity": 150, "unit": "g", "calorie": 175.5, "protein": 9.2, "other_macros": {}},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["meal_type"], "dinner")
        self.assertEqual(response.data["total_calories"], Decimal("305.500"))
        self.assertEqual(response.data["total_protein"], Decimal("11.900"))
        self.assertEqual(intake.items.count(), 2)

    def test_delete_cascades_to_items(self):
        intake = self.create_intake(self.user, timezone.now())
        item_id = intake.items.get().pk
        response = self.client.delete(f"/api/intakes/{intake.pk}/")
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Intake.objects.filter(pk=intake.pk).exists())
        self.assertFalse(IntakeItem.objects.filter(pk=item_id).exists())

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("food.services.gemini.requests.post")
    def test_estimate_validates_and_returns_provider_data_without_saving(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": json.dumps({
                "items": [{
                    "food": "Chapati", "quantity": 2, "unit": "pieces",
                    "calorie": 220, "protein": 6,
                    "other_macros": {"carbs": 42, "fat": 3, "fiber": 5},
                }],
                "estimation_notes": "Approximate; homemade size may vary.",
            })}]}}]
        }
        response = self.client.post(
            "/api/intakes/estimate/", {"user_log": "2 chapatis"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total_calories"], 220)
        self.assertEqual(response.data["total_protein"], 6)
        self.assertFalse(Intake.objects.exists())
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "test-key")

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("food.services.gemini.requests.post")
    def test_estimate_rejects_malformed_provider_output(self, post):
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "not JSON"}]}}]
        }
        response = self.client.post(
            "/api/intakes/estimate/", {"user_log": "some food"}, format="json"
        )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["code"], "nutrition_provider_invalid_response")
        self.assertFalse(Intake.objects.exists())

    @override_settings(GEMINI_API_KEY="")
    @patch.dict("os.environ", {"GEMINI_API_KEY": ""})
    def test_estimate_reports_missing_api_key(self):
        response = self.client.post(
            "/api/intakes/estimate/", {"user_log": "some food"}, format="json"
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["code"], "nutrition_provider_not_configured")

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("food.services.gemini.requests.post")
    def test_estimate_maps_provider_failure_without_exposing_provider_body(self, post):
        post.return_value = Mock(status_code=500)
        post.return_value.text = "private provider response"
        response = self.client.post(
            "/api/intakes/estimate/", {"user_log": "some food"}, format="json"
        )
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private provider response", str(response.data))
        self.assertFalse(Intake.objects.exists())

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("food.services.gemini.requests.post", side_effect=Timeout)
    def test_estimate_maps_provider_timeout(self, post):
        response = self.client.post(
            "/api/intakes/estimate/", {"user_log": "some food"}, format="json"
        )
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.data["code"], "nutrition_provider_timeout")


class CalShalApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="calshal", password="test-password-123")
        self.client = APIClient()
        token = RefreshToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")

    def test_profile_is_not_created_by_get_and_active_edits_preserve_recommendations(self):
        response = self.client.get("/api/intakes/profile/")
        self.assertEqual(response.data, {"configured": False, "profile": None})
        self.assertFalse(CalShalProfile.objects.exists())
        profile = CalShalProfile.objects.create(user=self.user, recommended_calories=1900)
        response = self.client.put("/api/intakes/profile/", {"calories_target": 1800}, format="json")
        self.assertEqual(response.status_code, 200)
        profile.refresh_from_db()
        self.assertEqual(profile.calories_target, Decimal("1800"))
        self.assertEqual(profile.recommended_calories, Decimal("1900"))

    def test_apply_recommended_copies_values_explicitly(self):
        CalShalProfile.objects.create(user=self.user, recommended_calories=1900, recommended_protein=100, recommended_carbs=200, recommended_fat=60, recommended_fiber=28)
        response = self.client.post("/api/intakes/profile/apply-recommended/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["calories_target"], 1900)

    def test_apply_recommended_rounds_targets_and_preserves_recommendations(self):
        profile = CalShalProfile.objects.create(user=self.user)
        cases = [
            (("1844.99", "100.49", "201.50", "59.50", "28.49"), ("1840", "100", "202", "60", "28")),
            (("1845.00", "100.50", "201.49", "59.51", None), ("1850", "101", "201", "60", None)),
        ]
        nutrients = ("calories", "protein", "carbs", "fat", "fiber")
        for recommendations, targets in cases:
            with self.subTest(recommendations=recommendations):
                original = {f"recommended_{key}": Decimal(value) if value is not None else None
                            for key, value in zip(nutrients, recommendations)}
                CalShalProfile.objects.filter(pk=profile.pk).update(**original)
                response = self.client.post("/api/intakes/profile/apply-recommended/", {}, format="json")
                self.assertEqual(response.status_code, 200)
                profile.refresh_from_db()
                for key, expected in zip(nutrients, targets):
                    target = Decimal(expected) if expected is not None else None
                    self.assertEqual(getattr(profile, f"{key}_target"), target)
                    self.assertEqual(getattr(profile, f"recommended_{key}"), original[f"recommended_{key}"])
                    self.assertEqual(response.data[f"{key}_target"], int(target) if target is not None else None)

    def test_profile_returns_whole_nutrients_without_changing_stored_precision(self):
        profile = CalShalProfile.objects.create(
            user=self.user, calories_target=Decimal("1900.49"), recommended_fat=Decimal("61.50"),
            goal="lose", goal_rate=Decimal("0.25"),
        )
        response = self.client.get("/api/intakes/profile/")
        self.assertEqual(response.status_code, 200)
        data = response.data["profile"]
        self.assertEqual(data["calories_target"], 1900)
        self.assertEqual(data["recommended_fat"], 62)
        self.assertIsNone(data["protein_target"])
        self.assertEqual(data["goal_rate"], "0.25")
        profile.refresh_from_db()
        self.assertEqual(profile.calories_target, Decimal("1900.49"))
        self.assertEqual(profile.recommended_fat, Decimal("61.50"))

    def test_standalone_calculation_is_not_persisted(self):
        data = {"age": 30, "sex": "F", "height_cm": 165, "weight_kg": 65, "activity_level": "moderate", "goal": "maintain"}
        response = self.client.post("/api/intakes/calculator/standalone/", data, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["calculation_method"], "mifflin_st_jeor_v1")
        self.assertFalse(CalShalProfile.objects.exists())

    def test_standalone_rejects_underage_input(self):
        data = {"age": 17, "sex": "F", "height_cm": 165, "weight_kg": 65, "activity_level": "moderate", "goal": "maintain"}
        self.assertEqual(self.client.post("/api/intakes/calculator/standalone/", data, format="json").status_code, 400)
        self.assertFalse(CalShalProfile.objects.exists())

    def test_personal_calculation_uses_tracc_measurements_and_only_updates_recommendations(self):
        body = TraccProfile.objects.create(user=self.user, height_cm=165, dob=timezone.localdate().replace(year=timezone.localdate().year - 30), gender="F")
        WeightLog.objects.create(profile=body, date=timezone.localdate(), weight=65)
        response = self.client.post("/api/intakes/calculator/", {"goal": "maintain", "activity_level": "moderate"}, format="json")
        self.assertEqual(response.status_code, 200)
        profile = CalShalProfile.objects.get(user=self.user)
        self.assertIsNotNone(profile.recommended_calories)
        self.assertIsNone(profile.calories_target)
        self.assertFalse(response.data["active_targets_changed"])

    def test_create_moves_primary_macro_values_out_of_other_macros(self):
        payload = {"items": [{"food": "Meal", "calorie": 100, "protein": 5, "other_macros": {"carbs": 20, "fat": 3, "fiber": 4, "sodium": 50}}]}
        response = self.client.post("/api/intakes/", payload, format="json")
        self.assertEqual(response.status_code, 201)
        item = IntakeItem.objects.get()
        self.assertEqual(item.carbs, Decimal("20"))
        self.assertEqual(item.fat, Decimal("3"))
        self.assertEqual(item.fiber, Decimal("4"))
        self.assertEqual(item.other_macros, {"sodium": 50.0})

    def test_diary_date_includes_daily_aggregates(self):
        intake = Intake.objects.create(user=self.user, logged_at=timezone.now())
        IntakeItem.objects.create(intake=intake, calorie=100, protein=5, carbs=20, fat=3, fiber=4)
        response = self.client.get(f"/api/intakes/?date={timezone.localdate()}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["daily_nutrition"]["totals"]["calories"], Decimal("100"))
        self.assertEqual(response.data[0]["daily_nutrition"]["totals"]["carbs"], Decimal("20"))
    def test_summary_uses_dedicated_macros_and_preserves_unknown_as_null(self):
        day = timezone.localdate()
        intake = Intake.objects.create(user=self.user, logged_at=timezone.now())
        IntakeItem.objects.create(intake=intake, calorie=100, protein=5, fat=2, other_macros={"carbs": 99})
        response = self.client.get(f"/api/intakes/summary/?start_date={day}&end_date={day}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["logged_days"], 1)
        self.assertEqual(response.data["total_calories"], Decimal("100"))
        self.assertIsNone(response.data["total_carbs"])
