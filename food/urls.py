from django.urls import path

from . import api_views

urlpatterns = [
    path("estimate/", api_views.estimate_intake, name="intake_estimate"),
    path("profile/", api_views.profile_api, name="calshal_profile"),
    path("profile/apply-recommended/", api_views.apply_recommended, name="calshal_apply_recommended"),
    path("calculator/", api_views.personal_calculator, name="calshal_personal_calculator"),
    path("calculator/standalone/", api_views.standalone_calculator, name="calshal_standalone_calculator"),
    path("summary/", api_views.nutrition_summary, name="calshal_nutrition_summary"),
    path("", api_views.intake_collection, name="intake_collection"),
    path("<int:pk>/", api_views.intake_detail, name="intake_detail"),
]
