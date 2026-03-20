"""
Views for the monitor app.

These views are deliberately thin:
  - Parse HTTP input
  - Call a service or serializer
  - Return an HTTP response

No domain logic lives here. All business rules are in services.py.
"""

from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ContentItem, Flag, Keyword
from .serializers import (
    ContentItemSerializer,
    FlagReadSerializer,
    FlagUpdateSerializer,
    KeywordSerializer,
)
from .services import run_scan


class APIRootView(APIView):
    """
    GET /api/

    Self-documenting entry point that lists all available endpoints.
    Useful for developers exploring the API without reaching for docs.
    """

    def get(self, request):
        base = request.build_absolute_uri("/api/")
        return Response(
            {
                "message": "Content Monitoring & Flagging System API",
                "endpoints": {
                    "keywords": f"{base}keywords/",
                    "scan": f"{base}scan/",
                    "flags": f"{base}flags/",
                    "content_items": f"{base}content-items/",
                },
                "docs": "See README.md for full API reference and curl examples.",
            }
        )


class KeywordListCreateView(generics.ListCreateAPIView):
    """
    GET  /api/keywords/  — list all monitored keywords
    POST /api/keywords/  — add a new keyword
    """

    queryset = Keyword.objects.all()
    serializer_class = KeywordSerializer


class ScanView(APIView):
    """
    POST /api/scan/

    Triggers a full scan cycle:
      1. Fetches content from the configured source (CONTENT_SOURCE setting)
      2. Scores each item against every keyword
      3. Creates / updates flags, respecting suppression rules
      4. Returns a summary of what happened
    """

    def post(self, request):
        result = run_scan()
        return Response(result, status=status.HTTP_200_OK)


class FlagListView(generics.ListAPIView):
    """
    GET /api/flags/

    Returns a paginated list of flags. Supports query parameters:

      ?status=pending|relevant|irrelevant
      ?keyword_id=<int>
      ?include_suppressed=true   (default: false)
    """

    serializer_class = FlagReadSerializer

    def get_queryset(self):
        qs = Flag.objects.select_related("keyword", "content_item").all()

        status_param = self.request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)

        keyword_id = self.request.query_params.get("keyword_id")
        if keyword_id:
            qs = qs.filter(keyword_id=keyword_id)

        # is_suppressed is a model property — evaluated in Python.
        # This is correct and readable at the scale of this assignment.
        include_suppressed = (
            self.request.query_params.get("include_suppressed", "false").lower() == "true"
        )
        if not include_suppressed:
            suppressed_ids = [f.id for f in qs if f.is_suppressed]
            if suppressed_ids:
                qs = qs.exclude(id__in=suppressed_ids)

        return qs


class FlagDetailView(generics.RetrieveUpdateAPIView):
    """
    GET   /api/flags/{id}/  — retrieve a single flag
    PATCH /api/flags/{id}/  — update the review status
    """

    queryset = Flag.objects.select_related("keyword", "content_item").all()

    def get_serializer_class(self):
        if self.request.method in ("PATCH", "PUT"):
            return FlagUpdateSerializer
        return FlagReadSerializer

    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)


class ContentItemListView(generics.ListAPIView):
    """
    GET /api/content-items/

    Lists all ingested content items. Useful for verifying what the scan
    imported and for debugging score mismatches.

    Supports ?source=mock|devto to filter by origin.
    """

    serializer_class = ContentItemSerializer

    def get_queryset(self):
        qs = ContentItem.objects.all()
        source = self.request.query_params.get("source")
        if source:
            qs = qs.filter(source=source)
        return qs
