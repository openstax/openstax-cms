from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core.management import CommandError, call_command
from django.test import TestCase
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import GroupPagePermission, Page, PageViewRestriction, Site, Workflow, WorkflowPage

from news.models import NewsIndex, PressIndex, PressRelease
from pages.models import (
    FlexPage, Folder, GeneralPage, InstitutionalPartnership, K12MainPage, K12Subject, RootPage, TeamPage,
)
from pages.page_moves import MoveError, move_keeping_addresses
from snippets.models import K12Subject as SubjectSnippet


class GroupHomePagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='group-test-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.k12 = cls.add(cls.home, FlexPage, 'k12')
        cls.assignable = cls.add(cls.home, FlexPage, 'assignable')
        cls.portal = cls.add(cls.home, FlexPage, 'crosby-isd-portal')
        cls.draft_portal = cls.add(cls.home, FlexPage, 'elgin-schools-portal', live=False)
        cls.guide = cls.add(cls.home, FlexPage, 'openstax-assignable-instructor-lms-guides')
        cls.summit = cls.add(cls.home, GeneralPage, 'one-summit')
        cls.summit_faqs = cls.add(cls.summit, GeneralPage, 'one-summit-faqs')
        cls.about = cls.add(cls.home, FlexPage, 'about')

    @staticmethod
    def add(parent, model, slug, **kwargs):
        return parent.add_child(instance=model(title=slug, slug=slug, body=[], **kwargs))

    def run_command(self, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('group_home_pages', *args, stdout=out, skip_checks=False)
        return out.getvalue()

    def slugs_under(self, slug):
        return list(Page.objects.get(slug=slug).get_children().values_list('slug', flat=True))

    def test_only_lists_the_moves_without_commit(self):
        self.add(self.home, FlexPage, 'spare-draft', live=False)
        output = self.run_command()
        self.assertIn('7 to move', output)
        self.assertIn('District portals (new folder, goes in k12)', output)
        self.assertIn('Older pages (new folder, goes in Archive)', output)
        self.assertIn('elgin-schools-portal (not live)', output)
        self.assertIn('left under Home:\n  /spare-draft', output)
        self.assertEqual(self.slugs_under('k12'), [])
        self.assertFalse(Page.objects.filter(slug='older-pages').exists())

    def test_moves_pages_and_keeps_addresses(self):
        pages = [self.portal, self.guide, self.summit, self.summit_faqs, self.about, self.k12, self.assignable]
        before = [page.get_url_parts()[2] for page in pages]

        self.assertIn('Moved 7', self.run_command('--commit'))

        self.assertEqual(self.slugs_under('k12'), ['district-portals'])
        self.assertEqual(self.slugs_under('district-portals'), ['crosby-isd-portal', 'elgin-schools-portal'])
        self.assertEqual(self.slugs_under('assignable'), [self.guide.slug])
        self.assertEqual(self.slugs_under('older-pages'), ['one-summit'])
        self.assertEqual(self.slugs_under('one-summit'), ['one-summit-faqs'])
        self.assertEqual(self.slugs_under(self.home.slug), ['teach-pages', 'about-pages', 'archive-pages'])
        self.assertEqual(self.slugs_under('teach-pages'), ['k12', 'assignable'])
        self.assertEqual(self.slugs_under('archive-pages'), ['older-pages'])
        self.assertEqual([type(p).objects.get(pk=p.pk).get_url_parts()[2] for p in pages], before)
        self.assertFalse(Redirect.objects.exists())

    def test_pages_of_every_kind_keep_their_address(self):
        partners = self.home.add_child(instance=InstitutionalPartnership(
            title='Apply', slug='institutional-partnership', heading_year='2026', heading='Apply', quote='Q',
            quote_author='A'))
        team = self.home.add_child(instance=TeamPage(title='Team', slug='team', header='Team', subheader='People'))
        blog = self.home.add_child(instance=NewsIndex(title='Blog', slug='openstax-news'))
        pages = [partners, team, blog]
        before = [page.get_url_parts()[2] for page in pages]
        self.assertEqual(before, ['/institutional-partnership-application', '/team/', '/blog'])
        crawler = {'user-agent': 'Googlebot/2.1'}
        snapshot = self.client.get('/team/', headers=crawler)

        self.run_command('--commit')

        self.assertEqual(self.slugs_under('about-pages'), ['about', 'team'])
        self.assertIn('openstax-news', self.slugs_under('teach-pages'))
        self.assertEqual([type(p).objects.get(pk=p.pk).get_url_parts()[2] for p in pages], before)
        response = self.client.get('/team/', headers=crawler)
        self.assertEqual((response.status_code, response.content), (200, snapshot.content))

    def test_archives_retired_page_types_and_old_k12_subjects(self):
        old_k12 = self.home.add_child(instance=K12MainPage(title='K12 - old', slug='k12-old'))
        algebra, biology = (parent.add_child(instance=K12Subject(
            title=slug, slug=slug, k12_subject=SubjectSnippet.objects.create(name=slug), books_heading='Books',
            books_short_desc='Books', adoption_link='https://example.com',
        )) for parent, slug in ((self.k12, 'k12-algebra'), (old_k12, 'k12-biology')))
        self.run_command('--commit')
        self.assertEqual(self.slugs_under('archive-pages'), ['k12-old', 'older-pages', 'old-k12-subjects'])
        self.assertCountEqual(self.slugs_under('old-k12-subjects'), ['k12-algebra', 'k12-biology'])
        self.assertEqual(K12Subject.objects.get(pk=algebra.pk).get_url_parts()[2], '/k12/algebra')

        out = StringIO()
        call_command('move_k12_subject_pages', '--commit', stdout=out)
        self.assertIn('Moved 0', out.getvalue())
        self.assertIn('Moved 0', self.run_command('--commit'))
        self.assertEqual(K12Subject.objects.get(pk=biology.pk).get_parent().slug, 'old-k12-subjects')

    def test_crawlers_still_get_press_releases_of_an_archived_index(self):
        press = self.home.add_child(instance=PressIndex(title='Press', slug='press', live=False))
        release = press.add_child(instance=PressRelease(
            title='News', slug='some-news', date='2026-01-01', heading='News', author='A', excerpt='E', body=[]))
        draft = press.add_child(instance=PressRelease(
            title='Draft', slug='draft-news', date='2026-01-01', heading='D', author='A', excerpt='E', body=[],
            live=False))
        crawler = {'user-agent': 'Googlebot/2.1'}
        before = self.client.get(f'/press/{release.slug}/', headers=crawler)
        self.run_command('--commit')
        self.assertEqual(self.slugs_under('archive-pages')[0], 'press')
        after = self.client.get(f'/press/{release.slug}/', headers=crawler)
        self.assertEqual((before.status_code, after.status_code), (200, 200))
        self.assertEqual(after.content, before.content)
        self.assertEqual(self.client.get(f'/press/{draft.slug}/', headers=crawler).status_code, 404)

    def test_moves_nothing_when_a_page_would_lose_or_gain_a_restriction(self):
        private = self.home.add_child(instance=FlexPage(title='Private', slug='private', layout=[], body=[]))
        page = self.add(private, FlexPage, 'inside')
        PageViewRestriction.objects.create(page=private, restriction_type=PageViewRestriction.LOGIN)
        for moved, parent in ((page, self.home), (self.about, private)):
            old_parent = moved.get_parent().pk
            with self.assertRaisesMessage(MoveError, 'would change who can view it'):
                move_keeping_addresses(moved, parent)
            self.assertEqual(Page.objects.get(pk=moved.pk).get_parent().pk, old_parent)
        move_keeping_addresses(private, self.k12)
        self.assertEqual(Page.objects.get(pk=private.pk).get_parent().pk, self.k12.pk)

    def test_moves_a_folder_that_belongs_in_another(self):
        older = self.home.add_child(instance=Folder(title='Older pages', slug='older-pages'))
        cnx = self.add(older, GeneralPage, 'cnx-404')
        self.assertIn('Older pages (goes in Archive)', self.run_command())
        self.run_command('--commit')
        self.assertEqual(Folder.objects.get(pk=older.pk).get_parent().slug, 'archive-pages')
        self.assertEqual(self.slugs_under('older-pages'), ['cnx-404', 'one-summit'])
        self.assertEqual(GeneralPage.objects.get(pk=cnx.pk).get_url_parts()[2], '/cnx-404')
        self.assertIn('Moved 0', self.run_command('--commit'))

    def test_leaves_a_page_where_an_editor_put_it(self):
        self.about.move(self.k12, pos='last-child')
        self.run_command('--commit')
        self.assertIn('about', self.slugs_under('k12'))

    def test_live_pages_stay_public_inside_an_unpublished_folder(self):
        self.run_command('--commit')
        folder = Page.objects.get(slug='district-portals')
        self.assertFalse(folder.live)
        self.assertIsNotNone(folder.latest_revision)
        self.assertEqual(self.client.get(f'/apps/cms/api/v2/pages/{folder.pk}/').status_code, 404)
        self.assertEqual(self.client.get(f'/apps/cms/api/v2/pages/{self.portal.pk}/').status_code, 200)

    def test_crawlers_get_the_same_pages_before_and_after(self):
        crawler = {'user-agent': 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'}
        paths = ['/crosby-isd-portal/', '/openstax-assignable-instructor-lms-guides/', '/one-summit/']
        before = [self.client.get(path, headers=crawler) for path in paths]
        self.run_command('--commit')
        for path, old in zip(paths, before):
            new = self.client.get(path, headers=crawler)
            self.assertEqual((old.status_code, new.status_code), (200, 200), path)
            self.assertEqual(new.content, old.content, path)
        for path in ('/elgin-schools-portal/', '/district-portals/'):
            self.assertEqual(self.client.get(path, headers=crawler).status_code, 404, path)

    def test_crawlers_cannot_read_a_private_page_in_a_folder(self):
        self.run_command('--commit')
        PageViewRestriction.objects.create(
            page=Page.objects.get(pk=self.portal.pk), restriction_type=PageViewRestriction.LOGIN)
        response = self.client.get('/crosby-isd-portal/', headers={'user-agent': 'Googlebot/2.1'})
        self.assertEqual(response.status_code, 404)

    def test_can_run_again_and_reuses_folders(self):
        self.run_command('--commit')
        self.assertIn('Moved 0', self.run_command('--commit'))
        self.add(Page.objects.get(pk=self.home.pk), FlexPage, 'pasadena-isd-portal')
        self.assertIn('Moved 1', self.run_command('--commit'))
        self.assertEqual(len(self.slugs_under('district-portals')), 3)

    def test_replaces_draft_pages_used_as_folders(self):
        texas = self.add(self.k12, FlexPage, 'texas-pages', live=False, has_unpublished_changes=True)
        texes = self.add(texas, FlexPage, 'texes-core-math')
        older = self.add(self.home, GeneralPage, 'older-pages', live=False, has_unpublished_changes=True)
        cnx = self.add(older, GeneralPage, 'cnx-404')

        self.assertIn('2 to replace with folders', self.run_command())
        self.assertFalse(Folder.objects.exists())
        self.assertIn('replaced 2 with folders', self.run_command('--commit'))

        self.assertFalse(Page.objects.filter(pk__in=[texas.pk, older.pk]).exists())
        self.assertEqual(Folder.objects.get(slug='texas-pages').get_parent().pk, self.k12.pk)
        self.assertEqual(self.slugs_under('texas-pages'), ['texes-core-math'])
        self.assertEqual(self.slugs_under('older-pages'), ['cnx-404', 'one-summit'])
        for page in (texes, cnx):
            page = type(page).objects.get(pk=page.pk)
            self.assertTrue(page.live)
            self.assertEqual(page.get_url_parts()[2], f'/{page.slug}')
        self.assertIn('Moved 0, replaced 0', self.run_command('--commit'))

    def test_leaves_a_page_with_content_or_a_restriction_alone(self):
        older = self.add(self.home, GeneralPage, 'older-pages', live=False)
        PageViewRestriction.objects.create(page=older, restriction_type=PageViewRestriction.LOGIN)
        with self.assertRaisesMessage(CommandError, 'another kind of page uses the slug older-pages'):
            self.run_command('--commit')
        older.view_restrictions.all().delete()
        GeneralPage.objects.filter(pk=older.pk).update(body=[('heading', 'Text')])
        with self.assertRaisesMessage(CommandError, 'another kind of page uses the slug older-pages'):
            self.run_command('--commit')

    def test_leaves_a_page_with_content_in_its_latest_draft_alone(self):
        for field, value in (('body', [('html', '<p>Text</p>')]), ('layout', [('landing', {'nav_links': []})])):
            with self.subTest(field):
                texas = self.add(self.k12, FlexPage, 'texas-pages', live=False)
                self.add(self.home, FlexPage, 'texes-core-math')
                setattr(texas, field, value)
                texas.save_revision()
                self.assertFalse(getattr(FlexPage.objects.get(pk=texas.pk), field))
                with self.assertRaisesMessage(CommandError, 'another kind of page uses the slug texas-pages'):
                    self.run_command('--commit')
                Page.objects.get(slug='texas-pages').delete()
                Page.objects.get(slug='texes-core-math').delete()
                self.k12.refresh_from_db()
                self.home.refresh_from_db()

    def test_folder_keeps_the_permissions_and_workflow_of_the_page_it_replaces(self):
        older = self.add(self.home, GeneralPage, 'older-pages', live=False)
        permission = GroupPagePermission.objects.create(
            group=Group.objects.create(name='Archivists'), page=older,
            permission=Permission.objects.get(content_type__app_label='wagtailcore', codename='change_page'))
        workflow = Workflow.objects.create(name='Archive review')
        WorkflowPage.objects.create(workflow=workflow, page=older)
        self.run_command('--commit')
        folder = Folder.objects.get(slug='older-pages')
        permission.refresh_from_db()
        self.assertEqual(permission.page_id, folder.pk)
        self.assertEqual(WorkflowPage.objects.get(workflow=workflow).page_id, folder.pk)

    def test_replaces_nothing_when_a_page_inside_cannot_go_in_a_folder(self):
        texas = self.add(self.k12, FlexPage, 'texas-pages', live=False)
        self.add(texas, RootPage, 'algebra')
        with self.assertRaisesMessage(CommandError, "algebra can't go in a folder"):
            self.run_command('--commit')
        self.assertTrue(FlexPage.objects.filter(pk=texas.pk).exists())

    def test_moves_nothing_when_a_parent_is_missing(self):
        self.assignable.delete()
        with self.assertRaisesMessage(CommandError, 'no page with the slug assignable'):
            self.run_command('--commit')
        self.assertEqual(self.slugs_under('k12'), [])

    def test_moves_nothing_when_a_page_is_the_wrong_type(self):
        self.home.add_child(instance=GeneralPage(title='AI', slug='student-ai', body=[]))
        self.add(self.home, FlexPage, 'student-hub')
        with self.assertRaisesMessage(CommandError, 'student-ai is a'):
            self.run_command('--commit')
        self.assertEqual(self.slugs_under('k12'), [])

    def test_moves_nothing_when_an_address_would_change(self):
        def tree_address(page, *args, **kwargs):
            return Page.get_url_parts(page, *args, **kwargs)

        with mock.patch.object(GeneralPage, 'get_url_parts', tree_address):
            with self.assertRaisesMessage(CommandError, 'would change the address'):
                self.run_command('--commit')
        self.assertEqual(self.slugs_under('k12'), [])
        self.assertFalse(Page.objects.filter(slug='older-pages').exists())

    def test_a_move_to_another_site_counts_as_an_address_change(self):
        root = Page.objects.get(title='Root')
        other_home = self.add(root, RootPage, 'other-home')
        Site.objects.create(hostname='other.example.com', root_page=other_home)
        Site.clear_site_root_paths_cache()
        with self.assertRaisesMessage(MoveError, 'would change the address'):
            move_keeping_addresses(self.about, other_home)
        self.assertEqual(Page.objects.get(pk=self.about.pk).get_parent().pk, self.home.pk)
