"""
Data models for the Content Monitoring & Flagging System.

Model relationships:

    Keyword ──< Flag >── ContentItem

Design notes
────────────
• ContentItem uses (title, source) as its natural deduplication key so that
  re-importing the same article from the same source performs an update rather
  than creating a duplicate row.

• Flag enforces unique_together on (keyword, content_item) at the database
  level — there is never more than one active flag per pair.

• Suppression is implemented via a single snapshot field on Flag:
  suppressed_at_content_version stores ContentItem.last_updated at the moment
  the reviewer marks the flag 'irrelevant'. The is_suppressed property derives
  suppression state from this snapshot without extra state to keep in sync.
"""

from django.db import models
from django.utils import timezone


class Keyword(models.Model):
    """
    A word or phrase to monitor across incoming content.

    Stored in lowercase (enforced by KeywordSerializer.validate_name) so that
    matching and deduplication are consistent regardless of how the user typed it.
    """

    name = models.CharField(
        max_length=255,
        unique=True,
        help_text="Lowercase keyword or phrase. Case-insensitive matching is applied at scan time.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ContentItem(models.Model):
    """
    A single piece of ingested content.

    Source values
    ─────────────
    'mock'   — local dataset bundled with the project (no network required)
    'devto'  — live articles fetched from the dev.to public API
    Any other string is valid; the field is open for future integrations.
    """

    title = models.CharField(max_length=500)
    source = models.CharField(
        max_length=100,
        help_text="Origin identifier: 'mock', 'devto', 'newsapi', 'rss', etc.",
    )
    body = models.TextField()
    last_updated = models.DateTimeField(
        help_text=(
            "Timestamp provided by the content source. "
            "Advancing this value lifts any active suppression on related flags."
        )
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("title", "source")
        ordering = ["-last_updated"]
        indexes = [
            # Speeds up the common lookup during upsert
            models.Index(fields=["title", "source"], name="ci_title_source_idx"),
        ]

    def __str__(self) -> str:
        return f"[{self.source}] {self.title}"


class Flag(models.Model):
    """
    Records that a Keyword matched a ContentItem at a particular score,
    and tracks the reviewer's classification of that match.

    Suppression contract
    ────────────────────
    When a reviewer marks a flag 'irrelevant':
      1. mark_irrelevant() snapshots content_item.last_updated into
         suppressed_at_content_version.
      2. is_suppressed returns True while content_item.last_updated has not
         advanced past that snapshot.
      3. On the next scan, run_scan() calls should_skip_flag() which checks
         is_suppressed and skips the pair if still suppressed.
      4. If the content was updated in the meantime (last_updated advanced),
         is_suppressed returns False and the scan resets the flag to 'pending'.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RELEVANT = "relevant", "Relevant"
        IRRELEVANT = "irrelevant", "Irrelevant"

    keyword = models.ForeignKey(
        Keyword,
        on_delete=models.CASCADE,
        related_name="flags",
    )
    content_item = models.ForeignKey(
        ContentItem,
        on_delete=models.CASCADE,
        related_name="flags",
    )
    score = models.PositiveSmallIntegerField(
        help_text="100 = exact title match, 70 = partial title match, 40 = body-only match.",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    suppressed_at_content_version = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Snapshot of content_item.last_updated when this flag was marked irrelevant. "
            "Suppression holds while content_item.last_updated <= this value."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("keyword", "content_item")
        ordering = ["-score", "-created_at"]
        indexes = [
            models.Index(fields=["status"], name="flag_status_idx"),
        ]

    def __str__(self) -> str:
        return (
            f"Flag(keyword={self.keyword_id!r}, "
            f"content_item={self.content_item_id!r}, "
            f"score={self.score}, status={self.status})"
        )

    # ── Derived state ────────────────────────────────────────────────────────

    @property
    def is_suppressed(self) -> bool:
        """
        True when this flag should be hidden from reviewers and skipped during scans.

        The flag is suppressed when it was marked irrelevant AND the content
        item has not been updated since that decision.
        """
        if self.status != self.Status.IRRELEVANT:
            return False
        if self.suppressed_at_content_version is None:
            # Defensive: irrelevant but no snapshot — treat as not suppressed
            return False
        return self.content_item.last_updated <= self.suppressed_at_content_version

    # ── State transitions ────────────────────────────────────────────────────

    def mark_irrelevant(self) -> None:
        """
        Transition to IRRELEVANT and snapshot the content version for suppression.
        Only writes the three changed fields.
        """
        self.status = self.Status.IRRELEVANT
        self.suppressed_at_content_version = self.content_item.last_updated
        self.save(update_fields=["status", "suppressed_at_content_version", "updated_at"])

    def reset_to_pending(self, new_score: int) -> None:
        """
        Re-activate a previously suppressed flag after the content changed.
        Clears suppression state and refreshes the score.
        """
        self.status = self.Status.PENDING
        self.score = new_score
        self.suppressed_at_content_version = None
        self.save(update_fields=["status", "score", "suppressed_at_content_version", "updated_at"])
