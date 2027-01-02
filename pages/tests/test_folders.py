from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Page, PageViewRestriction, Site
from wagtail.test.utils import WagtailTestUtils

from news.models import NewsIndex
from pages.models import FlexPage, Folder, GeneralPage, K12Subject, RootPage, TeamPage


class FolderTests(WagtailTestUtils, TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='folder-test-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.folder = cls.home.add_child(instance=Folder(title='Older pages', slug='older', live=False))
        cls.inside = cls.folder.add_child(instance=GeneralPage(title='CNX', slug='cnx-404', body=[]))
        cls.empty = cls.home.add_child(instance=Folder(title='Spare', slug='spare', live=False))
        cls.parent = cls.home.add_child(instance=FlexPage(title='K12', slug='k12', layout=[], body=[]))
        cls.parent.add_child(instance=FlexPage(title='Portal', slug='portal', layout=[], body=[]))

    def setUp(self):
        self.login()

    def rows(self):
        soup = self.get_soup(self.client.get(reverse('wagtailadmin_explore', args=[self.home.pk])).content)
        return {
            row.select_one('[id^=page_][id$=_title]').get_text(strip=True): row
            for row in soup.select('tr:has([data-listing-page-title])')
            if row.select_one('td[data-listing-page-title]')
        }

    def test_listing_sets_folders_apart_from_pages(self):
        rows = self.rows()
        note = 'td[data-listing-page-title] > .w-text-text-meta'
        self.assertEqual(rows['Older pages'].select_one(note).get_text(strip=True), 'Holds 1 page')
        self.assertEqual(rows['Spare'].select_one(note).get_text(strip=True), 'Empty')
        self.assertEqual(rows['K12'].select_one(note).get_text(strip=True), '/k12')
        icon = '[id$=_title] .icon-folder'
        self.assertEqual({title for title, row in rows.items() if row.select_one(icon)}, {'Older pages', 'Spare'})
        self.assertIn('folder', rows['Older pages'].select_one('.w-status').get_text())
        self.assertNotIn('draft', rows['Older pages'].get_text().lower())

    def test_opening_a_folder_explains_it(self):
        for page, is_folder in ((self.folder, True), (self.parent, False)):
            response = self.client.get(reverse('wagtailadmin_explore', args=[page.pk]))
            self.assertEqual('This is a folder' in response.content.decode(), is_folder)
            self.assertNotContains(response, 'There is no site')
        root = self.client.get(reverse('wagtailadmin_explore', args=[self.home.get_parent().pk]))
        self.assertContains(root, 'The root level is where')

    def test_pages_inside_keep_their_address(self):
        self.assertEqual(self.inside.get_url_parts()[2], '/cnx-404')
        self.assertIsNone(self.folder.get_url_parts())

    def test_website_can_load_the_body_of_a_page_inside(self):
        url = '/apps/cms/api/spike/cnx-404/'
        self.client.logout()
        self.inside.body = [('paragraph', '<p>CNX has been retired</p>')]
        self.inside.save_revision().publish()
        self.assertContains(self.client.get(url, {'format': 'json'}), 'CNX has been retired')
        self.assertEqual(self.client.get('/apps/cms/api/spike/older/').status_code, 404)
        self.assertEqual(self.client.get('/apps/cms/api/spike/no-such-page/').status_code, 404)

        restriction = PageViewRestriction.objects.create(page=self.inside, restriction_type='login')
        self.assertEqual(self.client.get(url).status_code, 404)
        restriction.delete()

        self.inside.unpublish()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_page_body_comes_from_the_site_that_was_asked(self):
        home = self.home.get_parent().add_child(instance=RootPage(title='Other', slug='other-home'))
        Site.objects.create(hostname='other.example.com', root_page=home)
        folder = home.add_child(instance=Folder(title='Older pages', slug='older'))
        folder.add_child(instance=GeneralPage(
            title='Other CNX', slug='cnx-404', body=[('paragraph', '<p>From the other site</p>')]))
        url = '/apps/cms/api/spike/cnx-404/'
        with self.settings(ALLOWED_HOSTS=['*']):
            self.assertContains(self.client.get(url, headers={'host': 'other.example.com'}), 'From the other site')
            self.assertNotContains(self.client.get(url), 'From the other site')

    def test_every_type_a_folder_takes_has_an_address_that_ignores_the_tree(self):
        def address(model, parent):
            page = model(title='Page', slug='k12-page-books')
            page.set_url_path(parent)
            return page.get_url_parts()

        allowed = [model for model in Folder.allowed_subpage_models() if model.is_creatable]
        for model in (FlexPage, GeneralPage, K12Subject, NewsIndex, TeamPage):
            self.assertIn(model, allowed)
        for model in allowed:
            with self.subTest(model.__name__):
                self.assertEqual(address(model, self.folder), address(model, self.home))

    def test_folder_with_pages_cannot_be_deleted(self):
        for url in (
            reverse('wagtailadmin_pages:delete', args=[self.folder.pk]),
            reverse('wagtail_bulk_action', args=['wagtailcore', 'page', 'delete']) + f'?id={self.folder.pk}&id={self.empty.pk}',
        ):
            with self.subTest(url):
                response = self.client.post(url)
                self.assertRedirects(response, reverse('wagtailadmin_explore', args=[self.folder.pk]))
                self.assertIn('still has pages in it', str(list(get_messages(response.wsgi_request))[-1]))
        self.assertEqual(Folder.objects.count(), 2)
        self.assertTrue(Page.objects.filter(pk=self.inside.pk).exists())

    def test_empty_folder_and_ordinary_parent_can_be_deleted(self):
        for page in (self.empty, self.parent):
            self.client.post(reverse('wagtailadmin_pages:delete', args=[page.pk]))
            self.assertFalse(Page.objects.filter(pk=page.pk).exists())

    def test_folder_can_be_added_and_edited_but_not_published(self):
        add = reverse('wagtailadmin_pages:add', args=['pages', 'folder', self.home.pk])
        edit = reverse('wagtailadmin_pages:edit', args=[self.folder.pk])
        for url in (add, edit):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'name="action-publish"')
        self.client.post(add, {'title': 'Policies', 'slug': 'policies'})
        self.assertFalse(Folder.objects.get(slug='policies').live)
        self.client.post(add, {'title': 'Forced', 'slug': 'forced', 'action-publish': 'action-publish'})
        self.assertFalse(Folder.objects.filter(live=True).exists())
        self.client.post(edit, {'title': 'Old', 'slug': 'older', 'action-publish': 'action-publish'})
        self.assertFalse(Folder.objects.get(pk=self.folder.pk).live)

    def test_ordinary_page_can_still_be_published(self):
        for url in (
            reverse('wagtailadmin_pages:add', args=['pages', 'flexpage', self.home.pk]),
            reverse('wagtailadmin_pages:edit', args=[self.parent.pk]),
        ):
            self.assertContains(self.client.get(url), 'action-publish')

    def test_page_can_be_added_in_a_folder(self):
        url = reverse('wagtailadmin_pages:add', args=['pages', 'flexpage', self.folder.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
