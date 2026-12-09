import uuid

from django.conf import settings
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone


class Intake(models.Model):
    MEAL_TYPE_CHOICES = [
        ("breakfast", "Breakfast"),
        ("lunch", "Lunch"),
        ("dinner", "Dinner"),
        ("snack", "Snack"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="intakes")
    created_at = models.DateTimeField(db_default=Now(), editable=False)
    logged_at = models.DateTimeField(default=timezone.now, db_default=Now())
    meal_type = models.CharField(max_length=10, choices=MEAL_TYPE_CHOICES, null=True, blank=True)
    user_log = models.TextField(null=True, blank=True)
    llm_response = models.JSONField(null=True, blank=True)
    total_calories = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    total_protein = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)

    class Meta:
        db_table = "intakes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(meal_type__isnull=True) | models.Q(meal_type__in=["breakfast", "lunch", "dinner", "snack"]),
                name="intakes_meal_type_check",
            ),
        ]
        indexes = [
            models.Index(fields=["user"], name="intakes_user_id_idx"),
            models.Index(fields=["logged_at"], name="intakes_logged_at_idx"),
            models.Index(fields=["user", "logged_at"], name="intakes_user_id_logged_at_idx"),
        ]


class IntakeItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    intake = models.ForeignKey(Intake, on_delete=models.CASCADE, related_name="items")
    food = models.TextField(null=True, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    unit = models.TextField(null=True, blank=True)
    calorie = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    protein = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    other_macros = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now(), editable=False)

    class Meta:
        db_table = "intake_items"
        indexes = [
            models.Index(fields=["intake"], name="intake_items_intake_id_idx"),
        ]
