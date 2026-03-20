"""
URL patterns for the monitor application.

All paths are mounted under /api/ by the root URLconf,
so the full URLs are /api/keywords/, /api/scan/, etc.
"""

from django.urls import path

from . import views

app_name = "monitor"

urlpatterns = [
    # API discovery
    path("", views.APIRootView.as_view(), name="api-root"),

    # Keywords management
    path("keywords/", views.KeywordListCreateView.as_view(), name="keyword-list-create"),

    # Scan trigger
    path("scan/", views.ScanView.as_view(), name="scan"),

    # Flags review workflow
    path("flags/", views.FlagListView.as_view(), name="flag-list"),
    path("flags/<int:pk>/", views.FlagDetailView.as_view(), name="flag-detail"),

    # Ingested content (read-only, for debugging / verification)
    path("content-items/", views.ContentItemListView.as_view(), name="content-item-list"),
]
