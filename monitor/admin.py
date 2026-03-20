"""
Django Admin configuration for the Content Monitoring & Flagging System.

The admin panel provides a quick internal interface for:
  - Inspecting and managing keywords
  - Browsing ingested content items
  - Reviewing flags (including a visual suppressed indicator)
"""

from django.contrib import admin
from django.utils.html import format_html

from .models import ContentItem, Flag, Keyword

admin.site.site_header = "Content Monitor Admin"
admin.site.site_title = "Content Monitor"
admin.site.index_title = "Dashboard"


@admin.register(Keyword)
class KeywordAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "flag_count", "created_at"]
    search_fields = ["name"]
    ordering = ["name"]
    readonly_fields = ["created_at"]

    @admin.display(description="Flags")
    def flag_count(self, obj: Keyword) -> int:
        return obj.flags.count()


@admin.register(ContentItem)
class ContentItemAdmin(admin.ModelAdmin):
    list_display = ["id", "title", "source", "last_updated", "flag_count", "created_at"]
    list_filter = ["source"]
    search_fields = ["title", "body"]
    ordering = ["-last_updated"]
    readonly_fields = ["created_at"]

    @admin.display(description="Flags")
    def flag_count(self, obj: ContentItem) -> int:
        return obj.flags.count()


@admin.register(Flag)
class FlagAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "keyword",
        "content_item",
        "score",
        "colored_status",
        "suppressed_indicator",
        "updated_at",
    ]
    list_filter = ["status", "keyword", "score"]
    search_fields = ["keyword__name", "content_item__title"]
    ordering = ["-score", "-created_at"]
    readonly_fields = [
        "score",
        "suppressed_at_content_version",
        "suppressed_indicator",
        "created_at",
        "updated_at",
    ]

    @admin.display(description="Status")
    def colored_status(self, obj: Flag) -> str:
        colours = {
            "pending": "#f59e0b",
            "relevant": "#10b981",
            "irrelevant": "#ef4444",
        }
        colour = colours.get(obj.status, "#6b7280")
        return format_html(
            '<span style="color: {}; font-weight: bold;">{}</span>',
            colour,
            obj.get_status_display(),
        )

    @admin.display(boolean=True, description="Suppressed?")
    def suppressed_indicator(self, obj: Flag) -> bool:
        return obj.is_suppressed
