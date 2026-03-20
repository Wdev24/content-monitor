# Content Monitoring & Flagging System

**Submission for:** Python Development Internship — Crimson Insights Technologies LLP  
**Stack:** Django 5 · Django REST Framework · SQLite · Python 3.10+

---

## Table of Contents

1. [Overview](#overview)  
2. [Quick Start](#quick-start)  
3. [Project Structure](#project-structure)  
4. [Architecture](#architecture)  
5. [Configuration](#configuration)  
6. [API Reference](#api-reference)  
7. [Full curl Walkthrough](#full-curl-walkthrough)  
8. [Scoring Logic](#scoring-logic)  
9. [Suppression Logic](#suppression-logic)  
10. [Running Tests](#running-tests)  
11. [Admin Panel](#admin-panel)  
12. [Content Source: Mock vs Live](#content-source-mock-vs-live)  
13. [Assumptions & Trade-offs](#assumptions--trade-offs)  
14. [Extending the Project](#extending-the-project)  

---

## Overview

This system allows users to define **keywords** they care about, scan **content items** from an external source, and flag matches for human review. Flags that a reviewer marks as *irrelevant* are **suppressed** on future scans — they only reappear if the underlying content changes.

Key capabilities:
- Keyword management via REST API  
- Content ingestion from a mock dataset **or** the live [dev.to](https://dev.to) public API (no key required)  
- Deterministic word-boundary scoring (100 / 70 / 40)  
- Full suppression lifecycle with `last_updated`-based change detection  
- Paginated, filterable flag review workflow  
- Django Admin with coloured status indicators  
- 54 automated tests across 10 test classes  

---

## Quick Start

```bash
# 1. Clone and enter the project
git clone <your-repo-url>
cd content_monitor

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create your local environment file (optional — defaults work out of the box)
cp .env.example .env

# 5. Apply migrations
python manage.py migrate

# 6. Seed the four example keywords
python manage.py seed_keywords

# 7. Start the development server
python manage.py runserver
```

The API is live at **http://127.0.0.1:8000/api/**

Visit it in your browser for the DRF Browsable API interface.

---

## Project Structure

```
content_monitor/
│
├── manage.py
├── requirements.txt
├── .env.example                    ← All config options documented here
├── README.md
├── .gitignore
│
├── content_monitor/                ← Django project (config only)
│   ├── settings.py                 ← Environment-driven config via python-decouple
│   ├── urls.py                     ← Root URLs — all app routes under /api/
│   ├── wsgi.py
│   └── asgi.py
│
└── monitor/                        ← Main application
    ├── models.py                   ← Keyword · ContentItem · Flag
    ├── services.py                 ← ALL business logic (scoring, scan, suppression)
    ├── serializers.py              ← Input validation + output shaping
    ├── views.py                    ← Thin HTTP layer, delegates to services
    ├── urls.py                     ← App-level URL patterns
    ├── admin.py                    ← Admin with coloured status + flag counts
    ├── exceptions.py               ← Consistent error response shape
    ├── tests.py                    ← 54 tests across 10 test classes
    ├── apps.py
    ├── migrations/
    │   └── 0001_initial.py
    └── management/
        └── commands/
            └── seed_keywords.py   ← python manage.py seed_keywords
```

---

## Architecture

```
HTTP Request
     │
     ▼
 views.py          ← Thin: receive input → call service → return response
     │
     ▼
 services.py       ← ALL domain logic: scoring, ingestion, scan, suppression
     │
     ▼
 models.py         ← Data layer + transition methods (mark_irrelevant, reset_to_pending)
     │
     ▼
 SQLite (db.sqlite3)
```

**Separation of concerns — enforced:**

| Layer | Responsibility | Contains business logic? |
|---|---|---|
| `views.py` | HTTP in/out | ✗ |
| `serializers.py` | Validation + shaping | ✗ (delegates transitions to models) |
| `services.py` | All domain rules | ✓ |
| `models.py` | Schema + state transitions | ✓ (model-level helpers only) |

---

## Configuration

All config is driven by environment variables. Copy `.env.example` to `.env` and edit as needed.

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | insecure dev key | Django secret key — **change in production** |
| `DEBUG` | `True` | Set `False` in production |
| `ALLOWED_HOSTS` | `*` | Comma-separated list of valid hostnames |
| `CONTENT_SOURCE` | `mock` | `mock` (no network) or `devto` (live API) |
| `DEVTO_TAG` | `python` | Tag to fetch from dev.to (only when source=devto) |
| `DEVTO_PER_PAGE` | `20` | How many articles to fetch per scan |

---

## API Reference

All endpoints are prefixed with `/api/`.

### `GET /api/` — API Root
Self-documenting entry point listing all available endpoints.
```bash
curl -s http://127.0.0.1:8000/api/ | python -m json.tool
```

---

### `POST /api/keywords/` — Create a keyword
```bash
curl -s -X POST http://127.0.0.1:8000/api/keywords/ \
  -H "Content-Type: application/json" \
  -d '{"name": "python"}' | python -m json.tool
```
**Response `201`:**
```json
{
    "id": 1,
    "name": "python",
    "created_at": "2026-03-20T10:00:00Z"
}
```
**Notes:** Name is normalised to lowercase and stripped of whitespace. Duplicates return `400`.

---

### `GET /api/keywords/` — List keywords
```bash
curl -s http://127.0.0.1:8000/api/keywords/ | python -m json.tool
```

---

### `POST /api/scan/` — Trigger a scan
```bash
curl -s -X POST http://127.0.0.1:8000/api/scan/ | python -m json.tool
```
**Response `200`:**
```json
{
    "source": "mock",
    "content_items_scanned": 8,
    "keywords_used": 4,
    "flags_created": 11,
    "flags_updated": 0,
    "skipped_suppressed": 0
}
```

---

### `GET /api/flags/` — List flags

```bash
# All active (non-suppressed) flags — default
curl -s http://127.0.0.1:8000/api/flags/ | python -m json.tool

# Filter by status
curl -s "http://127.0.0.1:8000/api/flags/?status=pending" | python -m json.tool
curl -s "http://127.0.0.1:8000/api/flags/?status=relevant" | python -m json.tool
curl -s "http://127.0.0.1:8000/api/flags/?status=irrelevant" | python -m json.tool

# Filter by keyword
curl -s "http://127.0.0.1:8000/api/flags/?keyword_id=1" | python -m json.tool

# Combine filters
curl -s "http://127.0.0.1:8000/api/flags/?status=pending&keyword_id=2" | python -m json.tool

# Include suppressed flags
curl -s "http://127.0.0.1:8000/api/flags/?include_suppressed=true" | python -m json.tool
```

Response is **paginated** (`count`, `next`, `previous`, `results`).

**Sample flag object:**
```json
{
    "id": 3,
    "keyword": 1,
    "keyword_name": "python",
    "content_item": 2,
    "content_title": "Getting Started with Python",
    "content_source": "mock",
    "score": 100,
    "status": "pending",
    "is_suppressed": false,
    "suppressed_at_content_version": null,
    "created_at": "2026-03-20T10:00:00Z",
    "updated_at": "2026-03-20T10:00:00Z"
}
```

---

### `GET /api/flags/{id}/` — Retrieve a flag
```bash
curl -s http://127.0.0.1:8000/api/flags/3/ | python -m json.tool
```

---

### `PATCH /api/flags/{id}/` — Update review status
```bash
# Mark as relevant
curl -s -X PATCH http://127.0.0.1:8000/api/flags/3/ \
  -H "Content-Type: application/json" \
  -d '{"status": "relevant"}' | python -m json.tool

# Mark as irrelevant → suppresses this flag on future scans
curl -s -X PATCH http://127.0.0.1:8000/api/flags/4/ \
  -H "Content-Type: application/json" \
  -d '{"status": "irrelevant"}' | python -m json.tool

# Reset to pending
curl -s -X PATCH http://127.0.0.1:8000/api/flags/3/ \
  -H "Content-Type: application/json" \
  -d '{"status": "pending"}' | python -m json.tool
```

---

### `GET /api/content-items/` — Browse ingested content
```bash
# All ingested items
curl -s http://127.0.0.1:8000/api/content-items/ | python -m json.tool

# Filter by source
curl -s "http://127.0.0.1:8000/api/content-items/?source=mock" | python -m json.tool
curl -s "http://127.0.0.1:8000/api/content-items/?source=devto" | python -m json.tool
```

---

## Full curl Walkthrough

Copy-paste this entire block to see the full system in action:

```bash
BASE="http://127.0.0.1:8000/api"

# 1. Create all four keywords
curl -s -X POST $BASE/keywords/ -H "Content-Type: application/json" -d '{"name":"python"}'
curl -s -X POST $BASE/keywords/ -H "Content-Type: application/json" -d '{"name":"django"}'
curl -s -X POST $BASE/keywords/ -H "Content-Type: application/json" -d '{"name":"automation"}'
curl -s -X POST $BASE/keywords/ -H "Content-Type: application/json" -d '{"name":"data pipeline"}'

# 2. Run initial scan
curl -s -X POST $BASE/scan/ | python -m json.tool
# → flags_created: 11 (or similar)

# 3. View all pending flags
curl -s "$BASE/flags/?status=pending" | python -m json.tool

# 4. Mark flag #1 as relevant
curl -s -X PATCH $BASE/flags/1/ \
  -H "Content-Type: application/json" -d '{"status":"relevant"}' | python -m json.tool

# 5. Mark flag #2 as irrelevant → triggers suppression
curl -s -X PATCH $BASE/flags/2/ \
  -H "Content-Type: application/json" -d '{"status":"irrelevant"}' | python -m json.tool

# 6. Re-scan: flag #2 is suppressed and does NOT reappear
curl -s -X POST $BASE/scan/ | python -m json.tool
# → flags_created: 0, skipped_suppressed: 1

# 7. Default flag list hides suppressed flags
curl -s $BASE/flags/ | python -m json.tool

# 8. Explicitly show suppressed flags
curl -s "$BASE/flags/?include_suppressed=true" | python -m json.tool

# 9. Browse all ingested content
curl -s $BASE/content-items/ | python -m json.tool
```

---

## Scoring Logic

Implemented in `services.compute_score()`. Rules short-circuit — the **first match wins**.

| Priority | Condition | Score |
|---|---|---|
| 1 | Keyword matches as a **whole word** in the title (regex word boundary `\b`) | **100** |
| 2 | Keyword appears as a **substring** anywhere in the title | **70** |
| 3 | Keyword appears anywhere in the **body** only | **40** |
| — | No match anywhere | **None** (no flag created) |

**Key design choices:**
- **Case-insensitive** throughout (`re.IGNORECASE`)
- **Word-boundary regex** (`\b...\b`) for level 100 prevents `"python"` falsely matching `"pythonic"` as an exact hit — it correctly scores 70 (substring) instead
- **`re.escape`** ensures keywords with special characters (e.g. `c++`, `node.js`) are matched literally without regex errors
- Multi-word keywords (e.g. `data pipeline`) are matched as contiguous substrings at all three levels

---

## Suppression Logic

The suppression contract is the core business rule of this system.

### How it works

```
Reviewer marks flag 'irrelevant'
          │
          ▼
Flag.mark_irrelevant() called
  → status = 'irrelevant'
  → suppressed_at_content_version = content_item.last_updated  ← snapshot taken
          │
          ▼
Next scan: should_skip_flag() checks Flag.is_suppressed
          │
   ┌──────┴──────┐
   │             │
content      content NOT
changed        changed
   │             │
   ▼             ▼
Reset to       Skip — still
pending        suppressed
(re-scored)    (skipped_suppressed++)
```

### Implementation details

**`Flag.suppressed_at_content_version`** (DateTimeField, nullable)  
Stores the exact `ContentItem.last_updated` value at the time of the irrelevant decision.

**`Flag.is_suppressed`** (property)  
```python
@property
def is_suppressed(self) -> bool:
    if self.status != self.Status.IRRELEVANT:
        return False
    if self.suppressed_at_content_version is None:
        return False
    return self.content_item.last_updated <= self.suppressed_at_content_version
```
No extra state — suppression is *derived* from the snapshot, which is the single source of truth.

**`Flag.mark_irrelevant()`**  
Transitions status and snapshots the version in one atomic `save()` call.

**`Flag.reset_to_pending(new_score)`**  
Called by `run_scan()` when suppression has lifted. Clears the snapshot and resets to pending with a fresh score.

### Assumption

`ContentItem.last_updated` is the **only** signal that content changed. If a source sends updated body text with the same timestamp, suppression will not lift. This matches the assignment specification.

---

## Running Tests

```bash
python manage.py test monitor --verbosity=2
```

**54 tests across 10 classes — all pass.**

| Test Class | Tests | What it covers |
|---|---|---|
| `ComputeScoreTests` | 12 | All scoring rules, word-boundary, special chars, priority |
| `SuppressionTests` | 10 | Full lifecycle, version snapshot, lift on change, reset |
| `ContentIngestionTests` | 4 | Upsert, deduplication, change detection |
| `ScanServiceTests` | 5 | Orchestration, deduplication, suppression during scan |
| `APIKeywordTests` | 5 | POST/GET, normalisation, duplicate rejection, validation |
| `APIScanTests` | 3 | POST scan, response shape, no-keyword edge case |
| `APIFlagListTests` | 6 | Pagination, status/keyword filters, suppression visibility |
| `APIFlagDetailTests` | 5 | GET, PATCH transitions, invalid status, 404 |
| `APIContentItemTests` | 3 | Empty before scan, populated after, source filter |
| `APIRootTests` | 1 | API discovery endpoint |

---

## Admin Panel

```bash
# Create a superuser
python manage.py createsuperuser

# Visit
open http://127.0.0.1:8000/admin/
```

Features:
- **Keywords** — flag count per keyword, search by name
- **Content Items** — filter by source, search title/body, flag count
- **Flags** — coloured status indicator (amber/green/red), boolean suppressed column, filter by status/keyword/score

---

## Content Source: Mock vs Live

### Mock (default — no network required)

Set `CONTENT_SOURCE=mock` in `.env` (or leave unset).

Eight articles covering all keyword match levels and some non-matching content. Fully self-contained and reproducible — ideal for demos and CI.

### dev.to public API (live articles)

Set `CONTENT_SOURCE=devto` in `.env`. No API key required.

```env
CONTENT_SOURCE=devto
DEVTO_TAG=python      # any tag on dev.to
DEVTO_PER_PAGE=20
```

If the network request fails (timeout, rate limit, no connectivity), the system automatically falls back to the mock dataset and logs a warning — the scan always succeeds.

### Adding a new source

1. Add a handler function in `services.py`:
   ```python
   def _fetch_from_mynewsource() -> list[dict]:
       # ... HTTP call ...
       return [{"title": ..., "body": ..., "source": "mynewsource", "last_updated": ...}]
   ```
2. Register it:
   ```python
   _SOURCE_HANDLERS["mynewsource"] = _fetch_from_mynewsource
   ```
3. Set `CONTENT_SOURCE=mynewsource` in `.env`.

No other code changes needed.

---

## Assumptions & Trade-offs

| Decision | Rationale |
|---|---|
| `last_updated` as the sole change signal | Matches the assignment spec exactly. Documents the edge case where body changes with same timestamp. |
| `suppressed_at_content_version` snapshot field | Single source of truth for suppression. `is_suppressed` is a pure derived property — no extra state to keep in sync. |
| `is_suppressed` evaluated in Python, not SQL | Correct and readable at this scale. A note is left in the code explaining how to convert to a DB annotation for high-volume use. |
| `unique_together` on `Flag(keyword, content_item)` | DB-level deduplication — the service layer never needs race-condition guards for flag creation. |
| `unique_together` on `ContentItem(title, source)` | Same article re-imported updates in place rather than duplicating. |
| `/api/` URL prefix | Industry standard; makes future versioning (`/api/v2/`) trivial without changing the app. |
| `python-decouple` for config | Clean separation of config from code; no secrets hardcoded; works identically in dev and production. |
| Graceful dev.to fallback to mock | Scan never fails due to external dependency — system is always operable. |
| SQLite | Zero-config for local dev. One `DATABASES` change in `settings.py` switches to PostgreSQL. |
| No authentication | Explicitly out of scope per assignment spec. The architecture makes it a one-line addition to `REST_FRAMEWORK` settings. |

---

## Extending the Project

**Add token authentication:**
```python
# settings.py
REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] = [
    "rest_framework.authentication.TokenAuthentication"
]
REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] = [
    "rest_framework.permissions.IsAuthenticated"
]
```

**Background scanning with Celery:**
```python
# monitor/tasks.py
from celery import shared_task
from .services import run_scan

@shared_task
def scheduled_scan():
    return run_scan()
```

**Switch to PostgreSQL:**
```python
# settings.py
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "content_monitor",
        "USER": "postgres",
        "PASSWORD": "your-password",
        "HOST": "localhost",
        "PORT": "5432",
    }
}
```

**Improve suppression filter performance at scale:**  
Replace the Python-level `is_suppressed` loop in `FlagListView.get_queryset()` with a DB annotation using `Case`/`When` — the model property serves as the specification for that annotation.
