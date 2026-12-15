import json
import os

import requests
from django.conf import settings


class NutritionProviderError(Exception):
    status_code = 502
    code = "nutrition_provider_error"

    def __init__(self, detail):
        super().__init__(detail)
        self.detail = detail


class NutritionProviderNotConfigured(NutritionProviderError):
    status_code = 503
    code = "nutrition_provider_not_configured"


class NutritionProviderRateLimited(NutritionProviderError):
    status_code = 503
    code = "nutrition_provider_rate_limited"


class NutritionProviderTimeout(NutritionProviderError):
    status_code = 504
    code = "nutrition_provider_timeout"


class NutritionProviderInvalidResponse(NutritionProviderError):
    status_code = 502
    code = "nutrition_provider_invalid_response"


SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "food": {"type": "STRING"},
                    "quantity": {"type": "NUMBER", "nullable": True},
                    "unit": {"type": "STRING", "nullable": True},
                    "calorie": {"type": "NUMBER"},
                    "protein": {"type": "NUMBER", "nullable": True},
                    "carbs": {"type": "NUMBER", "nullable": True},
                    "fat": {"type": "NUMBER", "nullable": True},
                    "fiber": {"type": "NUMBER", "nullable": True},
                    "other_macros": {
                        "type": "OBJECT",
                        "properties": {
                            "carbs": {"type": "NUMBER"},
                            "fat": {"type": "NUMBER"},
                            "fiber": {"type": "NUMBER"},
                        },
                    },
                },
                "required": ["food", "other_macros"],
            },
        },
        "estimation_notes": {"type": "STRING"},
    },
    "required": ["items", "estimation_notes"],
}


def estimate_nutrition(user_log):
    api_key = getattr(settings, "GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise NutritionProviderNotConfigured(
            "Nutrition estimation is not configured. Set GEMINI_API_KEY on the backend."
        )

    model = getattr(settings, "GEMINI_MODEL", "") or os.environ.get(
        "GEMINI_MODEL", "gemini-3.5-flash-lite"
    )
    prompt = (
        "Estimate nutrition for the foods in this meal description. Return only the requested JSON. "
        "Identify each distinct food, estimate a sensible quantity and unit, and estimate calories, protein, carbs, fat, and fiber per item when reasonably estimable. Put only additional nutrients such as sugar and sodium in other_macros. "
        "For Indian homemade foods, use typical preparation assumptions and say when assumptions "
        "matter. Values are estimates, never exact. Avoid excessive decimal precision. If a quantity "
        "cannot reasonably be inferred, use null for quantity and unit. Do not add foods the user did "
        "not mention. Keep estimation_notes concise and mention material assumptions.\n\n"
        f"Meal description: {user_log}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    try:
        response = requests.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseSchema": SCHEMA,
                    "temperature": 0.2,
                    "maxOutputTokens": 2048,
                },
            },
            timeout=(5, 30),
        )
    except requests.Timeout as exc:
        raise NutritionProviderTimeout(
            "The nutrition provider timed out. Please try again."
        ) from exc
    except requests.RequestException as exc:
        raise NutritionProviderError(
            "The nutrition provider could not be reached. Please try again."
        ) from exc

    if response.status_code == 429:
        raise NutritionProviderRateLimited(
            "The nutrition provider is temporarily rate-limited. Please try again shortly."
        )
    if response.status_code >= 400:
        print(response.__dict__)
        raise NutritionProviderError(
            "The nutrition provider could not complete the estimate."
        )
    try:
        body = response.json()
        parts = body["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts)
        parsed = json.loads(
            text,
            parse_constant=lambda constant: (_ for _ in ()).throw(ValueError(constant)),
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise NutritionProviderInvalidResponse(
            "The nutrition provider returned an invalid estimate."
        )
    if not isinstance(parsed, dict):
        raise NutritionProviderInvalidResponse(
            "The nutrition provider returned an invalid estimate."
        )
    return parsed
