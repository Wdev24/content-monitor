"""
Service layer — ALL business logic lives here.

Views call these functions exclusively. Nothing in views.py, serializers.py,
or models.py (beyond model methods) encodes domain rules.

Public interface
────────────────
  compute_score(keyword_name, content_item)  → int | None
  fetch_content_items()                      → list[dict]
  upsert_content_item(raw)                   → (ContentItem, bool)
  should_skip_flag(keyword, content_item)    → bool
  run_scan()                                 → dict
"""

from __future__ import annotations

import logging
import re
from typing import Optional

import requests
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import ContentItem, Flag, Keyword

logger = logging.getLogger(__name__)


# ============================================================================
# 1. Scoring
# ============================================================================

def _word_boundary_pattern(keyword: str) -> re.Pattern:
    """
    Compile a case-insensitive regex that matches the keyword as a complete
    word (i.e. surrounded by word boundaries).

    Using re.escape ensures keywords with regex-special characters (e.g. 'c++')
    are matched literally.
    """
    return re.compile(r"\b" + re.escape(keyword) + r"\b", re.IGNORECASE)


def compute_score(keyword_name: str, content_item: ContentItem) -> Optional[int]:
    """
    Deterministic, case-insensitive keyword scoring.

    Rules (short-circuit — first match wins):
      100 → keyword matches as a whole word in the title
             ('python' matches 'Python Guide' but NOT 'pythonic')
       70 → keyword appears as a substring anywhere in the title
             (catches compound words like 'djangorestframework')
       40 → keyword appears anywhere in the body only
     None → no match — no flag should be created

    Multi-word keywords (e.g. 'data pipeline') are matched as contiguous
    substrings at all three levels; word-boundary logic applies to the whole
    phrase at level 100.

    Args:
        keyword_name:  The keyword string (may be multi-word).
        content_item:  The ContentItem to score against.

    Returns:
        An integer score (100, 70, or 40), or None if there is no match.
    """
    kw = keyword_name.strip().lower()
    title_lower = content_item.title.lower()
    body_lower = content_item.body.lower()

    pattern = _word_boundary_pattern(kw)

    # Level 1 — whole-word match in title (most precise)
    if pattern.search(title_lower):
        return 100

    # Level 2 — substring match in title (catches partial/compound words)
    if kw in title_lower:
        return 70

    # Level 3 — match anywhere in body
    if kw in body_lower:
        return 40

    return None


# ============================================================================
# 2. Content sources
# ============================================================================

# ---------------------------------------------------------------------------
# Mock dataset — used when CONTENT_SOURCE=mock (the default)
# ---------------------------------------------------------------------------
_MOCK_CONTENT: list[dict] = [
    {
        "title": "Learn Django Fast",
        "body": "Django is a powerful Python web framework for rapid development.",
        "source": "mock",
        "last_updated": "2026-03-20T10:00:00Z",
    },
    {
        "title": "Getting Started with Python",
        "body": "Python is a versatile language used in data science, automation, and web development.",
        "source": "mock",
        "last_updated": "2026-03-20T10:01:00Z",
    },
    {
        "title": "Cooking Tips for Beginners",
        "body": "Best recipes and kitchen techniques for newcomers to cooking.",
        "source": "mock",
        "last_updated": "2026-03-20T09:00:00Z",
    },
    {
        "title": "Automation in Modern Engineering",
        "body": "How engineering teams use scripts and tooling to automate repetitive tasks.",
        "source": "mock",
        "last_updated": "2026-03-20T10:05:00Z",
    },
    {
        "title": "Building a Data Pipeline",
        "body": "Step-by-step guide to building robust data pipelines with Python and Django.",
        "source": "mock",
        "last_updated": "2026-03-20T10:10:00Z",
    },
    {
        "title": "Travel Guide: Southeast Asia",
        "body": "Tips for travelling through Thailand, Vietnam, and Cambodia.",
        "source": "mock",
        "last_updated": "2026-03-20T09:30:00Z",
    },
    {
        "title": "Django REST Framework Deep Dive",
        "body": "Advanced look at serializers, viewsets, and authentication patterns in DRF.",
        "source": "mock",
        "last_updated": "2026-03-20T11:00:00Z",
    },
    {
        "title": "Python CLI Tools with Click",
        "body": "Build elegant command-line interfaces with Click and argparse.",
        "source": "mock",
        "last_updated": "2026-03-20T11:15:00Z",
    },
]


def _fetch_from_mock() -> list[dict]:
    """Return the bundled mock dataset. No network required."""
    return _MOCK_CONTENT


def _fetch_from_devto() -> list[dict]:
    """
    Fetch recent articles from the dev.to public API.

    Endpoint: GET https://dev.to/api/articles
    No API key required for read-only access.
    Docs: https://developers.forem.com/api

    Falls back to the mock dataset if the request fails so the system
    remains usable even without network connectivity.
    """
    tag = getattr(settings, "DEVTO_TAG", "python")
    per_page = getattr(settings, "DEVTO_PER_PAGE", 20)
    url = "https://dev.to/api/articles"
    params = {"tag": tag, "per_page": per_page, "state": "rising"}

    try:
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning(
            "dev.to API request failed (%s). Falling back to mock dataset.", exc
        )
        return _fetch_from_mock()

    articles = response.json()
    items = []
    for article in articles:
        items.append(
            {
                "title": article.get("title", ""),
                "body": article.get("description") or article.get("body_markdown") or "",
                "source": "devto",
                "last_updated": article.get("published_at") or article.get("edited_at")
                or timezone.now().isoformat(),
            }
        )
    logger.info("Fetched %d articles from dev.to (tag=%s).", len(items), tag)
    return items


# Source registry — extend here to add more integrations
_SOURCE_HANDLERS: dict[str, callable] = {
    "mock": _fetch_from_mock,
    "devto": _fetch_from_devto,
}


def fetch_content_items() -> list[dict]:
    """
    Retrieve content items from the configured source (CONTENT_SOURCE setting).

    Defaults to 'mock' if the configured source is not recognised, ensuring
    the system is always runnable without external dependencies.
    """
    source = getattr(settings, "CONTENT_SOURCE", "mock")
    handler = _SOURCE_HANDLERS.get(source)
    if handler is None:
        logger.warning("Unknown CONTENT_SOURCE=%r. Falling back to mock.", source)
        handler = _fetch_from_mock
    return handler()


# ============================================================================
# 3. Content ingestion
# ============================================================================

def upsert_content_item(raw: dict) -> tuple[ContentItem, bool]:
    """
    Insert a new ContentItem or update an existing one in-place.

    Deduplication key: (title, source).

    Only writes to the database when body or last_updated actually changed —
    unnecessary writes are avoided to keep last_updated reliable as the
    change-detection signal for suppression.

    Returns:
        (ContentItem instance, created: bool)
    """
    last_updated = raw.get("last_updated")
    if isinstance(last_updated, str):
        last_updated = parse_datetime(last_updated)
    if last_updated is None:
        last_updated = timezone.now()

    item, created = ContentItem.objects.get_or_create(
        title=raw["title"],
        source=raw["source"],
        defaults={"body": raw["body"], "last_updated": last_updated},
    )

    if not created:
        changed = []
        if item.body != raw["body"]:
            item.body = raw["body"]
            changed.append("body")
        if item.last_updated != last_updated:
            item.last_updated = last_updated
            changed.append("last_updated")
        if changed:
            item.save(update_fields=changed)
            logger.debug("Updated ContentItem pk=%d fields=%s", item.pk, changed)

    return item, created


# ============================================================================
# 4. Suppression helpers
# ============================================================================

def should_skip_flag(keyword: Keyword, content_item: ContentItem) -> bool:
    """
    Returns True if a flag for this (keyword, content_item) pair exists
    and its suppression is still active.
    """
    try:
        flag = Flag.objects.get(keyword=keyword, content_item=content_item)
    except Flag.DoesNotExist:
        return False
    return flag.is_suppressed


# ============================================================================
# 5. Scan orchestration
# ============================================================================

def run_scan() -> dict:
    """
    Execute one complete scan cycle:

      1. Load all keywords.
      2. Fetch + upsert content items from the configured source.
      3. For every (keyword × content_item) pair that scores > 0:
         a. Skip if suppression is still active.
         b. Re-activate (reset to pending) if previously suppressed but
            content has since changed.
         c. Refresh the score if the existing flag's score changed.
         d. Create a new pending flag if none exists.
      4. Return a human-readable summary dict.

    Returns:
        {
            "source": str,
            "content_items_scanned": int,
            "keywords_used": int,
            "flags_created": int,
            "flags_updated": int,
            "skipped_suppressed": int,
        }
    """
    keywords = list(Keyword.objects.all())
    if not keywords:
        return {
            "message": "No keywords configured. Add some via POST /api/keywords/.",
            "flags_created": 0,
            "flags_updated": 0,
            "skipped_suppressed": 0,
        }

    raw_items = fetch_content_items()
    content_items: list[ContentItem] = [
        upsert_content_item(raw)[0] for raw in raw_items
    ]

    flags_created = 0
    flags_updated = 0
    skipped_suppressed = 0
    source = getattr(settings, "CONTENT_SOURCE", "mock")

    for keyword in keywords:
        for content_item in content_items:

            score = compute_score(keyword.name, content_item)
            if score is None:
                continue

            try:
                existing = Flag.objects.get(keyword=keyword, content_item=content_item)
            except Flag.DoesNotExist:
                existing = None

            if existing is not None:
                if existing.is_suppressed:
                    skipped_suppressed += 1
                    logger.debug(
                        "Suppressed — skipping flag id=%d (kw=%r, ci=%d)",
                        existing.pk, keyword.name, content_item.pk,
                    )
                    continue

                if existing.status == Flag.Status.IRRELEVANT:
                    # Suppression lifted because content changed
                    existing.reset_to_pending(score)
                    flags_updated += 1
                    logger.info(
                        "Re-activated flag id=%d after content update (kw=%r, ci=%d)",
                        existing.pk, keyword.name, content_item.pk,
                    )
                elif existing.score != score:
                    # Score drifted (e.g. content edit changed title)
                    existing.score = score
                    existing.save(update_fields=["score", "updated_at"])
                    flags_updated += 1
            else:
                Flag.objects.create(
                    keyword=keyword,
                    content_item=content_item,
                    score=score,
                    status=Flag.Status.PENDING,
                )
                flags_created += 1

    return {
        "source": source,
        "content_items_scanned": len(content_items),
        "keywords_used": len(keywords),
        "flags_created": flags_created,
        "flags_updated": flags_updated,
        "skipped_suppressed": skipped_suppressed,
    }
