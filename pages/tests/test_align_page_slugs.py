from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, ReferenceIndex, Site

from pages.models import FAQ, FlexPage, K12MainPage, K12Subject, RootPage


class AlignPageSlugsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='align-test-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.old_k12 = cls.add(cls.home, K12MainPage, 'K12 Main Page', 'k12')
        cls.algebra = cls.add(cls.old_k12, K12Subject, 'Algebra', 'k12-algebra')
        cls.government = cls.add(cls.old_k12, K12Subject, 'Government', 'k12-government')
        cls.new_k12 = cls.flex('K12 - Staxify', 'k12-staxify')
        cls.old_faq = cls.add(cls.home, FAQ, 'FAQ', 'faq')
        cls.new_faq = cls.flex('FAQ - Staxify', 'faq-staxify')
        cls.subjects = cls.flex('K12 Subjects- Staxify', 'k12-subjects-staxify')

    @staticmethod
    def add(parent, model, title, slug):
        """A live page with its required fields blank, as older ones have."""
        page = parent.add_child(instance=model(title=title, slug=slug, live=False))
        page.live = True
        page.save(clean=False)
        return page

    @classmethod
    def flex(cls, title, slug):
        return cls.home.add_child(instance=FlexPage(title=title, slug=slug, body=[], layout=[]))

    def run_command(self, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('align_page_slugs', *args, stdout=out, skip_checks=False)
        return out.getvalue()

    def page(self, page):
        return Page.objects.get(pk=page.pk).specific

    def test_only_lists_the_changes_without_commit(self):
        self.new_faq.related_pages.create(related_page=self.old_faq)
        self.new_faq.save()
        output = self.run_command()
        self.assertIn('3 to rename', output)
        self.assertIn('k12-staxify -> k12  K12 - Staxify', output)
        self.assertIn('replaces "K12 Main Page", which becomes k12-old, unpublished', output)
        self.assertIn('picked as a link in: FAQ - Staxify', output)
        self.assertEqual(self.page(self.new_k12).slug, 'k12-staxify')
        self.assertTrue(self.page(self.old_faq).live)

    def test_skips_links_from_something_deleted(self):
        redirect = Redirect.objects.create(old_path='/gone', redirect_page=self.old_k12)
        ReferenceIndex.create_or_update_for_object(redirect)
        self.new_faq.related_pages.create(related_page=self.old_k12)
        self.new_faq.save()
        Redirect.objects.filter(pk=redirect.pk)._raw_delete('default')
        self.assertIn('picked as a link in: FAQ - Staxify', self.run_command())

    def test_rebuilt_page_takes_over_the_address(self):
        self.assertIn('Renamed 3', self.run_command('--commit'))

        new, old = self.page(self.new_faq), self.page(self.old_faq)
        self.assertEqual((new.slug, new.title, new.live), ('faq', 'FAQ', True))
        self.assertEqual((old.slug, old.title, old.live), ('faq-old', 'FAQ (Old)', False))
        self.assertEqual(new.get_url_parts()[2], '/faq')
        self.assertEqual(self.page(self.subjects).slug, 'k12-subjects-staxify')

    def test_pages_below_a_replaced_page_stay_live_and_keep_their_addresses(self):
        self.run_command('--commit')
        algebra = self.page(self.algebra)
        self.assertTrue(algebra.live)
        self.assertEqual(algebra.get_url_parts()[2], '/k12/algebra')
        self.assertIn('/k12-old/', algebra.url_path)
        self.assertEqual(self.page(self.government).slug, 'k12-american-government')

    def test_old_addresses_redirect_to_the_page(self):
        self.run_command('--commit')
        paths = dict(Redirect.objects.values_list('old_path', 'redirect_page_id'))
        self.assertEqual(paths, {
            '/faq-staxify': self.new_faq.pk,
            '/k12-staxify': self.new_k12.pk,
            '/k12/staxify': self.new_k12.pk,
            '/k12/government': self.government.pk,
            '/k12-government': self.government.pk,
        })
        self.assertEqual(Redirect.objects.get(old_path='/faq-staxify').link, self.page(self.new_faq).url)

    def test_draft_changes_stay_drafts_and_publish_with_the_new_slug(self):
        self.new_faq.search_description = 'Draft text'
        self.new_faq.save_revision()

        self.run_command('--commit')

        page = self.page(self.new_faq)
        self.assertEqual(page.search_description, '')
        self.assertTrue(page.has_unpublished_changes)
        page.latest_revision.publish()
        page = self.page(self.new_faq)
        self.assertEqual((page.slug, page.title, page.search_description), ('faq', 'FAQ', 'Draft text'))

    def test_second_run_changes_nothing(self):
        self.run_command('--commit')
        self.assertIn('Renamed 0', self.run_command('--commit'))

    def test_k12_subjects_can_move_afterwards(self):
        self.run_command('--commit')
        call_command('move_k12_subject_pages', '--commit', stdout=StringIO())
        self.assertEqual(self.page(self.algebra).get_parent().pk, self.new_k12.pk)
        self.assertEqual(self.page(self.algebra).get_url_parts()[2], '/k12/algebra')

    def test_stops_if_the_old_slug_is_taken_too(self):
        self.flex('Spare', 'faq-old')
        with self.assertRaisesMessage(CommandError, 'faq and faq-old are both already used'):
            self.run_command('--commit')
        self.assertEqual(self.page(self.new_k12).slug, 'k12-staxify')

    def test_finds_a_page_using_the_slug_in_another_folder(self):
        self.old_faq.delete()
        self.subjects.refresh_from_db()
        nested = self.subjects.add_child(instance=FlexPage(title='FAQ', slug='faq', body=[], layout=[]))
        self.run_command('--commit')
        self.assertEqual((self.page(nested).slug, self.page(nested).live), ('faq-old', False))
        self.assertEqual(self.page(self.new_faq).slug, 'faq')

    def test_stops_if_two_pages_already_use_the_slug(self):
        self.subjects.add_child(instance=FlexPage(title='FAQ', slug='faq', body=[], layout=[]))
        with self.assertRaisesMessage(CommandError, 'more than one page would use faq'):
            self.run_command('--commit')
        self.assertTrue(self.page(self.old_faq).live)

    def test_skips_a_plain_rename_to_a_slug_a_retired_page_is_taking(self):
        retired = self.flex('Higher Ed', 'higher-education')
        self.flex('Higher Ed - Staxify', 'higher-education-staxify')
        older = self.flex('HE Main Page', 'he-main-page')
        self.assertIn('he-main-page skipped', self.run_command('--commit'))
        self.assertEqual(self.page(retired).slug, 'higher-education-old')
        self.assertEqual(self.page(older).slug, 'he-main-page')

    def test_keeps_a_draft_title(self):
        self.new_faq.title = 'Help Center'
        self.new_faq.save_revision()
        self.run_command('--commit')
        page = self.page(self.new_faq)
        self.assertEqual((page.title, page.draft_title), ('FAQ', 'Help Center'))
        page.latest_revision.publish()
        self.assertEqual(self.page(self.new_faq).title, 'Help Center')

    def test_skips_a_plain_rename_when_the_slug_is_taken(self):
        self.old_k12.refresh_from_db()
        self.add(self.old_k12, K12Subject, 'American Government', 'k12-american-government')
        self.assertIn('k12-government skipped', self.run_command('--commit'))
        self.assertEqual(self.page(self.government).slug, 'k12-government')

    @override_settings(ENVIRONMENT='prod')
    def test_does_not_run_on_production(self):
        with self.assertRaisesMessage(CommandError, "doesn't run on production"):
            call_command('align_page_slugs', '--commit')
