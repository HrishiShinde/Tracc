from django.urls import path

from . import api_views

urlpatterns = [
    path("estimate/", api_views.estimate_intake, name="intake_estimate"),
    path("", api_views.intake_collection, name="intake_collection"),
    path("<int:pk>/", api_views.intake_detail, name="intake_detail"),
]
