from http import cookies

from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from wagtail.models import Page, Site
from wagtail.test.utils import WagtailTestUtils

from books.models import BookIndex
from pages.models import FlexPage, RootPage
from pages.templatetags.pages_tags import page_address


class AdminPages(TestCase, WagtailTestUtils):

    def setUp(self):
        self.client = Client()

    @property
    def target(self):
        def test_redirect(path):
            response = self.client.get(path)
            self.assertIn(response.status_code, (301, 302))
            return response

        return test_redirect

    def test_admin_link(self):
        self.target('/admin/')

    def test_slashless_admin_link(self):
        self.target('/admin')

    def test_images_link(self):
        self.target('/admin/images/')

    def test_pages_link(self):
        self.target('/admin/pages/')

    def test_documents_link(self):
        self.target('/admin/documents/')

    def test_snippets_link(self):
        self.target('/admin/snippets/')

    def test_users_link(self):
        self.target('/admin/users/')

    def test_groups_link(self):
        self.target('/admin/groups/')

    # A lazy test of our search field without parsing html
    def test_admin_search(self):
        response = self.client.get('/admin/pages/search/?q=openstax')
        self.assertEqual(response.status_code, 302)


class PageListingAddressTests(WagtailTestUtils, TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='listing-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.impact = cls.home.add_child(instance=FlexPage(title='Impact', slug='impact', layout=[], body=[]))
        cls.impact.add_child(instance=FlexPage(title='EOY', slug='eoy-2026', layout=[], body=[], live=False))

    def setUp(self):
        self.login()

    def addresses(self, url):
        soup = self.get_soup(self.client.get(url).content)
        return [
            address.get_text(strip=True)
            for address in soup.select('[data-listing-page-title] > .w-text-text-meta')
        ]

    def test_listing_shows_the_address_visitors_use(self):
        explore = 'wagtailadmin_explore'
        self.assertIn('/', self.addresses(reverse(explore, args=[self.home.get_parent().pk])))
        self.assertEqual(self.addresses(reverse(explore, args=[self.home.pk])), ['/impact'])
        self.assertEqual(self.addresses(reverse(explore, args=[self.impact.pk])), ['/eoy-2026'])

    def test_page_with_no_address_shows_none(self):
        self.home.add_child(instance=BookIndex(
            title='Books', slug='subjects', page_description='d',
            dev_standard_1_description='d', dev_standard_2_description='d',
            dev_standard_3_description='d', dev_standard_4_description='d'))
        self.assertEqual(self.addresses(reverse('wagtailadmin_explore', args=[self.home.pk])), ['/impact'])

    def test_address_adds_no_query_per_page(self):
        context = {'request': RequestFactory().get('/')}
        page_address(context, self.home)
        with self.assertNumQueries(0):
            self.assertEqual(page_address(context, self.impact), '/impact')
