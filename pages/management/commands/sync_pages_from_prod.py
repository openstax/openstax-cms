import json
from collections import defaultdict
from urllib.parse import urljoin

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.models import Page, Site
from wagtail_transfer.auth import digest_for_source, requests_auth
from wagtail_transfer.locators import get_locator_for_model
from wagtail_transfer.models import IDMapping
from wagtail_transfer.operations import ImportPlanner
from wagtail_transfer.views import import_missing_object_data

from global_settings.functions import request_page_invalidation

# Linked, so links to them work, but not updated. Saving a book calls Salesforce and can
# change every other book, and each environment has its own home page.
LINK_ONLY = ('books.Book', 'pages.RootPage')

LINK_BATCH = 25
TIMEOUT = 60


def page_key(item):
    """What makes two pages the same page. IDs and places in the tree differ between environments."""
    return item['meta']['type'], item['meta']['locale'], item['meta']['slug']


def page_type(page):
    return page.specific_class._meta.label if page.specific_class else 'removed page type'


class Command(BaseCommand):
    help = (
        'Links each page on dev or staging to the live production page with the same type, '
        'language and slug, and replaces its content with production\'s. Pages with no match '
        'are left alone. Lists the pages; pass --commit to update them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Link and update the pages.')
        parser.add_argument('--add-missing', action='store_true',
                            help='Also add live production pages that don\'t exist here.')
        parser.add_argument('--only', nargs='+', metavar='SLUG', help='Update or add just these pages.')
        parser.add_argument('--skip', nargs='+', metavar='SLUG', default=[], help='Leave these pages\' content alone.')
        parser.add_argument('--source', default='prod', help='Name of production in WAGTAILTRANSFER_SOURCES.')

    def handle(self, *args, commit=False, add_missing=False, only=None, skip=(), source='prod', **options):
        if settings.ENVIRONMENT == 'prod':
            raise CommandError('This copies from production, so it doesn\'t run on production.')
        if source not in settings.WAGTAILTRANSFER_SOURCES:
            names = ', '.join(settings.WAGTAILTRANSFER_SOURCES) or 'none'
            raise CommandError(f'"{source}" is not a source this environment can import from (it has: {names}).')
        self.source = source
        self.source_url = settings.WAGTAILTRANSFER_SOURCES[source]['BASE_URL']
        self.home = Site.objects.get(is_default_site=True).root_page

        production = self.production_pages()
        matches, missing = self.match(production)
        if only:
            unknown = set(only) - {item['meta']['slug'] for item in production}
            if unknown:
                raise CommandError(f'Not live on production: {", ".join(sorted(unknown))}')

        def chosen(item):
            slug = item['meta']['slug']
            return (item['meta']['type'] not in LINK_ONLY and slug not in skip and (not only or slug in only))

        updates = [(item, page) for item, page in matches if chosen(item)]
        additions = [item for item in missing if chosen(item)]

        self.stdout.write('Content replaced with production\'s:')
        for item, page in updates:
            edited = f', last edited here {page.latest_revision_created_at:%Y-%m-%d}' \
                if page.latest_revision_created_at else ''
            self.stdout.write(f'  {page.slug}  {page.title}{edited}')
        self.stdout.write('\nAdded from production:' if add_missing else
                          '\nOnly on production (pass --add-missing to add them):')
        for item in additions:
            self.stdout.write(f'  {item["meta"]["slug"]}  {item["title"]}')
        if not add_missing:
            additions = []

        self.stdout.write(f'\n{len(matches)} to link, {len(updates)} to update, {len(additions)} to add.')
        if not commit:
            self.stdout.write('Pass --commit to make the changes.')
            return

        self.link(matches)
        failed = self.copy(updates, additions)
        request_page_invalidation()
        done = len(updates) + len(additions) - len(failed)
        self.stdout.write(self.style.SUCCESS(f'\nLinked {len(matches)}. Updated or added {done}.'))
        if failed:
            raise CommandError(f'{len(failed)} failed and were left as they were: {", ".join(failed)}')

    def production_pages(self):
        url = urljoin(self.source_url, '/apps/cms/api/v2/pages/')
        items = []
        while True:
            response = requests.get(url, params={'limit': 100, 'offset': len(items)}, timeout=TIMEOUT,
                                    auth=requests_auth(self.source))
            response.raise_for_status()
            data = response.json()
            items += data['items']
            if not data['items'] or len(items) >= data['meta']['total_count']:
                return items

    def match(self, production):
        here = defaultdict(list)
        slugs_here = defaultdict(list)
        pages = Page.objects.descendant_of(self.home, inclusive=True).select_related('locale', 'content_type')
        for page in pages:
            here[page_type(page), page.locale.language_code, page.slug].append(page)
            slugs_here[page.locale.language_code, page.slug].append(page)
        there = defaultdict(list)
        for item in production:
            there[page_key(item)].append(item)

        matches, missing = [], []
        for key, items in there.items():
            type_, locale, slug = key
            if len(items) > 1 or len(here[key]) > 1:
                self.stdout.write(f'Not matched: more than one page is a {type_} with the slug {slug}')
            elif here[key]:
                matches.append((items[0], here[key][0]))
            elif slugs_here[locale, slug]:
                other = slugs_here[locale, slug][0]
                self.stdout.write(f'Not matched: {slug} is a {type_} on production and '
                                  f'"{other.title}" here is a {page_type(other)}')
            else:
                missing.append(items[0])
        return matches, missing

    def link(self, matches):
        """Give each page the ID that wagtail-transfer knows its production page by."""
        locator = get_locator_for_model(Page)
        pages = {item['id']: page for item, page in matches}
        ids = list(pages)
        for start in range(0, len(ids), LINK_BATCH):
            for label, source_id, uid in self.export_objects(ids[start:start + LINK_BATCH])['mappings']:
                if label != 'wagtailcore.page' or source_id not in ids[start:start + LINK_BATCH]:
                    continue
                page = pages[source_id]
                with transaction.atomic():
                    IDMapping.objects.filter(
                        content_type=locator.content_type, local_id=page.pk).exclude(uid=uid).delete()
                    locator.attach_uid(page, uid)

    def export_objects(self, ids):
        body = json.dumps({'wagtailcore.page': ids})
        response = requests.post(
            f'{self.source_url}api/objects/', params={'digest': digest_for_source(self.source, body)},
            auth=requests_auth(self.source), data=body, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()

    def copy(self, updates, additions):
        # Added pages go first, and again at the end: a link to a page that isn't here yet is dropped
        todo = [*additions, *(item for item, _ in updates), *additions]
        failed = {}
        for item in todo:
            slug = item['meta']['slug']
            try:
                self.copy_page(item['id'], item['meta']['locale'])
            except Exception as error:
                failed[slug] = error
                self.stderr.write(f'  {slug} failed: {error}')
            else:
                failed.pop(slug, None)
                self.stdout.write(f'  {slug} copied')
        return failed

    def copy_page(self, source_id, locale):
        response = requests.get(
            f'{self.source_url}api/pages/{source_id}/', auth=requests_auth(self.source), timeout=TIMEOUT,
            params={'digest': digest_for_source(self.source, str(source_id)), 'recursive': 'false'})
        response.raise_for_status()
        data = response.json()
        fields = next(obj for obj in data['objects'] if obj['pk'] == source_id and 'parent_id' in obj)['fields']
        # Schools come from each environment's own Salesforce, so keep the one chosen here
        fields.pop('school', None)
        self.check_for_copy_under_another_slug(fields, locale)

        planner = ImportPlanner.for_page(
            source=source_id, destination=self.parent_here(data, source_id).pk, source_site=self.source)
        planner.add_json(json.dumps(data))
        import_missing_object_data(self.source, planner)
        # The import saves a revision after the page, which marks it as having a draft
        page_id = planner.context.destination_ids_by_source[(Page, source_id)]
        Page.objects.filter(pk=page_id, live=True).update(has_unpublished_changes=False)

    def check_for_copy_under_another_slug(self, fields, locale):
        """The environments share some history, so an old page can be here under another slug."""
        copy = Page.objects.filter(
            translation_key=fields['translation_key'], locale__language_code=locale,
        ).exclude(slug=fields['slug']).first()
        if copy:
            raise CommandError(f'"{copy.title}" is the same page with the slug {copy.slug}. '
                               f'Change its slug to {fields["slug"]} and run this again.')

    def parent_here(self, data, source_id):
        """Where to add the page if it's new: under its production parent if that's here, or Home."""
        parent_id = next(obj['parent_id'] for obj in data['objects']
                         if obj['pk'] == source_id and 'parent_id' in obj)
        uid = next(uid for label, pk, uid in data['mappings'] if label == 'wagtailcore.page' and pk == parent_id)
        return get_locator_for_model(Page).find(uid) or self.home
