from django.urls import path

from .admin_portal_views import system_admin_dashboard_view

app_name = "system_admin"

urlpatterns = [
    path("", system_admin_dashboard_view, name="dashboard"),
]
