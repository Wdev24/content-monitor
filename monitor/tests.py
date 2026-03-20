"""
Test suite for the Content Monitoring & Flagging System.

Test classes
────────────
  ComputeScoreTests     — scoring rules, word-boundary, priority, edge cases
  SuppressionTests      — full suppression lifecycle on the model
  ScanServiceTests      — scan orchestration, deduplication, suppression during scan
  ContentIngestionTests — upsert logic, change detection
  APIKeywordTests       — POST/GET /api/keywords/
  APIScanTests          — POST /api/scan/
  APIFlagListTests      — GET /api/flags/ + query params
  APIFlagDetailTests    — GET/PATCH /api/flags/{id}/
  APIContentItemTests   — GET /api/content-items/
"""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ContentItem, Flag, Keyword
from .services import compute_score, run_scan, should_skip_flag, upsert_content_item


# ============================================================================
# Helpers
# ============================================================================

def make_item(title: str, body: str = "", source: str = "test") -> ContentItem:
    """Unsaved ContentItem for pure scoring tests (no DB hit)."""
    return ContentItem(title=title, body=body, source=source, last_updated=timezone.now())


def create_item(title: str, body: str = "", source: str = "test",
                offset_hours: int = 0) -> ContentItem:
    return ContentItem.objects.create(
        title=title, body=body, source=source,
        last_updated=timezone.now() + timedelta(hours=offset_hours),
    )


def create_keyword(name: str) -> Keyword:
    return Keyword.objects.create(name=name)


def create_flag(keyword: Keyword, item: ContentItem,
                score: int = 100, status: str = Flag.Status.PENDING) -> Flag:
    return Flag.objects.create(keyword=keyword, content_item=item, score=score, status=status)


# ============================================================================
# 1. Scoring
# ============================================================================

class ComputeScoreTests(TestCase):

    def test_exact_word_in_title_returns_100(self):
        self.assertEqual(compute_score("django", make_item("Learn Django Fast")), 100)

    def test_exact_match_is_case_insensitive(self):
        self.assertEqual(compute_score("python", make_item("PYTHON Tutorial")), 100)

    def test_word_boundary_prevents_false_exact_match(self):
        # 'python' should NOT match as exact word inside 'pythonic'
        item = make_item("Pythonic Code Style", body="")
        # 'python' is NOT a whole word here — should fall to partial (70) or body (40)
        score = compute_score("python", item)
        # 'python' is a substring of 'pythonic' → 70
        self.assertEqual(score, 70)

    def test_exact_word_not_triggered_for_superstring(self):
        # 'automate' appears as exact word in title
        item = make_item("How to Automate Tasks")
        self.assertEqual(compute_score("automate", item), 100)

    def test_partial_substring_in_title_returns_70(self):
        item = make_item("Djangorestframework Tutorial")
        self.assertEqual(compute_score("django", item), 70)

    def test_body_only_match_returns_40(self):
        item = make_item("Cooking Tips", body="We use python scripts for automation")
        self.assertEqual(compute_score("python", item), 40)

    def test_no_match_returns_none(self):
        item = make_item("Travel in Asia", body="Great beaches and street food")
        self.assertIsNone(compute_score("django", item))

    def test_multi_word_keyword_body_only(self):
        item = make_item("Tech Post", body="We built a data pipeline this quarter")
        self.assertEqual(compute_score("data pipeline", item), 40)

    def test_multi_word_keyword_in_title(self):
        item = make_item("Data Pipeline Best Practices")
        # 'data pipeline' is in the title as a substring → 70 or 100
        score = compute_score("data pipeline", item)
        self.assertIn(score, [70, 100])

    def test_title_match_takes_priority_over_body(self):
        item = make_item("Python Guide", body="learn python today")
        self.assertEqual(compute_score("python", item), 100)

    def test_empty_body_does_not_error(self):
        item = make_item("Python", body="")
        self.assertEqual(compute_score("python", item), 100)

    def test_keyword_with_special_chars_is_safe(self):
        # Ensures re.escape prevents regex errors
        item = make_item("C++ vs Python", body="comparing c++ and python")
        score = compute_score("c++", item)
        self.assertIsNotNone(score)


# ============================================================================
# 2. Suppression
# ============================================================================

class SuppressionTests(TestCase):

    def setUp(self):
        self.keyword = create_keyword("python")
        self.item = create_item("Python Guide")

    def _flag(self, **kwargs) -> Flag:
        return create_flag(self.keyword, self.item, **kwargs)

    def test_pending_flag_is_not_suppressed(self):
        self.assertFalse(self._flag().is_suppressed)

    def test_relevant_flag_is_not_suppressed(self):
        self.assertFalse(self._flag(status=Flag.Status.RELEVANT).is_suppressed)

    def test_mark_irrelevant_activates_suppression(self):
        flag = self._flag()
        flag.mark_irrelevant()
        self.assertTrue(flag.is_suppressed)

    def test_mark_irrelevant_snapshots_correct_version(self):
        flag = self._flag()
        flag.mark_irrelevant()
        self.assertEqual(flag.suppressed_at_content_version, self.item.last_updated)

    def test_suppression_lifts_after_content_update(self):
        flag = self._flag()
        flag.mark_irrelevant()
        self.assertTrue(flag.is_suppressed)

        # Advance last_updated by a minute
        self.item.last_updated = flag.suppressed_at_content_version + timedelta(minutes=1)
        self.item.save(update_fields=["last_updated"])
        flag.content_item.refresh_from_db()

        self.assertFalse(flag.is_suppressed)

    def test_suppression_holds_same_timestamp(self):
        flag = self._flag()
        flag.mark_irrelevant()
        # Content timestamp unchanged — still suppressed
        self.assertTrue(flag.is_suppressed)

    def test_should_skip_true_when_suppressed(self):
        flag = self._flag()
        flag.mark_irrelevant()
        self.assertTrue(should_skip_flag(self.keyword, self.item))

    def test_should_skip_false_for_nonexistent_flag(self):
        self.assertFalse(should_skip_flag(self.keyword, self.item))

    def test_should_skip_false_after_content_change(self):
        flag = self._flag()
        flag.mark_irrelevant()
        self.item.last_updated = flag.suppressed_at_content_version + timedelta(hours=1)
        self.item.save(update_fields=["last_updated"])
        self.assertFalse(should_skip_flag(self.keyword, self.item))

    def test_reset_to_pending_clears_all_suppression_state(self):
        flag = self._flag()
        flag.mark_irrelevant()
        flag.reset_to_pending(new_score=70)
        flag.refresh_from_db()

        self.assertEqual(flag.status, Flag.Status.PENDING)
        self.assertEqual(flag.score, 70)
        self.assertIsNone(flag.suppressed_at_content_version)
        self.assertFalse(flag.is_suppressed)


# ============================================================================
# 3. Content ingestion
# ============================================================================

class ContentIngestionTests(TestCase):

    def _raw(self, title="Test Article", body="body text",
             source="mock", last_updated="2026-03-20T10:00:00Z") -> dict:
        return {"title": title, "body": body, "source": source, "last_updated": last_updated}

    def test_creates_new_item(self):
        item, created = upsert_content_item(self._raw())
        self.assertTrue(created)
        self.assertEqual(item.title, "Test Article")

    def test_same_title_source_does_not_duplicate(self):
        upsert_content_item(self._raw())
        _, created = upsert_content_item(self._raw())
        self.assertFalse(created)
        self.assertEqual(ContentItem.objects.count(), 1)

    def test_updates_body_on_change(self):
        upsert_content_item(self._raw())
        item, _ = upsert_content_item(self._raw(body="updated body"))
        self.assertEqual(item.body, "updated body")

    def test_updates_last_updated_on_change(self):
        upsert_content_item(self._raw())
        item, _ = upsert_content_item(self._raw(last_updated="2026-03-21T10:00:00Z"))
        self.assertEqual(str(item.last_updated.date()), "2026-03-21")


# ============================================================================
# 4. Scan service
# ============================================================================

class ScanServiceTests(TestCase):

    def test_returns_message_when_no_keywords(self):
        result = run_scan()
        self.assertIn("message", result)
        self.assertEqual(result["flags_created"], 0)

    def test_creates_flags_for_matching_keywords(self):
        create_keyword("django")
        result = run_scan()
        self.assertGreater(result["flags_created"], 0)

    def test_no_duplicate_flags_on_second_scan(self):
        create_keyword("python")
        run_scan()
        second = run_scan()
        self.assertEqual(second["flags_created"], 0)

    def test_suppressed_flags_skipped_on_rescan(self):
        kw = create_keyword("django")
        run_scan()
        for flag in Flag.objects.filter(keyword=kw):
            flag.mark_irrelevant()
        result = run_scan()
        self.assertEqual(result["flags_created"], 0)
        self.assertGreater(result["skipped_suppressed"], 0)

    def test_summary_contains_expected_keys(self):
        create_keyword("python")
        result = run_scan()
        for key in ("source", "content_items_scanned", "keywords_used",
                    "flags_created", "flags_updated", "skipped_suppressed"):
            self.assertIn(key, result)


# ============================================================================
# 5. API — Keywords
# ============================================================================

class APIKeywordTests(TestCase):

    def test_create_keyword_201(self):
        resp = self.client.post(
            "/api/keywords/", {"name": "python"}, content_type="application/json"
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["name"], "python")

    def test_name_normalised_to_lowercase(self):
        resp = self.client.post(
            "/api/keywords/", {"name": "  Django  "}, content_type="application/json"
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["name"], "django")

    def test_duplicate_name_returns_400(self):
        create_keyword("django")
        resp = self.client.post(
            "/api/keywords/", {"name": "django"}, content_type="application/json"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(resp.json()["error"])

    def test_list_keywords_200(self):
        create_keyword("python")
        create_keyword("django")
        resp = self.client.get("/api/keywords/")
        self.assertEqual(resp.status_code, 200)
        # Paginated response
        results = resp.json().get("results", resp.json())
        self.assertGreaterEqual(len(results), 2)

    def test_blank_name_rejected(self):
        resp = self.client.post(
            "/api/keywords/", {"name": ""}, content_type="application/json"
        )
        self.assertEqual(resp.status_code, 400)


# ============================================================================
# 6. API — Scan
# ============================================================================

class APIScanTests(TestCase):

    def test_scan_returns_200(self):
        create_keyword("python")
        resp = self.client.post("/api/scan/")
        self.assertEqual(resp.status_code, 200)

    def test_scan_response_contains_summary_keys(self):
        create_keyword("django")
        data = self.client.post("/api/scan/").json()
        for key in ("flags_created", "content_items_scanned", "keywords_used"):
            self.assertIn(key, data)

    def test_scan_without_keywords_returns_message(self):
        data = self.client.post("/api/scan/").json()
        self.assertIn("message", data)


# ============================================================================
# 7. API — Flag list
# ============================================================================

class APIFlagListTests(TestCase):

    def setUp(self):
        create_keyword("python")
        create_keyword("django")
        self.client.post("/api/scan/")

    def test_list_flags_200(self):
        resp = self.client.get("/api/flags/")
        self.assertEqual(resp.status_code, 200)

    def test_status_filter(self):
        resp = self.client.get("/api/flags/?status=pending")
        results = resp.json().get("results", resp.json())
        for flag in results:
            self.assertEqual(flag["status"], "pending")

    def test_keyword_id_filter(self):
        kw = Keyword.objects.get(name="python")
        resp = self.client.get(f"/api/flags/?keyword_id={kw.id}")
        results = resp.json().get("results", resp.json())
        for flag in results:
            self.assertEqual(flag["keyword"], kw.id)

    def test_suppressed_flags_hidden_by_default(self):
        flag = Flag.objects.first()
        if flag:
            flag.mark_irrelevant()
            resp = self.client.get("/api/flags/")
            results = resp.json().get("results", resp.json())
            ids = [f["id"] for f in results]
            self.assertNotIn(flag.id, ids)

    def test_include_suppressed_shows_all(self):
        flag = Flag.objects.first()
        if flag:
            flag.mark_irrelevant()
            resp = self.client.get("/api/flags/?include_suppressed=true")
            results = resp.json().get("results", resp.json())
            ids = [f["id"] for f in results]
            self.assertIn(flag.id, ids)

    def test_response_has_pagination_keys(self):
        resp = self.client.get("/api/flags/")
        data = resp.json()
        self.assertIn("count", data)
        self.assertIn("results", data)


# ============================================================================
# 8. API — Flag detail / PATCH
# ============================================================================

class APIFlagDetailTests(TestCase):

    def setUp(self):
        create_keyword("python")
        self.client.post("/api/scan/")
        self.flag = Flag.objects.first()

    def test_retrieve_flag_200(self):
        resp = self.client.get(f"/api/flags/{self.flag.id}/")
        self.assertEqual(resp.status_code, 200)

    def test_patch_to_relevant(self):
        resp = self.client.patch(
            f"/api/flags/{self.flag.id}/",
            {"status": "relevant"},
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)

    def test_patch_to_irrelevant_activates_suppression(self):
        self.client.patch(
            f"/api/flags/{self.flag.id}/",
            {"status": "irrelevant"},
            content_type="application/json",
        )
        self.flag.refresh_from_db()
        self.flag.content_item.refresh_from_db()
        self.assertTrue(self.flag.is_suppressed)

    def test_patch_invalid_status_returns_400(self):
        resp = self.client.patch(
            f"/api/flags/{self.flag.id}/",
            {"status": "not_a_real_status"},
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(resp.json()["error"])

    def test_patch_nonexistent_flag_returns_404(self):
        resp = self.client.patch(
            "/api/flags/99999/",
            {"status": "relevant"},
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 404)


# ============================================================================
# 9. API — Content Items
# ============================================================================

class APIContentItemTests(TestCase):

    def test_content_items_empty_before_scan(self):
        resp = self.client.get("/api/content-items/")
        self.assertEqual(resp.status_code, 200)
        results = resp.json().get("results", resp.json())
        self.assertEqual(len(results), 0)

    def test_content_items_populated_after_scan(self):
        create_keyword("python")
        self.client.post("/api/scan/")
        resp = self.client.get("/api/content-items/")
        results = resp.json().get("results", resp.json())
        self.assertGreater(len(results), 0)

    def test_source_filter(self):
        create_keyword("python")
        self.client.post("/api/scan/")
        resp = self.client.get("/api/content-items/?source=mock")
        results = resp.json().get("results", resp.json())
        for item in results:
            self.assertEqual(item["source"], "mock")


# ============================================================================
# 10. API Root
# ============================================================================

class APIRootTests(TestCase):

    def test_api_root_200(self):
        resp = self.client.get("/api/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("endpoints", resp.json())
