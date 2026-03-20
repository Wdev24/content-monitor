"""
Root URL configuration.

All application endpoints are namespaced under /api/ — this is standard
practice and makes it straightforward to add versioning (/api/v2/) later
without changing the app-level URL file.
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("monitor.urls", namespace="monitor")),
]
