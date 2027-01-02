import re

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, ReferenceIndex, Revision, Site

from global_settings.functions import request_page_invalidation
from pages.addresses import FlatAddressMixin
from pages.models import FlexPage, GeneralPage, K12Subject

# Their addresses ignore the pages above them, so two in different folders can clash
FLAT_ADDRESS_TYPES = (FlatAddressMixin, FlexPage, GeneralPage, K12Subject)

# Rebuilt pages, which take over the address of the page they replaced
REBUILT = {
    'about-staxify': 'about',
    'ai-staxify': 'ai',
    'assignable-staxify': 'assignable',
    'ccr-staxify': 'college-and-career',
    'edustax-staxify': 'edustax',
    'faq-staxify': 'faq',
    'higher-education-staxify': 'higher-education',
    'impact-staxify': 'impact',
    'k12-staxify': 'k12',
    'press-staxify': 'news',
    'print-staxify': 'print',
    'research-staxify': 'research',
    'student-ai-staxify': 'student-ai',
    'student-hub-staxify': 'student-hub',
    'supporters-staxify': 'supporters',
}

# The same page under another slug
RENAMED = {
    'bookstore': 'bookstores',
    'he-main-page': 'higher-education-old',
    'k12-anatomy-physiology': 'k12-anatomy-and-physiology',
    'k12-government': 'k12-american-government',
    'nursing': 'nursing-books',
    'texas-algebra-1-curriculum': 'texas-algebra-curriculum',
    'texes-core-subjects-ec6-391-social-studies': 'texes-core-social-studies',
    'the-we-teach-texas-oer-library': 'we-teach-texas-oer-library',
}

STAXIFY_IN_TITLE = re.compile(r'\s*-\s*staxify$', re.IGNORECASE)


class Command(BaseCommand):
    help = (
        'Gives pages on dev and staging the slugs they have on production. A page already using '
        'the slug becomes <slug>-old and is unpublished. Lists the changes; pass --commit to make '
        'them. Safe to run again.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--commit', action='store_true', help='Make the changes.')

    def handle(self, *args, commit=False, **options):
        if settings.ENVIRONMENT == 'prod':
            raise CommandError('This copies production\'s slugs, so it doesn\'t run on production.')
        self.home = Site.objects.get(is_default_site=True).root_page

        plan = self.changes()
        for page, slug, replaced in plan:
            self.stdout.write(f'{page.slug} -> {slug}  {page.title}')
            if replaced:
                self.stdout.write(f'  replaces "{replaced.title}", which becomes {slug}-old, unpublished')
                self.list_links_to(replaced)

        if not commit:
            self.stdout.write(f'{len(plan)} to rename. Pass --commit to rename them.')
            return

        with transaction.atomic():
            for page, slug, replaced in plan:
                if replaced:
                    self.retire(replaced)
                self.rename_and_redirect(page, slug)
        if plan:
            request_page_invalidation()
        self.stdout.write(self.style.SUCCESS(f'Renamed {len(plan)}.'))

    def changes(self):
        plan = []
        claimed = set()
        for old, new in {**REBUILT, **RENAMED}.items():
            retired = f'{new}-old'
            for page in Page.objects.descendant_of(self.home).filter(slug=old).specific():
                using = self.pages_using(new, page)
                if old in RENAMED:
                    if using or new in claimed:
                        self.stdout.write(f'{old} skipped: another page uses {new}, or is about to')
                        continue
                elif len(using) > 1 or new in claimed:
                    raise CommandError(f'Nothing was renamed: more than one page would use {new}')
                elif using and (retired in claimed or self.pages_using(retired, using[0])):
                    raise CommandError(f'Nothing was renamed: {new} and {retired} are both already used')
                claimed.add(new)
                if using:
                    claimed.add(retired)
                plan.append((page, new, using[0] if using else None))
        return plan

    def pages_using(self, slug, page):
        """Pages that would clash with this one if it took the slug."""
        others = Page.objects.descendant_of(self.home).filter(slug=slug).exclude(pk=page.pk).specific()
        return [other for other in others
                if other.is_sibling_of(page) or other.is_child_of(self.home)
                or isinstance(other, FLAT_ADDRESS_TYPES)]

    def list_links_to(self, page):
        """Links chosen with the page picker follow the page, so they'd lead to the old one."""
        linking = []
        # group_by_source_object() raises if the index still lists something that was deleted
        sources = ReferenceIndex.get_references_to(page).order_by().values_list(
            'base_content_type', 'object_id').distinct()
        for content_type, pk in sources:
            model = ContentType.objects.get_for_id(content_type).model_class()
            source = model and model._base_manager.filter(pk=pk).first()
            if source:
                linking.append(str(source))
        if linking:
            self.stdout.write(f'  picked as a link in: {", ".join(linking)}')

    def retire(self, page):
        # Unpublished first, or Wagtail would redirect the address to the old page
        if page.live:
            page.unpublish()
        self.rename(page, f'{page.slug}-old', lambda title: f'{title} (Old)')

    def rename_and_redirect(self, page, slug):
        """Wagtail redirects the old address. Menus also link to k12- pages by plain slug."""
        if page.live and page.slug.startswith('k12-'):
            Redirect.objects.update_or_create(
                old_path=f'/{page.slug}', site=None, defaults={'redirect_page': page, 'redirect_link': ''})
        self.rename(page, slug, lambda title: STAXIFY_IN_TITLE.sub('', title))

    def rename(self, page, slug, retitle):
        page.slug = slug
        page.title = retitle(page.title)
        page.draft_title = retitle(page.draft_title)
        # Not validated: pages from before a field became required would fail
        page.save(clean=False)
        # The editor opens the latest revision, so publishing it would bring the old slug back
        revision = page.latest_revision
        if revision:
            title = retitle(revision.content['title'])
            content = {**revision.content, 'slug': slug, 'title': title, 'draft_title': title}
            Revision.objects.filter(pk=revision.pk).update(content=content, object_str=title)
