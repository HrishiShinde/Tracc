# Generated manually: additive Calorie Shalorie schema.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL), ("food", "0001_initial")]
    operations = [
        migrations.AddField(model_name="intakeitem", name="carbs", field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
        migrations.AddField(model_name="intakeitem", name="fat", field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
        migrations.AddField(model_name="intakeitem", name="fiber", field=models.DecimalField(blank=True, decimal_places=3, max_digits=12, null=True)),
        migrations.CreateModel(name="CalShalProfile", fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ("calories_target", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("protein_target", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("carbs_target", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("fat_target", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("fiber_target", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("recommended_calories", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("recommended_protein", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("recommended_carbs", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("recommended_fat", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("recommended_fiber", models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
            ("goal", models.CharField(choices=[("lose", "Lose"), ("maintain", "Maintain"), ("gain", "Gain")], default="maintain", max_length=10)),
            ("goal_rate", models.DecimalField(blank=True, decimal_places=2, max_digits=4, null=True)),
            ("calculation_method", models.CharField(blank=True, max_length=100, null=True)),
            ("calculated_at", models.DateTimeField(blank=True, null=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="cal_shal_profile", to=settings.AUTH_USER_MODEL)),
        ]),
    ]
