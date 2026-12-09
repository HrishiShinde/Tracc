from decimal import Decimal

from django.http import Http404
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import Intake
from .serializers import (
    EstimateOutputSerializer,
    EstimateRequestSerializer,
    IntakeReadSerializer,
    IntakeWriteSerializer,
    MAX_NUTRITION_VALUE,
)
from .services.gemini import NutritionProviderError, estimate_nutrition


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
        queryset = queryset.filter(logged_at__date=_parse_date("date", date_value))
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
        return Response(IntakeReadSerializer(queryset, many=True).data)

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
    total_calories = sum((item["calorie"] for item in items), Decimal("0"))
    total_protein = sum((item["protein"] for item in items), Decimal("0"))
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
        normalized_items.append({
            "food": item["food"],
            "quantity": float(item["quantity"]) if item["quantity"] is not None else None,
            "unit": item["unit"],
            "calorie": float(item["calorie"]),
            "protein": float(item["protein"]),
            "other_macros": item["other_macros"],
        })

    return Response({
        "user_log": user_log,
        "items": normalized_items,
        "total_calories": float(total_calories),
        "total_protein": float(total_protein),
        "estimation_notes": output_serializer.validated_data["estimation_notes"],
    })
