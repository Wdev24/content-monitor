"""
DRF Serializers.

Responsibilities:
  • Validate and normalise input data
  • Shape output fields (including computed/denormalised fields)
  • Delegate state-transition side-effects to model methods

No domain rules live here — all business logic is in services.py.
"""

from rest_framework import serializers

from .models import ContentItem, Flag, Keyword


class KeywordSerializer(serializers.ModelSerializer):

    class Meta:
        model = Keyword
        fields = ["id", "name", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_name(self, value: str) -> str:
        """Normalise to lowercase and strip surrounding whitespace."""
        return value.strip().lower()


class ContentItemSerializer(serializers.ModelSerializer):

    class Meta:
        model = ContentItem
        fields = ["id", "title", "source", "body", "last_updated", "created_at"]
        read_only_fields = ["id", "created_at"]


class FlagReadSerializer(serializers.ModelSerializer):
    """
    Full read representation of a Flag.
    Includes denormalised keyword_name, content_title, and content_source
    so clients don't need extra round-trips.
    """

    keyword_name = serializers.CharField(source="keyword.name", read_only=True)
    content_title = serializers.CharField(source="content_item.title", read_only=True)
    content_source = serializers.CharField(source="content_item.source", read_only=True)
    is_suppressed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Flag
        fields = [
            "id",
            "keyword",
            "keyword_name",
            "content_item",
            "content_title",
            "content_source",
            "score",
            "status",
            "is_suppressed",
            "suppressed_at_content_version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields   # This serializer is read-only


class FlagUpdateSerializer(serializers.ModelSerializer):
    """
    Write serializer for PATCH /api/flags/{id}/.

    Only `status` may be changed by a reviewer. The irrelevant transition
    is delegated to Flag.mark_irrelevant() so the suppression snapshot is
    always set correctly.
    """

    class Meta:
        model = Flag
        fields = ["status"]

    def validate_status(self, value: str) -> str:
        allowed = [c[0] for c in Flag.Status.choices]
        if value not in allowed:
            raise serializers.ValidationError(
                f"'{value}' is not a valid status. Choose from: {allowed}."
            )
        return value

    def update(self, instance: Flag, validated_data: dict) -> Flag:
        new_status = validated_data.get("status", instance.status)

        if (
            new_status == Flag.Status.IRRELEVANT
            and instance.status != Flag.Status.IRRELEVANT
        ):
            instance.mark_irrelevant()
        else:
            instance.status = new_status
            instance.save(update_fields=["status", "updated_at"])

        return instance
