import importlib
import json
import uuid
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, Site
from wagtail.test.utils import WagtailTestUtils
from wagtail.test.utils.form_data import nested_form_data
from wagtail_transfer.operations import ImportPlanner
from wagtail_transfer.serializers import PageSerializer

from books.models import Book, BookIndex, K12BookSubjects
from pages.models import FlexPage, K12MainPage, K12Subject as K12SubjectPage, RootPage
from snippets.models import K12Subject


class K12SubjectTestCase(WagtailTestUtils, TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='k12-test-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.k12 = cls.home.add_child(instance=K12MainPage(
            title='K12', slug='k12', banner_headline='h', banner_description='d',
            subject_list_default='s', highlights_header='h',
            subject_library_header='h', subject_library_description='d'))
        cls.book_index = cls.home.add_child(instance=BookIndex(
            title='Books', slug='books-index', page_description='d',
            dev_standard_1_description='d', dev_standard_2_description='d',
            dev_standard_3_description='d', dev_standard_4_description='d'))
        cls.psychology = K12Subject.objects.create(
            name='Psychology', intro_text='<p>Intro</p>', subject_category='Social Studies')
        cls.page = cls.k12.add_child(instance=K12SubjectPage(
            title='Pyschology', slug='k12-psychology', k12_subject=cls.psychology,
            books_heading='Books', books_short_desc='<p>d</p>', adoption_link='https://openstax.org/adoption'))

    def add_book(self, title, subject=None, **kwargs):
        book = self.book_index.add_child(instance=Book(
            title=title, slug=title.lower().replace(' ', '-'), description='d',
            publish_date='2026-01-01', locale=self.book_index.locale, **kwargs))
        for _ in range(2 if subject else 0):
            K12BookSubjects.objects.create(k12book_subject=book, subject=subject)
        return book

    def get_from_api(self, page):
        return self.client.get(f'/apps/cms/api/v2/pages/{page.pk}/')


class K12SubjectPageTests(K12SubjectTestCase):
    def test_content_comes_from_the_linked_subject_whatever_the_title(self):
        data = self.get_from_api(self.page).json()
        self.assertEqual(data['title'], 'Pyschology')
        self.assertEqual(data['subject_intro'], '<p>Intro</p>')
        self.assertEqual(data['subject_category'], 'Social Studies')

    def test_renaming_the_snippet_keeps_content_and_books(self):
        self.add_book('Psych Book', self.psychology)
        self.psychology.name = 'Psychology and Sociology'
        self.psychology.save()
        data = self.get_from_api(self.page).json()
        self.assertEqual(data['subject_intro'], '<p>Intro</p>')
        self.assertEqual([b['title'] for b in data['books']], ['Psych Book'])

    def test_books_are_tagged_not_retired_and_listed_once(self):
        self.add_book('Listed', self.psychology)
        self.add_book('Retired', self.psychology, book_state='retired')
        self.add_book('Other', K12Subject.objects.create(name='Biology'))
        self.add_book('Untagged')
        self.assertEqual([b['title'] for b in self.page.books], ['Listed'])

    def test_no_subject_returns_empty_values(self):
        K12SubjectPage.objects.filter(pk=self.page.pk).update(k12_subject=None)
        response = self.get_from_api(self.page)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['subject_intro'], '')
        self.assertIsNone(data['subject_image'])
        self.assertEqual(data['subject_category'], '')
        self.assertEqual(data['books'], [])
        self.assertEqual(data['student_resource_headers'], [])
        self.assertEqual(data['faculty_resource_headers'], [])


class MoveK12SubjectPagesTests(K12SubjectTestCase):
    def setUp(self):
        self.k12.slug = 'k12-old'
        self.k12.save()
        self.new_k12 = self.home.add_child(instance=FlexPage(title='New K12', slug='k12', layout=[], body=[]))
        self.draft = self.k12.add_child(instance=K12SubjectPage(
            title='Biology', slug='k12-biology', live=False, books_heading='Books',
            books_short_desc='<p>d</p>', adoption_link='https://openstax.org/adoption'))

    def run_command(self, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('move_k12_subject_pages', *args, stdout=out)
        return out.getvalue()

    def slugs_under(self, parent):
        return list(Page.objects.get(pk=parent.pk).get_children().values_list('slug', flat=True))

    def test_only_lists_the_moves_without_commit(self):
        self.assertIn('2 to move', self.run_command())
        self.assertEqual(self.slugs_under(self.new_k12), [])

    def test_moves_live_and_draft_pages_in_order_and_can_run_again(self):
        self.assertIn('Moved 2', self.run_command('--commit'))
        self.assertEqual(self.slugs_under(self.new_k12), ['k12-psychology', 'k12-biology'])
        self.assertEqual(self.slugs_under(self.k12), [])
        self.assertEqual(self.get_from_api(self.page).status_code, 200)
        self.assertFalse(Redirect.objects.exists())
        self.assertIn('Moved 0', self.run_command('--commit'))

    def test_moves_nothing_when_a_slug_is_taken(self):
        self.new_k12.add_child(instance=FlexPage(title='Taken', slug='k12-biology', layout=[], body=[]))
        with self.assertRaisesMessage(CommandError, 'k12-biology is already used'):
            self.run_command('--commit')
        self.assertEqual(self.slugs_under(self.new_k12), ['k12-biology'])

    def test_needs_the_current_k12_page(self):
        self.new_k12.delete()
        with self.assertRaisesMessage(CommandError, 'Expected one flex page'):
            self.run_command('--commit')


class K12SubjectAdminTests(K12SubjectTestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username='k12-admin', email='k12-admin@example.com', password='secret'))
        self.page_edit_url = reverse('wagtailadmin_pages:edit', args=[self.page.pk])
        self.snippet_edit_url = reverse('wagtailsnippets_snippets_k12subject:edit', args=[self.psychology.pk])
        self.snippet_list_url = reverse('wagtailsnippets_snippets_k12subject:list')

    def post_page(self, **overrides):
        fields = ['title', 'slug', 'subheader', 'about_books_heading', 'about_books_text', 'adoption_heading',
                  'adoption_link_text', 'quote_heading', 'resources_heading', 'blogs_heading',
                  'rfi_heading', 'rfi_text', 'books_heading']
        data = {name: getattr(self.page, name) for name in fields}
        rich_text = json.dumps({'blocks': [{'key': 'a', 'type': 'unstyled', 'text': 'x', 'depth': 0,
                                            'inlineStyleRanges': [], 'entityRanges': []}], 'entityMap': {}})
        data.update(books_short_desc=rich_text, adoption_text=rich_text,
                    adoption_link='https://openstax.org/adoption', k12_subject=self.psychology.pk,
                    comments={'TOTAL_FORMS': 0, 'INITIAL_FORMS': 0, 'MIN_NUM_FORMS': 0, 'MAX_NUM_FORMS': ''})
        data.update(overrides)
        return self.client.post(self.page_edit_url, nested_form_data(data))

    def test_page_editor_names_the_subject_and_counts_books(self):
        self.add_book('Psych Book', self.psychology)
        response = self.client.get(self.page_edit_url)
        self.assertContains(response, self.snippet_edit_url)
        self.assertContains(response, 'It lists the 1 book tagged with that K12 subject')

    def test_page_editor_warns_when_no_books_are_tagged(self):
        self.assertContains(self.client.get(self.page_edit_url), 'No books are tagged with that K12 subject')

    def test_page_editor_warns_when_no_subject_is_saved(self):
        K12SubjectPage.objects.filter(pk=self.page.pk).update(k12_subject=None)
        self.assertContains(self.client.get(self.page_edit_url), 'No K12 subject is saved on this page')

    def test_page_moves_only_under_the_k12_flex_page_and_keeps_its_address(self):
        self.k12.slug = 'k12-old'
        self.k12.save()
        new_k12 = self.home.add_child(instance=FlexPage(title='K12', slug='k12', layout=[], body=[]))
        other = self.home.add_child(instance=FlexPage(title='About', slug='about', layout=[], body=[]))
        self.assertTrue(K12SubjectPage.can_create_at(new_k12))
        self.assertFalse(K12SubjectPage.can_create_at(other))
        self.assertFalse(self.page.can_move_to(other))

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('wagtailadmin_pages:move_confirm', args=[self.page.pk, new_k12.pk]))
        page = K12SubjectPage.objects.get(pk=self.page.pk)
        self.assertEqual(page.get_parent().pk, new_k12.pk)
        self.assertEqual(page.get_url_parts()[2], '/k12/psychology')
        self.assertFalse(Redirect.objects.filter(redirect_page=page).exists())

    def test_new_page_form_renders(self):
        url = reverse('wagtailadmin_pages:add', args=['pages', 'k12subject', self.k12.pk])
        self.assertContains(self.client.get(url), 'No K12 subject is saved on this page')

    def test_publishing_needs_a_subject_but_a_draft_does_not(self):
        response = self.post_page(k12_subject='', **{'action-publish': '1'})
        self.assertIn('k12_subject', response.context['form'].errors)
        self.assertEqual(self.post_page(k12_subject='').status_code, 302)

        self.assertEqual(self.post_page(title='Renamed', **{'action-publish': '1'}).status_code, 302)
        self.page.refresh_from_db()
        self.assertEqual((self.page.title, self.page.k12_subject), ('Renamed', self.psychology))

    def test_snippet_editor_links_the_pages_that_use_it(self):
        self.assertContains(self.client.get(self.snippet_edit_url), self.page_edit_url)
        unused = K12Subject.objects.create(name='Unused')
        url = reverse('wagtailsnippets_snippets_k12subject:edit', args=[unused.pk])
        self.assertContains(self.client.get(url), 'No K12 subject page uses this subject')
        self.assertEqual(self.client.get(reverse('wagtailsnippets_snippets_k12subject:add')).status_code, 200)

    def test_subject_in_use_cannot_be_deleted(self):
        single = reverse('wagtailsnippets_snippets_k12subject:delete', args=[self.psychology.pk])
        bulk = reverse('wagtail_bulk_action', args=['snippets', 'k12subject', 'delete'])
        for url in (single, f'{bulk}?id={self.psychology.pk}'):
            with self.subTest(url=url):
                response = self.client.post(url, follow=True)
                self.assertRedirects(response, self.snippet_list_url)
                self.assertContains(response, 'be deleted because these K12 pages use it: Pyschology')
                self.assertTrue(K12Subject.objects.filter(pk=self.psychology.pk).exists())

    def test_subject_picked_only_in_a_draft_cannot_be_deleted(self):
        other = K12Subject.objects.create(name='Other')
        self.assertEqual(self.post_page(k12_subject=other.pk).status_code, 302)
        self.page.refresh_from_db()
        self.assertEqual(self.page.k12_subject, self.psychology)

        single = reverse('wagtailsnippets_snippets_k12subject:delete', args=[other.pk])
        bulk = reverse('wagtail_bulk_action', args=['snippets', 'k12subject', 'delete'])
        for url in (single, f'{bulk}?id={other.pk}'):
            with self.subTest(url=url):
                response = self.client.post(url, follow=True)
                self.assertContains(response, 'use it: Pyschology (draft)')
                self.assertTrue(K12Subject.objects.filter(pk=other.pk).exists())

        response = self.client.get(reverse('wagtailsnippets_snippets_k12subject:edit', args=[other.pk]))
        self.assertContains(response, 'Unpublished drafts of')
        self.assertNotContains(response, 'No K12 subject page uses this subject')

    def test_unused_subject_can_be_deleted(self):
        unused = K12Subject.objects.create(name='Unused')
        self.client.post(reverse('wagtailsnippets_snippets_k12subject:delete', args=[unused.pk]))
        self.assertFalse(K12Subject.objects.filter(pk=unused.pk).exists())

    def test_draft_pointing_at_a_deleted_subject_still_opens(self):
        other = K12Subject.objects.create(name='Other')
        self.page.k12_subject = other
        self.page.save_revision()
        other.delete()
        self.assertContains(self.client.get(self.page_edit_url), 'No K12 subject is saved on this page')


class K12SubjectBackfillTests(K12SubjectTestCase):
    def run_backfill(self):
        migration = importlib.import_module('pages.migrations.0213_backfill_k12_subject')
        migration.link_pages_to_subjects(apps, None)

    def make_unlinked(self, title):
        K12SubjectPage.objects.filter(pk=self.page.pk).update(title=title, draft_title=title, k12_subject=None)
        self.page.refresh_from_db()
        revision = self.page.save_revision(clean=False)
        del revision.content['k12_subject']
        revision.save()

    def test_links_the_page_and_its_draft_by_title(self):
        self.make_unlinked('Psychology')
        self.run_backfill()
        self.page.refresh_from_db()
        self.assertEqual(self.page.k12_subject, self.psychology)
        self.assertEqual(self.page.get_latest_revision_as_object().k12_subject, self.psychology)

    def test_leaves_a_title_with_no_match_blank(self):
        self.make_unlinked('Psychology.')
        self.run_backfill()
        self.page.refresh_from_db()
        self.assertIsNone(self.page.k12_subject)
        self.assertIsNone(self.page.get_latest_revision_as_object().k12_subject)


class K12SubjectTransferTests(K12SubjectTestCase):
    def test_import_reuses_the_subject_with_the_same_name(self):
        """The source environment has the same subject under a different ID."""
        source_id = self.psychology.pk + 1000
        page_data = PageSerializer(K12SubjectPage).serialize(self.page)
        page_data['fields']['k12_subject'] = source_id
        page_data['fields'].update(
            title='From source', slug='k12-from-source', translation_key=str(uuid.uuid4()))

        planner = ImportPlanner(root_page_source_pk=self.page.pk, destination_parent_id=self.k12.pk)
        planner.add_json(json.dumps({
            'ids_for_import': [['wagtailcore.page', self.page.pk]],
            'mappings': [
                ['wagtailcore.page', self.page.pk, '11111111-1111-1111-1111-111111111111'],
                ['snippets.k12subject', source_id, ['Psychology', 'en']],
                ['wagtailcore.locale', self.page.locale_id, ['en']],
            ],
            'objects': [page_data],
        }))
        planner.run()

        imported = K12SubjectPage.objects.get(title='From source')
        self.assertEqual(imported.k12_subject, self.psychology)
        self.assertEqual(K12Subject.objects.filter(name='Psychology').count(), 1)
