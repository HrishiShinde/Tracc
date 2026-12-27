from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from rest_framework import serializers

from .models import CalShalProfile, Intake, IntakeItem


MAX_NUTRITION_VALUE = Decimal("999999999.999")


def validate_macros(value):
    if value is None:
        return value
    if not isinstance(value, dict):
        raise serializers.ValidationError("Must be a JSON object of numeric macro values.")
    normalized = {}
    for name, amount in value.items():
        if not isinstance(name, str) or not name:
            raise serializers.ValidationError("Macro names must be non-empty strings.")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise serializers.ValidationError({name: "Must be a non-negative number."})
        try:
            number = Decimal(str(amount))
        except (InvalidOperation, ValueError):
            raise serializers.ValidationError({name: "Must be a valid number."})
        if not number.is_finite() or number < 0 or number > MAX_NUTRITION_VALUE:
            raise serializers.ValidationError({name: "Must be between 0 and 999999999.999."})
        if max(0, -number.as_tuple().exponent) > 3:
            raise serializers.ValidationError({name: "Use no more than 3 decimal places."})
        normalized[name] = float(number)
    return normalized


class IntakeItemReadSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(read_only=True)
    food = serializers.CharField(read_only=True, allow_null=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False,
    )
    unit = serializers.CharField(read_only=True, allow_null=True)
    calorie = serializers.DecimalField(
        max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False,
    )
    protein = serializers.DecimalField(
        max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False,
    )
    carbs = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False)
    fat = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False)
    fiber = serializers.DecimalField(max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False)
    other_macros = serializers.JSONField(read_only=True, allow_null=True)
    created_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = IntakeItem
        fields = (
            "id", "food", "quantity", "unit", "calorie", "protein",
            "carbs", "fat", "fiber", "other_macros", "created_at",
        )


class IntakeItemWriteSerializer(serializers.ModelSerializer):
    food = serializers.CharField(allow_blank=False, trim_whitespace=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0,
        required=False, allow_null=True, coerce_to_string=False,
    )
    unit = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    calorie = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0, coerce_to_string=False,
    )
    protein = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0, coerce_to_string=False,
    )
    carbs = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, coerce_to_string=False)
    fat = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, coerce_to_string=False)
    fiber = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, coerce_to_string=False)
    other_macros = serializers.JSONField(required=False, allow_null=True, default=dict)

    class Meta:
        model = IntakeItem
        fields = ("food", "quantity", "unit", "calorie", "protein", "carbs", "fat", "fiber", "other_macros")

    def validate_other_macros(self, value):
        return validate_macros(value)

    def validate(self, attrs):
        extra = attrs.get("other_macros")
        if isinstance(extra, dict):
            extra = dict(extra)
            for key, field in (("carbs", "carbs"), ("fat", "fat"), ("fiber", "fiber")):
                if key in extra:
                    if attrs.get(field) is None:
                        attrs[field] = Decimal(str(extra[key]))
                    extra.pop(key)
            attrs["other_macros"] = extra
        return attrs


class IntakeReadSerializer(serializers.ModelSerializer):
    total_calories = serializers.DecimalField(
        max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False,
    )
    total_protein = serializers.DecimalField(
        max_digits=12, decimal_places=3, read_only=True, allow_null=True, coerce_to_string=False,
    )
    items = IntakeItemReadSerializer(many=True, read_only=True)

    class Meta:
        model = Intake
        fields = (
            "id", "created_at", "logged_at", "meal_type", "user_log",
            "llm_response", "total_calories", "total_protein", "items",
        )


class IntakeWriteSerializer(serializers.ModelSerializer):
    meal_type = serializers.ChoiceField(
        choices=Intake.MEAL_TYPE_CHOICES, required=False, allow_null=True,
    )
    items = IntakeItemWriteSerializer(many=True, required=True, allow_empty=False)

    class Meta:
        model = Intake
        fields = ("meal_type", "logged_at", "user_log", "llm_response", "items")

    def to_internal_value(self, data):
        if self.instance is not None and isinstance(data, dict) and "llm_response" in data:
            raise serializers.ValidationError({"llm_response": "This field cannot be changed after creation."})
        if isinstance(data, dict):
            forbidden = {
                key: "This value is set by the server and cannot be supplied."
                for key in ("user", "user_id", "total_calories", "total_protein")
                if key in data
            }
            if forbidden:
                raise serializers.ValidationError(forbidden)
        return super().to_internal_value(data)

    @staticmethod
    def _totals(items_data):
        calories = sum((item.get("calorie") or Decimal("0") for item in items_data), Decimal("0"))
        protein = sum((item.get("protein") or Decimal("0") for item in items_data), Decimal("0"))
        if calories > MAX_NUTRITION_VALUE or protein > MAX_NUTRITION_VALUE:
            raise serializers.ValidationError({
                "items": "Combined nutritional totals exceed the supported decimal range."
            })
        return calories, protein

    @staticmethod
    def _replace_items(instance, items_data):
        instance.items.all().delete()
        IntakeItem.objects.bulk_create([
            IntakeItem(intake=instance, **item_data) for item_data in items_data
        ])
        instance.total_calories, instance.total_protein = IntakeWriteSerializer._totals(items_data)
        instance.save(update_fields=("total_calories", "total_protein"))

    @transaction.atomic
    def create(self, validated_data):
        items_data = validated_data.pop("items")
        instance = Intake.objects.create(user=self.context["request"].user, **validated_data)
        self._replace_items(instance, items_data)
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if validated_data:
            instance.save(update_fields=tuple(validated_data.keys()))
        if items_data is not None:
            self._replace_items(instance, items_data)
        return instance


class EstimateRequestSerializer(serializers.Serializer):
    user_log = serializers.CharField(max_length=5000, allow_blank=False, trim_whitespace=True)


class EstimateItemSerializer(serializers.Serializer):
    food = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0,
        required=False, allow_null=True, coerce_to_string=False, default=None,
    )
    unit = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None)
    calorie = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, default=None, coerce_to_string=False,
    )
    protein = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, default=None, coerce_to_string=False,
    )
    carbs = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, default=None, coerce_to_string=False)
    fat = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, default=None, coerce_to_string=False)
    fiber = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, allow_null=True, default=None, coerce_to_string=False)
    other_macros = serializers.JSONField(required=False, allow_null=False, default=dict)

    def validate_other_macros(self, value):
        return validate_macros(value)


class EstimateOutputSerializer(serializers.Serializer):
    items = EstimateItemSerializer(many=True, allow_empty=False)
    estimation_notes = serializers.CharField(max_length=2000, allow_blank=False)


class ProfileWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = CalShalProfile
        fields = ("calories_target", "protein_target", "carbs_target", "fat_target", "fiber_target", "goal", "goal_rate")
        extra_kwargs = {field: {"required": False, "allow_null": True, "min_value": 0} for field in (
            "calories_target", "protein_target", "carbs_target", "fat_target", "fiber_target", "goal_rate"
        )}

    def validate_goal_rate(self, value):
        if value is not None and value > Decimal("0.5"):
            raise serializers.ValidationError("Must not exceed 0.5 kg per week.")
        return value

    def validate(self, attrs):
        goal = attrs.get("goal", getattr(self.instance, "goal", "maintain"))
        rate = attrs.get("goal_rate", getattr(self.instance, "goal_rate", None))
        if goal == "maintain" and "goal_rate" in attrs and rate is not None:
            raise serializers.ValidationError({"goal_rate": "Must be null for maintain goal."})
        if goal != "maintain" and rate is None and ("goal" in attrs or self.instance is None):
            raise serializers.ValidationError({"goal_rate": "Required for lose or gain goal."})
        return attrs

    def update(self, instance, validated_data):
        if validated_data.get("goal") == "maintain":
            validated_data["goal_rate"] = None
        return super().update(instance, validated_data)


class CalShalProfileReadSerializer(serializers.ModelSerializer):
    targets_configured = serializers.SerializerMethodField()

    class Meta:
        model = CalShalProfile
        exclude = ("user",)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for nutrient in ("calories", "protein", "carbs", "fat", "fiber"):
            for prefix, suffix in (("", "_target"), ("recommended_", "")):
                field = f"{prefix}{nutrient}{suffix}"
                value = getattr(instance, field)
                data[field] = int(Decimal(str(value)).to_integral_value(rounding=ROUND_HALF_UP)) if value is not None else None
        return data

    def get_targets_configured(self, obj):
        return any(getattr(obj, f"{n}_target") is not None for n in ("calories", "protein", "carbs", "fat", "fiber"))


class CalculationInputSerializer(serializers.Serializer):
    goal = serializers.ChoiceField(choices=("lose", "maintain", "gain"), required=False, default="maintain")
    goal_rate = serializers.DecimalField(max_digits=4, decimal_places=2, min_value=Decimal("0.01"), max_value=Decimal("0.5"), required=False, allow_null=True)

    def validate(self, attrs):
        if attrs["goal"] == "maintain" and attrs.get("goal_rate") is not None:
            raise serializers.ValidationError({"goal_rate": "Must be null for maintain goal."})
        if attrs["goal"] != "maintain" and attrs.get("goal_rate") is None:
            raise serializers.ValidationError({"goal_rate": "Required for lose or gain goal."})
        return attrs


class StandaloneCalculationSerializer(CalculationInputSerializer):
    age = serializers.IntegerField(min_value=18, max_value=100)
    sex = serializers.ChoiceField(choices=("M", "F"))
    height_cm = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("100"), max_value=Decimal("250"))
    weight_kg = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("30"), max_value=Decimal("300"))
    activity_level = serializers.ChoiceField(choices=("sedentary", "light", "moderate", "very_active", "extra_active"))
