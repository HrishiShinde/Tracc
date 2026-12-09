from django.urls import path
from django.shortcuts import redirect
from . import views
from rest_framework_simplejwt.views import TokenRefreshView

urlpatterns = [
    path('service-worker.js', views.service_worker, name='service_worker'),
    path('push/config/', views.push_config, name='push_config'),
    path('push/subscription/', views.push_subscription, name='push_subscription'),
    path('push/unsubscribe/', views.push_unsubscribe, name='push_unsubscribe'),
    # Auth
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('api/auth/login/', views.login_api, name='login_api'),
    path('api/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('logout/', views.logout_view, name='logout'),
    path('post-login/', views.redirect_after_login, name='redirect_after_login'),

    # Profile
    path('complete-profile/', views.get_more_data, name='get_more_data'),
    path('update-profile/', views.get_more_data, name='update_profile'),

    # Dashboard
    path('dashboard/', views.dashboard, name='dashboard'),
    path('weekly-summary-check/<int:pk>/', views.mark_summary_checked, name='mark_summary_checked'),

    # Logs
    path('logs/', views.weightlog_list, name='weightlog_list'),
    path('logs/add/', views.add_or_edit_weight_log, name='add_weight_log'),
    path('logs/<int:pk>/edit/', views.add_or_edit_weight_log, name='edit_weight_log'),
    path('logs/<int:pk>/delete/', views.delete_weight_log, name='delete_weight_log'),
    path('clock_in/', views.add_or_edit_weight_log, name='clock_in'),

    # Settings
    path('settings/', views.settings_views, name='settings'),
    path('settings/reset-data/', views.reset_user_data, name='reset_user_data'),
    path('settings/delete-account/', views.delete_account, name='delete_account'),
    path("import-logs/", views.import_logs, name="import_logs"),
    path("export-logs/", views.export_logs, name="export_logs"),

    # Analytics
    path('analytics/', views.analytics, name='analytics'),

    # Health.
    path("health/", views.health_view, name="health_page"),
    path("healthz/", views.health_json, name="health_json"),\
    
    # Weekly summary.
    path("run-weekly-summary/", views.run_weekly_summary, name="run_weekly_summary"),
    path("run-daily-push-reminders/", views.run_daily_push_reminders, name="run_daily_push_reminders"),

    # Catch-all empty path redirect
    path('', lambda request: redirect('dashboard'), name='home_redirect'),
]
