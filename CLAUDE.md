# OpenStax CMS - Claude Agent Guide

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
- **Renumber when two branches claim the same number** - Two open PRs that both
  add a migration to the same app will generate the same number. Whichever merges
  second must renumber its files and fix their `dependencies` before merge. That
  renumbering breaks any local DB that already applied the pre-merge names:
  `migrate` treats the renumbered file as unapplied and re-runs it, typically
  failing with `ProgrammingError: column "<name>" ... already exists`. The schema
  is correct; only `django_migrations` is stale. Fix it by renaming the recorded
  rows to the merged names, then migrating:

  ```sql
  UPDATE django_migrations SET name = '<new_name>'
   WHERE app = '<app>' AND name = '<old_name>';
  ```

  Compare `django_migrations` against the files on disk to find the stale rows;
  ignore rows for apps that no longer exist (removed apps leave history behind).

## Wagtail Concepts

- **Page models**: Inherit from `wagtail.models.Page`
- **content_panels**: Define fields shown in Wagtail admin
- **api_fields**: Define fields exposed via API
- **StreamFields**: Flexible content blocks (see `custom_blocks.py`)

**Autosave is off** (`WAGTAIL_AUTOSAVE_INTERVAL = 0`). Several InlinePanel child
models use multi-table inheritance (e.g. `BookSubjects` → `SubjectBooks`), so their
key field is `<parent>_ptr`, not `id`. Wagtail's autosave writes new row keys back
to `<prefix>-id`, misses, and every autosave re-inserts the new rows on unpublished
pages. Don't re-enable until Wagtail handles non-`id` keys (upstream issue 14568).

**Merge tags** (`{{first_name|there}}`) are listed in `pages/merge_tags.py` and filled in by os-webview
(`helpers/merge-tags.ts`), so a new tag needs a change in both repos. A panel with
`attrs=panel_attrs(...)` offers its tags in the rich text editors inside it
(`pages/static/pages/js/merge_tags.js`). Two Draftail traps for editor plugins:
- `window.React` may not be the copy Draftail renders with, so components that use hooks crash. Use a class.
- Among the command groups, only the first two can go without a label. A third crashes the `/` menu.

## API

API endpoints documented at: https://github.com/openstax/openstax-cms/wiki/API-Endpoints

Postman collection: https://www.postman.com/openstax/workspace/cms/overview

**The API is public.** The default permission is `AllowAny`, so anyone can call every
method a view supports and read every field it returns. List serializer fields by name
(`fields = '__all__'` publishes new model fields on its own) and give a view only the
methods its callers use. `PartnerSerializer` leaves out the Salesforce IDs, partner
status, lead sharing and equity rating that `update_partners` syncs for the admin.
The partners page filter menu comes from the registry in `salesforce/partner_filters.py`,
whose docstring lists every place a new partner field has to be added.
Errata text is stored as typed and escaped by `ErrataSerializer` on the way out,
because the site renders it as raw HTML.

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

## AI Authoring Assists (`ai_assist/`)

Wagtail AI integration (wagtail-ai + django-ai-core + any-llm) lives in
`ai_assist/`; see `ai_assist/README.md` for the whole picture. Two things worth
knowing before touching it:

- **Two provider stacks.** Rich-text prompts run on the legacy `llm` library
  (`WAGTAIL_AI["BACKENDS"]`); everything else — title/description, alt text,
  content feedback, the OpenStax voice rewrite — runs on any-llm
  (`WAGTAIL_AI["PROVIDERS"]`). New work should use the any-llm path.
- **OpenStax voice rewrite** is ours, not wagtail-ai's: it round-trips
  ContentState through Wagtail's `ContentstateConverter` server-side so the
  field's own feature list survives the rewrite, and briefs the model with the
  page it is editing.

## Accessibility Remediation Status

The Accessibility Hub (`/accessibility-hub`) publishes per-ancillary WCAG
remediation status. It used to be a hand-maintained raw-HTML table of 653 rows;
it is now driven by `TableBlock` data sources.

- **Field:** `remediation_status` on `books.FacultyResources`,
  `books.StudentResources` (per-book, because the same resource snippet can have
  a different status on each book) and on `books.Book` (the book's own Web PDF).
  Choices: `books.constants.REMEDIATION_STATUSES`; `REMEDIATION_OUTSTANDING`
  names the subset the hub shows. Blank = untracked, stays off the hub.
- **Table config:** the `book_resources` source gained `remediation`
  (`outstanding` is what the hub uses), `include_web_pdf`, and
  `resource_type='all'`; the `books` source gained `remediation='clear'` for the
  "fully remediated" list at the top of the page.
- **Backfill:** `manage.py backfill_remediation_status` parses the old HTML
  table into the fields. Dry-run by default, `--commit` to write. Matches books
  by the slug in each row's href (hub titles are hand-typed and contain typos).

**Locked resources:** `RESOURCE_FIELDS['link']` fails closed via
`_resource_link_cell` — a locked (or FK-null) resource emits a login prompt, never
its file URL. The per-request `?x=y` redaction in `books/serializers.py` cannot
work here: `get_api_representation` runs with no user and its output is cached and
served to every visitor.

The cell also carries a `resource_ref` marker (book slug/id, resource id, heading,
resource type) that os-webview uses to swap in the real per-user resource box
client-side. It matches the marker back to a `books/resources/` row by
`resource_id` (the through-row pk) first, falling back to heading matching when
`resource_id` is absent — either a synthetic row (e.g. Web PDF) or already-cached
table JSON (up to 30 days old) from before `resource_id` existed. Renaming those
keys breaks that override — and note os-webview camelCases every key of a page
payload before a block sees it, so it reads them as
`bookSlug`/`bookId`/`resourceId`/`resourceType`.

**Adding config to a nested StreamField block requires a migration.** Wagtail
bakes each StreamField's full block-tree deconstruction into migration state, so
editing `TableBlock`'s sub-blocks drifts every StreamField that nests it
(`news.PressIndex.faqs`, `pages.RootPage.body`, …). These are state-only, no
schema change — but CI runs `makemigrations --check`, so generate them.

## K12 Subject Pages

Two models are named `K12Subject`: the page (`pages`) and the snippet (`snippets`).
The page's `k12_subject` field links to the snippet, which supplies the intro text,
image and category. `K12Subject.listed_books()` on the snippet decides which books
the page lists. Titles and names can change without breaking the link.

- The field is required to publish but nullable, and the API returns empty values
  when it is blank.
- It is `SET_NULL` because modelcluster raises when it restores a draft whose
  `PROTECT` target is gone. The `before_delete_snippet` hook in
  `snippets/wagtail_hooks.py` blocks deleting a subject that a page or its
  latest draft uses.
- It can't be called `subject`: `pages.Subject` already puts that name on `Page`.
- The page can sit under a `K12MainPage` or the flex page with the slug `k12`
  (`can_exist_under`). Its address is `/k12/<subject>` under either one.
  `manage.py move_k12_subject_pages` moves them all to the flex page (`--commit` to write).

## Page Tree and Addresses

Most page types build their address in `get_url_parts` and ignore their place in the
tree, so moving a page usually leaves its address alone and creates no redirect. The
admin page list shows each address under the title: `_page_title_cell.html` in
`pages/templates/wagtailadmin/pages/listing/` replaces Wagtail's template, so compare
the two when upgrading Wagtail.

`manage.py group_home_pages` sorts the pages under Home into the groups listed in the command,
which follow the website's menu: Learn, Teach, About, Policies, Archive and so on (`--commit`
to write). Listed pages only move from directly under Home, so a page an editor puts somewhere
else stays there. Retired page types and K12 subject pages go to Archive from anywhere outside a
folder. The command also replaces draft pages that earlier stood in for folders.

`pages.Folder` groups pages in the admin. It has no address, can't be published, and can't
be deleted while it holds pages (`pages/wagtail_hooks.py`). A folder changes the tree path of
everything inside it, so a page type may only list `pages.Folder` in `parent_page_types` if its
address ignores its place in the tree (a test in `test_folders.py` checks every type). For a page
served at `/<slug>`, mix in `pages.addresses.FlatAddressMixin`. `_page_title_explore.html`, also a copy of Wagtail's, keeps the folder icon for
folders; Wagtail puts it on every page that has pages inside.
Both move commands use `pages/page_moves.py`, which stops if a page's address or who can view it would change.

`manage.py align_page_slugs` is for dev and staging. It gives rebuilt pages production's slugs
(`k12-staxify` becomes `k12`), so run it before the move commands, which look pages up by slug.

`manage.py sync_pages_from_prod` (dev and staging) links each page to the live production page
with the same type, language and slug, then replaces its content through wagtail-transfer.
Test pages have no match, so they stay. Books and the home page are linked but not updated.
A page can only be exported if every model it refers to is in `WAGTAILTRANSFER_LOOKUP_FIELDS`,
the export allowlist or `WAGTAILTRANSFER_NO_FOLLOW_MODELS`, so check those when adding a
chooser or foreign key to a page type.

Wagtail itself finds pages by tree path. `page_below_a_section` (`pages/addresses.py`) finds a
page by its `/<slug>` address when it sits deeper in the tree. The crawler middleware uses it, and
so does `/apps/cms/api/spike/<slug>/`, where os-webview loads the body of general pages.

Don't rename the slugs `new-subjects`, `openstax-news`, or ones starting with `k12-` or
ending in `-books` in the admin. The crawler middleware and os-webview look pages up by them.

`pages/templates/page.html` is what crawlers get for most pages, and its
`get_page_content` tag prints every CharField, TextField and StreamField on the page.
A new field that holds settings rather than copy goes in that tag's skip list
(`pages/templatetags/pages_tags.py`).

## Page Privacy

Wagtail's page privacy settings hide a page from everyone on openstax.org, whoever is
logged in. CloudFront strips cookies from `/apps/cms/api/*` and the pages API has no session
login, so no visitor ever passes the check. Our copies of Wagtail's privacy templates in
`pages/templates/wagtailadmin/shared/` tell editors so. Changing a page's privacy or moving it
clears the page cache. Blog search (`news/search.py`) ignores privacy settings.

## Home Page Workflow (Promote to Home)

The `RootPage` (site root, serves `/`) never moves between environments — it was
created after the wagtail-transfer preseed, so its ID differs per env and
transfers would duplicate it (and drag the whole child tree along). Instead:

1. Stage a homepage redesign as a **FlexPage** (previewable at `/<slug>`,
   transferable between envs — first transfer creates the ID mapping).
2. On the target env, use **"Promote to home page"** (button on FlexPages in
   the page listing "..." menu and editor header) — it copies `layout`, `body`,
   `school`, `promote_image`, `seo_title`, `search_description` onto that env's
   RootPage as a **draft revision only**. A human reviews and publishes.

Service: `pages/promote_home.py` (`promote_to_home(flex_page, user)`); view/hooks:
`pages/views_promote.py`, `pages/wagtail_hooks.py`. Rollback = revision revert.
Note: `RootPage.max_count = 1` is dead code (MTI — `RootPage.objects.count()`
includes FlexPages), left in place deliberately.

## Admin Login with OpenStax Accounts (`oxauth/`)

Off unless `ACCOUNTS_SSO_LOGIN=True`. When on, the Wagtail login page shows a
"Log in with your OpenStax account" button above the password form. The password
form stays until everyone has switched; a later PR removes it.

- **Identity** comes from decrypting the Accounts SSO cookie (`SSO_COOKIE_NAME`,
  `SSO_SIGNATURE_PUBLIC_KEY`, `SSO_ENCRYPTION_PRIVATE_KEY`, all per environment)
  with `openstax_accounts.functions.decrypt_cookie`. The cookie holds only
  `name` and `uuid`.
- **Roles** come from `GET {ACCOUNTS_URL}/api/user`, called server-side with only
  the SSO cookie forwarded (the same pattern as Assignments). The roles on the
  `ACCOUNTS_CMS_APP_NAME` application ("OpenStax CMS") are set by Accounts admins
  under "Apps & access".
- **Role mapping:** `admin` makes a superuser, `staff` sets `is_staff` (Django
  admin: Errata, Partners), and any other role names a Wagtail group,
  case-insensitive. Login and the middleware recheck (every
  `ACCOUNTS_ROLE_RECHECK_SECONDS`) overwrite the user's groups and both flags,
  and remove any direct `wagtailadmin.access_admin` permission (the 2022 login
  granted it to admins), so only roles let someone in. A `staff`-only user lands
  in the Django admin, whose login page also shows the Accounts button.
- **Admin notices:** with the flag on, the Wagtail user create/edit pages and
  the group pages say that roles and group membership come from Accounts and link
  to the user's Accounts record (`oxauth/templates/wagtailusers/`,
  `oxauth_tags`). Group permissions are still edited in the CMS; renaming a group
  drops its members until the Accounts role is renamed to match.
- **Linking users:** `OpenStaxUserProfile` (uuid), then exactly one active user
  with a matching verified email, then a new user with an unusable password.
  The API sends that flag as `is_verified` (Accounts' `ContactInfoRepresenter`
  renames `verified`); reading `verified` matches no one and every first login
  makes a new user. The uuid is unique; a concurrent first login that loses
  the race returns the user the winner linked.
  Never match by name: the 2022 version matched on display name, which merges
  two people with the same name into one user.
- **Manual links:** superusers can set "OpenStax Accounts UUID" on the Wagtail
  user edit page to link someone before their first login (when their emails
  differ) or to move a link off an accidental duplicate user. The form checks the
  uuid against Accounts (`uuid:` search, which ignores the searchable flag that
  limits `email:` searches to opted-in addresses). It needs a custom user
  viewset, so `INSTALLED_APPS` lists `oxauth.wagtail_users.WagtailUsersConfig`
  instead of `wagtail.users`. Unlinking ends that person's Accounts session at
  the next recheck.
- `AccountsSessionMiddleware` acts only on sessions logged in through
  `oxauth.backends.AccountsBackend`. It logs the user out when the cookie goes
  away or changes uuid, or when a recheck finds no access. If Accounts is down
  it keeps the session.
- The app keeps the name `oxauth` so its existing table and migrations
  (0001-0002, deployed in 2022) carry over. Don't rename it.
- `manage.py accounts_sso_report` (read-only) writes a CSV of active CMS users
  with their Accounts match and the roles they still need. Run it before
  turning the flag on in an environment.

## Audiences

`pages/audiences.py` lists the audience slugs editors pick for block rendering conditions,
next-page rules on the adoption and interest forms, and `SiteBanner.audience`. os-webview
matches them against the visitor's segments from sfapi's `/api/v1/personalization`, so a
slug must mean the same thing in all three repos. `adopter:renewal_due` includes everyone
in `adopter:lapsed`. A `level:` slug comes from a submitted form's answer when there is one,
otherwise from the school of a signed-in non-student. `book:assignable` comes only from a
form, so it is offered for blocks and next-page rules and not for banners.
`SiteBanner.purpose` is os-webview's analytics nudge type, so a new purpose needs a change there too.

When several site banners fit a page, os-webview shows the most specific one and picks at random between equals.
`donations/banner_overlap.py` repeats that rule to warn editors on save, so change both together.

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

## School Sync

`update_schools` copies Salesforce accounts (industry HE or K12, plus "Find Me A
Home") into `salesforce.School`. It runs two ways:

- **Daily, `--days=3`:** only accounts changed or deleted in the last 3 days. The
  query includes deleted accounts, so a school merged into another in Salesforce is
  removed here too. A missed run is caught by the next one within 3 days.
- **Monthly, on the 8th:** every school, then the Mapbox upload. This also catches
  anything the daily run missed.

Before a merged school is deleted, pages linked to it (live and draft) move to the
school it was merged into. If there is none, the link goes blank and Sentry gets a message.

`sync_thank_you_notes` matches notes to these rows by name. It can follow a merged
account only while the old one is in Salesforce's recycle bin (15 days), so the
school list has to stay fresher than that.

## Server-side PostHog Events

`errata_submitted` and `thankyou_note_submitted` are captured in the API views
(`ErrataView.perform_create`, `ThankYouNoteViewSet.post`), not in signals, so admin
edits and imports send nothing. Both go through `shared/analytics.py`. It does
nothing unless `POSTHOG_API_KEY` is set.

The browser posts `posthog_distinct_id`, `posthog_session_id` and `page_path` as
form fields. CloudFront strips cookies and headers on `/apps/cms/api/*`, so the body
is the only way they arrive. They are untrusted: `browser_ids(request)` validates
them and drops bad values. Identity is the account UUID, else the browser ID, else
the SDK's personless ID. The frontend must not also send these two events.

## Sentry

`shared/sentry.py` sets up Sentry when `SENTRY_DSN` is set. `shared/test_sentry.py`
checks what gets sent, because CI has no DSN. sentry-sdk 3 masks cookies, headers,
query strings and top-level stack variables. `build_event_mask` covers what it doesn't:
form fields and values nested in stack variables. The SSO cookie has to be named
explicitly, because `oxa` doesn't match the SDK's list.

## Form test receiver

The website learns where to post its renewal, adoption, interest, partner info and gated
content forms from `salesforce/forms/` and `webview-settings/`, and every environment's
database holds the same live Pardot addresses. The contact form posts to a live Zapier address
in osweb's code unless `webview-settings/` has a `contactEndpoint`, which only the receiver adds.

Where `FORM_TEST_RECEIVER` is on (`local` and `dev`), both endpoints publish
`salesforce/form-test/<form>/` instead, whatever is saved (`salesforce/form_test.py`). It
records the post, sends nothing on, and redirects to `success_location` like Pardot. Read
submissions in the Django admin under "Form test submissions"; the newest 500 are kept.

- A new form needs an entry in `WEBVIEW_SETTINGS` or `SALESFORCE_FORMS` there, or dev will send it live.
- Staging still posts to live Pardot and Zapier, so use clearly labeled test data there.
- The receiver can't catch a field that Pardot or Salesforce would reject.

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
