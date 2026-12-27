from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import CalShalProfile, Intake
from .serializers import (
    EstimateOutputSerializer,
    EstimateRequestSerializer,
    IntakeReadSerializer,
    IntakeWriteSerializer,
    MAX_NUTRITION_VALUE,
    ProfileWriteSerializer, CalShalProfileReadSerializer, CalculationInputSerializer,
    StandaloneCalculationSerializer,
)
from .services.gemini import NutritionProviderError, estimate_nutrition
from .services.nutrition import calculate, daily_totals, personal_data, ACTIVITY_MULTIPLIERS
JWT_AUTH = [JWTAuthentication]
AUTHENTICATED = [IsAuthenticated]


def _parse_date(name, value):
    parsed = parse_date(value)
    if parsed is None:
        raise ValidationError({name: "Use the YYYY-MM-DD date format."})
    return parsed


def _filtered_intakes(request):
    queryset = Intake.objects.filter(user=request.user).prefetch_related("items")
    date_value = request.query_params.get("date")
    from_value = request.query_params.get("from")
    to_value = request.query_params.get("to")

    if date_value is not None and (from_value is not None or to_value is not None):
        raise ValidationError({"date": "Use date or from/to, not both."})
    if date_value is not None:
        selected = _parse_date("date", date_value)
        queryset = queryset.filter(logged_at__date=selected)
    elif from_value is not None or to_value is not None:
        if from_value is None or to_value is None:
            raise ValidationError({"date_range": "Provide both from and to dates."})
        start = _parse_date("from", from_value)
        end = _parse_date("to", to_value)
        if start > end:
            raise ValidationError({"date_range": "from must be on or before to."})
        queryset = queryset.filter(logged_at__date__range=(start, end))

    return queryset.order_by("-logged_at", "-id")


@api_view(["GET", "POST"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def intake_collection(request):
    if request.method == "GET":
        queryset = _filtered_intakes(request)
        results = IntakeReadSerializer(queryset, many=True).data
        if request.query_params.get("date"):
            day = _parse_date("date", request.query_params["date"])
            totals = daily_totals(request.user, day, day).get(day, {k: None for k in ("calories", "protein", "carbs", "fat", "fiber")})
            profile = getattr(request.user, "cal_shal_profile", None)
            targets = CalShalProfileReadSerializer(profile).data if profile else None
            daily_context = {"totals": totals, "targets": targets, "targets_configured": bool(targets and targets["targets_configured"])}
            for result in results:
                result["daily_nutrition"] = daily_context
        return Response(results)

    serializer = IntakeWriteSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    intake = serializer.save()
    return Response(IntakeReadSerializer(intake).data, status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH", "DELETE"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def intake_detail(request, pk):
    try:
        intake = Intake.objects.filter(user=request.user).prefetch_related("items").get(pk=pk)
    except Intake.DoesNotExist as exc:
        raise Http404 from exc

    if request.method == "GET":
        return Response(IntakeReadSerializer(intake).data)
    if request.method == "PATCH":
        serializer = IntakeWriteSerializer(
            intake, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        intake = serializer.save()
        return Response(IntakeReadSerializer(intake).data)

    intake.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def estimate_intake(request):
    request_serializer = EstimateRequestSerializer(data=request.data)
    request_serializer.is_valid(raise_exception=True)
    user_log = request_serializer.validated_data["user_log"]

    try:
        raw_estimate = estimate_nutrition(user_log)
    except NutritionProviderError as exc:
        return Response(
            {"detail": exc.detail, "code": exc.code},
            status=exc.status_code,
        )

    output_serializer = EstimateOutputSerializer(data=raw_estimate)
    if not output_serializer.is_valid():
        return Response(
            {
                "detail": "Nutrition provider returned invalid nutrition data.",
                "code": "nutrition_provider_invalid_response",
                "errors": output_serializer.errors,
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    items = output_serializer.validated_data["items"]
    known_calories = [item["calorie"] for item in items if item["calorie"] is not None]
    known_protein = [item["protein"] for item in items if item["protein"] is not None]
    total_calories = sum(known_calories, Decimal("0"))
    total_protein = sum(known_protein, Decimal("0"))
    if total_calories > MAX_NUTRITION_VALUE or total_protein > MAX_NUTRITION_VALUE:
        return Response(
            {
                "detail": "Nutrition provider returned totals outside the supported range.",
                "code": "nutrition_provider_invalid_response",
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    normalized_items = []
    for item in items:
        old_macros = item["other_macros"]
        carbs = item.get("carbs") if item.get("carbs") is not None else old_macros.get("carbs")
        fat = item.get("fat") if item.get("fat") is not None else old_macros.get("fat")
        fiber = item.get("fiber") if item.get("fiber") is not None else old_macros.get("fiber")
        normalized_items.append({
            "food": item["food"],
            "quantity": float(item["quantity"]) if item["quantity"] is not None else None,
            "unit": item["unit"],
            "calorie": float(item["calorie"]) if item["calorie"] is not None else None,
            "protein": float(item["protein"]) if item["protein"] is not None else None,
            "carbs": float(carbs) if carbs is not None else None,
            "fat": float(fat) if fat is not None else None,
            "fiber": float(fiber) if fiber is not None else None,
            "other_macros": {k: v for k, v in old_macros.items() if k not in ("carbs", "fat", "fiber")},
        })

    return Response({
        "user_log": user_log,
        "items": normalized_items,
        "total_calories": float(total_calories) if known_calories else None,
        "total_protein": float(total_protein) if known_protein else None,
        "estimation_notes": output_serializer.validated_data["estimation_notes"],
    })

@api_view(["GET", "PUT"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def profile_api(request):
    profile = getattr(request.user, "cal_shal_profile", None)
    if request.method == "GET":
        if profile is None:
            return Response({"configured": False, "profile": None})
        return Response({"configured": CalShalProfileReadSerializer(profile).data["targets_configured"], "profile": CalShalProfileReadSerializer(profile).data})

    serializer = ProfileWriteSerializer(profile, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    profile = serializer.save(user=request.user)
    return Response(CalShalProfileReadSerializer(profile).data)


@api_view(["POST"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def apply_recommended(request):
    profile = getattr(request.user, "cal_shal_profile", None)
    if profile is None or profile.recommended_calories is None:
        raise ValidationError({"detail": "No personal calculator recommendations are available to apply."})

    for nutrient in ("calories", "protein", "carbs", "fat", "fiber"):
        value = getattr(profile, f"recommended_{nutrient}")
        if value is not None:
            if nutrient == "calories":
                value = (value / Decimal("10")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("10")
            else:
                value = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        setattr(profile, f"{nutrient}_target", value)

    profile.save(update_fields=[f"{n}_target" for n in ("calories", "protein", "carbs", "fat", "fiber")] + ["updated_at"])
    return Response(CalShalProfileReadSerializer(profile).data)


def _calculation_response(input_data):
    try:
        return calculate(**input_data)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ValidationError({"calculation": str(exc)}) from exc


@api_view(["GET", "POST"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def personal_calculator(request):
    data, missing = personal_data(request.user)
    if request.method == "GET":
        return Response({"available_data": data, "missing": missing, "activity_levels": list(ACTIVITY_MULTIPLIERS)}, status=400 if missing else 200)

    serializer = CalculationInputSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    activity = request.data.get("activity_level")
    if any(item != "activity_level" for item in missing):
        raise ValidationError({"missing": missing, "available_data": data})

    if activity not in ACTIVITY_MULTIPLIERS:
        raise ValidationError({"activity_level": "Required; Tracc does not store this value."})

    calculation_data = {key: data[key] for key in ("age", "sex", "height_cm", "weight_kg" )}
    result = _calculation_response({**calculation_data, "activity_level": activity, **serializer.validated_data})
    profile, _ = CalShalProfile.objects.get_or_create(user=request.user)

    for key, source in (("calories", "goal_calories"), ("protein", "protein"), ("carbs", "carbs"), ("fat", "fat"), ("fiber", "fiber")):
        setattr(profile, f"recommended_{key}", result[source])

    profile.goal = serializer.validated_data["goal"]
    profile.goal_rate = serializer.validated_data.get("goal_rate")
    profile.calculation_method = result["calculation_method"]
    profile.calculated_at = timezone.now()
    profile.save()

    return Response({**result, "source_data": data, "active_targets_changed": False, "profile": CalShalProfileReadSerializer(profile).data})


@api_view(["POST"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def standalone_calculator(request):
    serializer = StandaloneCalculationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    result = _calculation_response(serializer.validated_data)

    return Response(result)


@api_view(["GET"])
@authentication_classes(JWT_AUTH)
@permission_classes(AUTHENTICATED)
def nutrition_summary(request):
    today = timezone.localdate()
    start_raw, end_raw = request.query_params.get("start_date"), request.query_params.get("end_date")

    if not start_raw and not end_raw:
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif not start_raw or not end_raw:
        raise ValidationError({"date_range": "Provide both start_date and end_date."})
    else:
        start, end = _parse_date("start_date", start_raw), _parse_date("end_date", end_raw)

    if start > end:
        raise ValidationError({"date_range": "start_date must be on or before end_date."})

    if (end - start).days > 365:
        raise ValidationError({"date_range": "Date ranges may not exceed 366 days."})

    totals = daily_totals(request.user, start, end)
    days = []
    for i in range((end - start).days + 1):
        day = start + timedelta(days=i)
        val = totals.get(day)
        days.append({"date": day.isoformat(), "logged": val is not None, **(val or {k: None for k in ("calories", "protein", "carbs", "fat", "fiber")})})

    logged = [v for v in totals.values()]
    aggregate = {}
    for key in ("calories", "protein", "carbs", "fat", "fiber"):
        values = [day[key] for day in logged if day[key] is not None]
        aggregate[f"total_{key}"] = sum(values, Decimal("0")) if values else None
        aggregate[f"average_daily_{key}"] = (sum(values, Decimal("0")) / len(values)).quantize(Decimal("0.01")) if values else None

    return Response({"start_date": start.isoformat(), "end_date": end.isoformat(), "logged_days": len(logged), "range_days": len(days), **aggregate, "daily_breakdown": days})
