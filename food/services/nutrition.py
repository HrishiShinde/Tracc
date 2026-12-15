from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Sum
from django.utils import timezone

from weight.models import Profile

from ..models import Intake, IntakeItem

ACTIVITY_MULTIPLIERS = {
    "sedentary": Decimal("1.2"), "light": Decimal("1.375"), "moderate": Decimal("1.55"),
    "very_active": Decimal("1.725"), "extra_active": Decimal("1.9"),
}
METHOD = "mifflin_st_jeor_v1"
CENT = Decimal("0.01")


def calculate(age, sex, height_cm, weight_kg, activity_level, goal="maintain", goal_rate=None):
    if age < 18:
        raise ValueError("Calculations are supported for adults aged 18 and older.")
    if sex not in ("M", "F"):
        raise ValueError("Sex must be M or F for the selected Mifflin-St Jeor equation.")
    if not Decimal("100") <= Decimal(str(height_cm)) <= Decimal("250"):
        raise ValueError("Height must be between 100 and 250 cm.")
    if not Decimal("30") <= Decimal(str(weight_kg)) <= Decimal("300"):
        raise ValueError("Weight must be between 30 and 300 kg.")
    if activity_level not in ACTIVITY_MULTIPLIERS:
        raise ValueError("A supported activity level is required.")

    w, h = Decimal(str(weight_kg)), Decimal(str(height_cm))
    bmr = Decimal("10") * w + Decimal("6.25") * h - Decimal("5") * age + (Decimal("5") if sex == "M" else Decimal("-161"))
    tdee = bmr * ACTIVITY_MULTIPLIERS[activity_level]
    maintenance = tdee.quantize(CENT, rounding=ROUND_HALF_UP)
    adjustment = Decimal("0") if goal == "maintain" else Decimal(str(goal_rate)) * Decimal("1100")
    calories = (tdee + (adjustment if goal == "gain" else -adjustment)).quantize(CENT, rounding=ROUND_HALF_UP)
    floor = Decimal("1500") if sex == "M" else Decimal("1200")
    if calories < floor:
        raise ValueError(f"Goal calories would be below the conservative {floor} kcal/day safety floor; choose a slower rate or consult a qualified professional.")

    protein = (w * Decimal("1.6")).quantize(CENT, rounding=ROUND_HALF_UP)
    fat = (calories * Decimal("0.30") / Decimal("9")).quantize(CENT, rounding=ROUND_HALF_UP)
    carbs = ((calories - protein * 4 - fat * 9) / 4).quantize(CENT, rounding=ROUND_HALF_UP)

    if carbs < 0:
        raise ValueError("The selected body weight and calorie target do not support this macro allocation.")

    fiber = max(Decimal("25"), (calories * Decimal("14") / Decimal("1000"))).quantize(CENT, rounding=ROUND_HALF_UP)

    return {
        "bmr": bmr.quantize(CENT, rounding=ROUND_HALF_UP), "tdee": tdee.quantize(CENT, rounding=ROUND_HALF_UP),
        "maintenance_calories": maintenance, "goal_calories": calories, "protein": protein, "carbs": carbs,
        "fat": fat, "fiber": fiber, "calculation_method": METHOD,
        "assumptions": {"activity_multipliers": {k: str(v) for k, v in ACTIVITY_MULTIPLIERS.items()},
                        "goal_adjustment_kcal_per_day": str(adjustment), "macro_method": "protein 1.6 g/kg; fat 30% calories; carbohydrate remainder; fiber max(25g, 14g/1000 kcal)"},
    }


def personal_data(user):
    try:
        profile = user.profile
    except Profile.DoesNotExist:
        profile = None

    latest = profile.weightlog_set.exclude(weight__isnull=True).order_by("-date", "-id").first() if profile else None

    # Tracc has no stored activity-level field; never infer one.
    today = timezone.localdate()
    dob = profile.dob if profile else None
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day)) if dob else None
    gender = profile.gender if profile else None
    sex = gender if gender in ("M", "F") else None
    height = profile.height_cm if profile else None
    weight = latest.weight if latest else None

    data = {"age": age, "sex": sex, "height_cm": height, "weight_kg": weight,
            "activity_level": None, "weight_date": latest.date if latest else None}

    missing = []
    if age is None:
        missing.append("date_of_birth")
    elif age < 18:
        missing.append("under_18")
    if sex is None:
        missing.append("gender")
    if height is None:
        missing.append("height_cm")
    if weight is None:
        missing.append("current_weight")

    missing.append("activity_level")
    return data, missing


def daily_totals(user, start_date, end_date):
    qs = IntakeItem.objects.filter(intake__user=user, intake__logged_at__date__range=(start_date, end_date))
    rows = qs.values("intake__logged_at__date").order_by().annotate(
        item_count=Count("pk"),
        calories_total=Sum("calorie"), protein_total=Sum("protein"), carbs_total=Sum("carbs"),
        fat_total=Sum("fat"), fiber_total=Sum("fiber"),
        calorie_count=Count("calorie"), protein_count=Count("protein"), carbs_count=Count("carbs"),
        fat_count=Count("fat"), fiber_count=Count("fiber"),
    )

    item_totals = {}
    for row in rows:
        values = {}
        count_fields = {"calories": "calorie_count", "protein": "protein_count", "carbs": "carbs_count", "fat": "fat_count", "fiber": "fiber_count"}
        for key, count_field in count_fields.items():
            values[key] = row[f"{key}_total"] if row[count_field] == row["item_count"] else None
        item_totals[row["intake__logged_at__date"]] = values

    logged_dates = Intake.objects.filter(user=user, logged_at__date__range=(start_date, end_date)).values_list("logged_at__date", flat=True).distinct()
    empty = {k: None for k in ("calories", "protein", "carbs", "fat", "fiber")}

    return {day: item_totals.get(day, empty.copy()) for day in logged_dates}
