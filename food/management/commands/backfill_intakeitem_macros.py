from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from food.models import IntakeItem


MACRO_FIELDS = ("carbs", "fiber", "fat")
MAX_NUTRITION_VALUE = Decimal("999999999.999")
MAX_DECIMAL_PLACES = 3


def parse_macro_value(value):
    """Return a database-safe Decimal, or None for an unusable legacy value."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0 or amount > MAX_NUTRITION_VALUE:
        return None
    if max(0, -amount.as_tuple().exponent) > MAX_DECIMAL_PLACES:
        return None
    return amount


class Command(BaseCommand):
    help = (
        "Copy carbs, fiber, and fat from legacy other_macros JSON into nullable "
        "IntakeItem columns. Defaults to a dry run; use --apply to write changes."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="Persist changes. Without this flag, only report what would change.",
        )
        parser.add_argument(
            "--batch-size", type=int, default=500,
            help="Number of IntakeItems to process/update per batch (default: 500).",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")

        queryset = IntakeItem.objects.filter(
            Q(carbs__isnull=True) | Q(fiber__isnull=True) | Q(fat__isnull=True),
            other_macros__isnull=False,
        ).order_by("pk")

        counts = {field: 0 for field in MACRO_FIELDS}
        invalid = {field: 0 for field in MACRO_FIELDS}
        scanned = 0
        pending = []

        def flush():
            if pending and options["apply"]:
                with transaction.atomic():
                    IntakeItem.objects.bulk_update(
                        pending, list(MACRO_FIELDS), batch_size=batch_size,
                    )
            pending.clear()

        for item in queryset.iterator(chunk_size=batch_size):
            scanned += 1
            macros = item.other_macros
            if not isinstance(macros, dict):
                continue

            changed = False
            for field in MACRO_FIELDS:
                if getattr(item, field) is not None or field not in macros:
                    continue
                value = parse_macro_value(macros[field])
                if value is None:
                    invalid[field] += 1
                    continue
                setattr(item, field, value)
                counts[field] += 1
                changed = True

            if changed:
                pending.append(item)
                if len(pending) >= batch_size:
                    flush()

        flush()
        mode = "Applied" if options["apply"] else "Dry run: would update"
        self.stdout.write(f"{mode} values for {scanned} candidate IntakeItems:")
        for field in MACRO_FIELDS:
            self.stdout.write(f"  {field}: {counts[field]}" + (f" (invalid skipped: {invalid[field]})" if invalid[field] else ""))
        if not options["apply"]:
            self.stdout.write("No database changes made. Re-run with --apply to persist these values.")
        else:
            self.stdout.write("Legacy other_macros JSON was preserved.")
