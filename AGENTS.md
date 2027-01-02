# OpenStax CMS - Codex Agent Guide

## Overview

OpenStax CMS is a content management system built with **Wagtail CMS** on top of **Django Framework**. It manages content for openstax.org including books, pages, news, and various marketing pages.

## Technology Stack

- **Framework**: Django 6.1
- **CMS**: Wagtail 8.1
- **Database**: PostgreSQL (≥ 15) or SQLite
- **Language**: Python ≥ 3.12 (project virtualenv runs 3.14)

## Local Environment (IMPORTANT)

This project uses a **virtualenv** — always work inside it. Do **not** use the
system/Homebrew Python (it is externally managed; `pip install` is blocked there).

```bash
workon openstax-cms          # virtualenvwrapper; venv lives at ~/.virtualenvs/openstax-cms
```

Run every `python manage.py …`, `pip install`, and test command inside that venv.
If `workon` isn't available, activate directly:
`source ~/.virtualenvs/openstax-cms/bin/activate`.

### Running tests

```bash
python manage.py test --settings=openstax.settings.test            # full suite
python manage.py test authoring --settings=openstax.settings.test
```

Add `--noinput` if a leftover `test_oscms_test` DB blocks a run, or `--keepdb` to
reuse the test DB between runs. CI installs `requirements/test.txt` and runs
`manage.py test --settings=openstax.settings.test`.

## Project Structure

```
openstax-cms/
├── pages/              # Core page models (Assignable, Book pages, etc.)
│   ├── models/         # Wagtail page types, split into themed modules
│   │   ├── __init__.py # Re-exports everything: import from pages.models, not submodules
│   │   ├── constants.py # Shared StreamField block-list constants
│   │   ├── bases.py    # Concrete MTI base models (Quote, Institutions, Group)
│   │   ├── core.py     # RootPage, FlexPage, HomePage, GeneralPage
│   │   └── …           # about, giving, legal, support, partners, marketing, subjects, k12
│   ├── migrations/     # Django migrations
│   └── custom_blocks.py # StreamField blocks
├── books/              # Book-specific models and logic
├── news/               # News/blog functionality
├── errata/             # Errata submission and management
├── accounts/           # Account-related functionality
├── api/                # API endpoints
├── openstax/           # Project settings
│   └── settings/       # Environment-specific settings
│       ├── base.py     # Base settings
│       ├── local.py.example # Local dev settings template
│       ├── test.py     # Test settings
│       └── docker.py   # Docker settings
├── requirements/       # Python dependencies
│   ├── base.txt        # Core requirements
│   ├── dev.txt         # Development requirements
│   ├── test.txt        # Test requirements
│   └── production.txt  # Production requirements
└── manage.py           # Django management script
```

## Setup Instructions

### Prerequisites

- Python ≥ 3.12
- PostgreSQL ≥ 15 (or use SQLite for development)
- pip (Python package manager)

### Installation Steps

1. **Clone the repository**
2. **Activate the virtualenv** (`workon openstax-cms`)
3. **Install Python dependencies from requirements/dev.txt**
4. **Create local settings file** (REQUIRED before migrations): `cp openstax/settings/local.py.example openstax/settings/local.py`

## Creating Django Migrations

When you modify model fields in `pages/models/` or other model files:

1. **Ensure openstax/settings/local.py exists**
2. **Install dev requirements**
3. **Generate migration**:
   ```bash
   python3 manage.py makemigrations
   ```

   This creates a new migration file in the appropriate `migrations/` directory.

4. **Review the migration**
5. **Commit both model changes and migration**

### Migration Best Practices

- **Always create local.py first** - Without it, Django may use incorrect drivers
- **Use makemigrations** - Don't write migrations manually
- **One logical change per migration** - Keep migrations focused
- **Include in PR** - Always commit migrations with model changes

## Wagtail Concepts

- **Page models**: Inherit from `wagtail.models.Page`
- **content_panels**: Define fields shown in Wagtail admin
- **api_fields**: Define fields exposed via API
- **StreamFields**: Flexible content blocks (see `custom_blocks.py`)

## API

API endpoints documented at: https://github.com/openstax/openstax-cms/wiki/API-Endpoints

Postman collection: https://www.postman.com/openstax/workspace/cms/overview

`BookBlock`, the book index, and the subject and K12 pages all build book data. Load
their books with `books.models.load_books()` (or `prefetch_book_relations()` and
`share_locale_content()`), or each book adds about ten queries. A new relation read by a
book API field belongs in `prefetch_book_relations()`. `books/test_queries.py` fails when
the query count grows with the number of books. `build_document_url()` and
`build_image_url()` look up the default site once per request.

## Headless Authoring & Draft-Save API

This branch adds an authenticated path for an AI agent (and, soon, an in-CMS MCP
server) to create/update `FlexPage`s as **unpublished drafts** — it **never
publishes** (a human reviews and publishes in the Wagtail admin).

- **Endpoint:** `POST /apps/cms/api/v2/pages/flex/` (create) and
  `PATCH /apps/cms/api/v2/pages/flex/<id>/` (update). Token-auth fast-path
  (`rest_framework.authtoken`); the global API stays public-read (`AllowAny`) — the
  write view sets its own auth/permission classes.
- **App:** everything lives in the `authoring/` app (kept out of `pages`, which
  is already the most complex app). The page models themselves stay in `pages`.
- **Service layer (surface-agnostic; the MCP tools will reuse it):**
  - `authoring/drafts.py` — validate `layout`/`body` against the real block defs,
    `create_flex_draft` / `update_flex_draft` (draft revisions only), rich-text
    reference validation, page-lock check.
  - `authoring/routing_rules.py` — reserved slugs, `RootPage`-only parents, **tree-global**
    slug uniqueness (FlexPage URLs flatten to `/<slug>`).
  - `authoring/permissions.py` — `CanDraftFlexPages` (staff + Wagtail page perms).
  - `authoring/views.py` — the DRF view; routes in `authoring/urls.py`, included
    from `openstax/urls.py` under `/apps/cms/api/v2/pages/flex/`.
  - Tests: `authoring/tests/`.
- **Contract for clients:** `docs/api/flex-draft-save.md`.
- **Design & plans (not committed; local `docs/superpowers/`):** the headless +
  AI-authoring spec and the in-CMS MCP server plan (`django-mcp-server` +
  `django-oauth-toolkit` + DCR) live there.

Prefer **deferred validation** for draft saves (required-field
checks happen at publish time) and `ImageRenditionField` for headless images.

## Redirects

Editors manage redirects in Wagtail's redirects app. Our `redirects/` app adds a
Created column and the link type, created date and near-duplicate filters to the
list, and leaves out Wagtail's Site and Type columns. `redirects/wagtail_hooks.py` registers the list URLs ahead of Wagtail's own, so
`wagtailredirects:index` still reverses correctly.

nginx (`bit-deployment`, `nginx_cms`) sends only `/l/` and `/r/` paths to Django for
every visitor. For other paths, crawlers reach Django and browsers get os-webview.
os-webview asks `GET /apps/cms/api/redirects/?path=/old-page` before it shows a
not-found page, which is how the redirects Wagtail creates on a slug change reach
visitors. The answer is `{"location": ...}`, or a 404 when there is no redirect.
CloudFront keeps a 200 for a year, so saving or deleting a redirect and publishing or
unpublishing a page all invalidate this path.

A redirect is only followed when nothing is at its address. `redirects/forms.py`
rejects an address where a live page already shows, and a redirect with no
destination. It covers the add and edit forms. Wagtail's CSV import builds its own form,
so imported rows skip these checks. Built-in os-webview routes such as `/adoption` have
no CMS page and aren't checked; the form's help text asks editors to open the address first.

The import keeps the uploaded file in a signed hidden field on its confirm page
(`redirects/import_storage.py`), because the cache is per worker and the confirm request
can reach a different one. Django's 2.5 MB limit on form data applies to that field.

`redirects/middleware.py` handles `/l/` and `/r/` links. It counts clicks per day in
`ShortLinkClicks` (GETs that don't look like bots), which the list shows as "Clicks,
last 90 days". CloudFront must not cache these paths, or the clicks never reach the
CMS. The middleware also copies `utm_*` tags to an openstax.org destination, because GA
and PostHog see only the page the visitor lands on.

## Process Warm-up

`openstax/wsgi.py` calls `openstax/warmup.py` so a new worker's first request doesn't
pay for loading URLs, hooks and admin templates. uWSGI forks its workers after that
import, so nothing in the warm-up may query the database.

## Additional Documentation

- [CMS Editing Documentation](https://openstax.atlassian.net/wiki/spaces/BIT/pages/2193391617/CMS+Editing)
- [CMS Branching and Releases](https://openstax.atlassian.net/wiki/spaces/BIT/pages/2207219713/CMS+Branching+and+Releases)
- [CMS Pull Requests](https://openstax.atlassian.net/wiki/spaces/BIT/pages/2207252512/CMS+Pull+Requests)

## Troubleshooting

### Import errors with botocore.vendored

If you see: `ModuleNotFoundError: No module named 'botocore.vendored'`

**Cause**: The `django_ses` package in `INSTALLED_APPS` requires botocore, which changed in newer versions.

**Solution**: This is expected in local development. The error occurs because production uses SES for email, but local development doesn't need it. Your `local.py` file should already handle this, but if needed:

```python
# In openstax/settings/local.py
from .base import INSTALLED_APPS

# Remove django_ses from INSTALLED_APPS
INSTALLED_APPS = tuple(app for app in INSTALLED_APPS if app != 'django_ses')
```
