import json
from io import StringIO
from unittest import mock
from urllib.parse import urlsplit

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from wagtail.models import Page, Site
from wagtail_transfer.auth import digest_for_source
from wagtail_transfer.models import IDMapping

from pages.models import FlexPage, GeneralPage, RootPage
from salesforce.models import School

SECRET = 'transfer-test-key'
API = '/apps/cms/api/v2/pages/'
EXPORT = '/admin/wagtail-transfer/api/'


class FakeProduction:
    """Answers with what this site's own export returned when it stood in for production."""

    def __init__(self, client, pages):
        self.listing = client.get(API, {'limit': 100}).json()
        self.exports = {
            page.pk: client.get(f'{EXPORT}pages/{page.pk}/', {
                'digest': digest_for_source('prod', str(page.pk)), 'recursive': 'false'}).json()
            for page in pages}
        self.uids = {pk: uid for export in self.exports.values()
                     for label, pk, uid in export['mappings'] if label == 'wagtailcore.page'}
        IDMapping.objects.all().delete()

    @staticmethod
    def response(data):
        return mock.Mock(content=json.dumps(data).encode(), json=lambda: json.loads(json.dumps(data)))

    def get(self, url, **kwargs):
        path = urlsplit(url).path
        if path == API:
            return self.response(self.listing)
        return self.response(self.exports[int(path.rstrip('/').rsplit('/', 1)[1])])

    def post(self, url, data, **kwargs):
        ids = json.loads(data)['wagtailcore.page']
        return self.response({'mappings': [['wagtailcore.page', pk, self.uids[pk]] for pk in ids]})


@override_settings(
    WAGTAILTRANSFER_SECRET_KEY=SECRET,
    WAGTAILTRANSFER_SOURCES={'prod': {'BASE_URL': f'https://prod.example.com{EXPORT[:-4]}', 'SECRET_KEY': SECRET}})
class SyncPagesFromProdTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='sync-test-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()

    def setUp(self):
        Site.clear_site_root_paths_cache()
        about = self.flex('About', 'about')
        faq = self.flex('FAQ', 'faq')
        faq.related_pages.create(related_page=about)
        faq.save()
        portal = self.flex('Portal', 'portal', parent=about)
        pages = [self.home, about, faq, portal]
        self.production = FakeProduction(self.client, pages)
        for page in (portal, faq, about):
            Page.objects.get(pk=page.pk).delete()

        self.about = self.flex('Dev about', 'about')
        self.faq = self.flex('Dev FAQ', 'faq')
        self.test_page = self.flex('DI Tables', 'di-tables')
        self.test_page.related_pages.create(related_page=self.about)
        self.test_page.save()

    def flex(self, title, slug, parent=None):
        parent = Page.objects.get(pk=(parent or self.home).pk)
        return parent.add_child(instance=FlexPage(title=title, slug=slug, body=[], layout=[]))

    def run_command(self, *args):
        self.out = StringIO()
        with mock.patch('pages.management.commands.sync_pages_from_prod.requests', self.production):
            call_command('sync_pages_from_prod', *args, stdout=self.out, stderr=self.out)
        return self.out.getvalue()

    def page(self, page):
        return Page.objects.get(pk=page.pk).specific

    def test_only_lists_the_pages_without_commit(self):
        output = self.run_command()
        self.assertIn('3 to link, 2 to update, 0 to add', output)
        self.assertIn('about  Dev about', output)
        self.assertIn('Only on production (pass --add-missing to add them):\n  portal  Portal', output)
        self.assertEqual(self.page(self.about).title, 'Dev about')
        self.assertFalse(IDMapping.objects.exists())

    def test_updates_matching_pages_in_place(self):
        self.run_command('--commit')
        about, faq = self.page(self.about), self.page(self.faq)
        self.assertEqual((about.title, about.draft_title, about.live), ('About', 'About', True))
        self.assertFalse(about.has_unpublished_changes)
        self.assertEqual(about.get_latest_revision_as_object().title, 'About')
        self.assertEqual([link.related_page_id for link in faq.related_pages.all()], [self.about.pk])

    def test_leaves_pages_that_are_not_on_production_alone(self):
        self.run_command('--commit', '--add-missing')
        test_page = self.page(self.test_page)
        self.assertEqual((test_page.title, test_page.live), ('DI Tables', True))
        self.assertEqual([link.related_page_id for link in test_page.related_pages.all()], [self.about.pk])

    def test_links_the_home_page_without_updating_it(self):
        RootPage.objects.filter(pk=self.home.pk).update(title='Dev home')
        self.run_command('--commit')
        self.assertEqual(self.page(self.home).title, 'Dev home')
        self.assertEqual(str(IDMapping.objects.get(local_id=self.home.pk).uid), self.production.uids[self.home.pk])

    def test_replaces_a_link_to_another_page(self):
        IDMapping.objects.create(uid=self.production.uids[self.production.listing['items'][1]['id']],
                                 content_object=self.test_page)
        self.run_command('--commit')
        self.assertEqual(self.page(self.test_page).title, 'DI Tables')
        self.assertEqual(self.page(self.about).title, 'About')

    def test_adds_missing_pages_under_the_same_parent(self):
        self.run_command('--commit', '--add-missing')
        portal = FlexPage.objects.get(slug='portal')
        self.assertEqual((portal.title, portal.live, portal.get_parent().pk), ('Portal', True, self.about.pk))
        self.run_command('--commit', '--add-missing')
        self.assertEqual(FlexPage.objects.filter(slug='portal').count(), 1)

    def test_only_and_skip(self):
        self.assertIn('1 to update', self.run_command('--only', 'faq'))
        self.assertIn('1 to update', self.run_command('--skip', 'faq'))
        with self.assertRaisesMessage(CommandError, 'Not live on production: nope'):
            self.run_command('--only', 'nope')

    def test_does_not_match_another_kind_of_page(self):
        Page.objects.get(pk=self.faq.pk).delete()
        Page.objects.get(pk=self.home.pk).add_child(
            instance=GeneralPage(title='General FAQ', slug='faq', body=[]))
        output = self.run_command('--commit', '--add-missing')
        self.assertIn('faq is a pages.FlexPage on production and "General FAQ" here is a pages.GeneralPage', output)
        self.assertEqual(Page.objects.get(slug='faq').title, 'General FAQ')

    def test_keeps_the_school_chosen_here(self):
        school = School.objects.create(name='Test High School')
        FlexPage.objects.filter(pk=self.about.pk).update(school=school)
        self.run_command('--commit')
        self.assertEqual(self.page(self.about).school, school)

    def test_one_failed_page_does_not_stop_the_others(self):
        export = next(e for e in self.production.exports.values()
                      if any(o['fields'].get('slug') == 'about' for o in e['objects']))
        key = next(o for o in export['objects'] if o['fields'].get('slug') == 'about')['fields']['translation_key']
        Page.objects.filter(pk=self.test_page.pk).update(translation_key=key)

        with self.assertRaisesMessage(CommandError, '1 failed and were left as they were: about'):
            self.run_command('--commit')

        self.assertIn('"DI Tables" is the same page with the slug di-tables', self.out.getvalue())
        self.assertEqual(self.page(self.about).title, 'Dev about')
        self.assertEqual(self.page(self.faq).title, 'FAQ')

    @override_settings(ENVIRONMENT='prod')
    def test_does_not_run_on_production(self):
        with self.assertRaisesMessage(CommandError, "doesn't run on production"):
            self.run_command('--commit')

    def test_needs_production_as_a_source(self):
        with self.assertRaisesMessage(CommandError, '"live" is not a source this environment can import from (it has: prod)'):
            self.run_command('--source', 'live')
