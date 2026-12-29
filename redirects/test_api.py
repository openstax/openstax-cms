from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Page, Site

from pages.models import GeneralPage

INVALIDATE = 'redirects.signals.request_page_invalidation'


class RedirectLookupTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.home = Site.objects.get(is_default_site=True).root_page
        cls.page = cls.home.add_child(instance=GeneralPage(title='Moved', slug='old-page', body=[]))

    def setUp(self):
        # Renames only create redirects for cached sites, and another test's
        # sites can still be in the cache.
        Site.clear_site_root_paths_cache()

    def lookup(self, path):
        return self.client.get(reverse('redirect_lookup'), {'path': path})

    def assertMovedTo(self, path, location):
        response = self.lookup(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'location': location})

    def rename(self, slug):
        # Wagtail creates the redirect on commit
        with self.captureOnCommitCallbacks(execute=True):
            self.page.slug = slug
            self.page.save_revision().publish()
        self.page = GeneralPage.objects.get(pk=self.page.pk)

    def test_renamed_page(self):
        self.rename('new-page')
        self.assertMovedTo('/old-page', self.page.url)
        self.assertMovedTo('/old-page/', self.page.url)
        self.assertTrue(self.page.url.endswith('/new-page'))

    def test_page_renamed_twice_goes_straight_to_the_current_address(self):
        self.rename('second')
        self.rename('third')
        self.assertMovedTo('/old-page', self.page.url)

    def test_redirect_to_a_url(self):
        Redirect.add_redirect('/survey', 'https://example.com/form')
        self.assertMovedTo('/survey', 'https://example.com/form')

    def test_same_path_on_another_site_is_not_a_loop(self):
        Redirect.add_redirect('/survey', 'https://example.com/survey')
        self.assertMovedTo('/survey', 'https://example.com/survey')

    def test_non_ascii_path(self):
        Redirect.add_redirect('/szkół', 'https://example.com/')
        self.assertMovedTo('/szkół', 'https://example.com/')
        self.assertMovedTo('/szk%C3%B3%C5%82', 'https://example.com/')

    def test_no_answer(self):
        Redirect.add_redirect('/loop', '/loop/')
        Redirect.add_redirect('/full-loop', 'http://testserver/full-loop')
        for path in ('/unknown', '/loop', '/full-loop', '', 'survey', '/nul\0'):
            with self.subTest(path=path):
                self.assertEqual(self.lookup(path).status_code, 404)

    def test_unpublished_target(self):
        self.rename('new-page')
        Page.objects.get(pk=self.page.pk).specific.unpublish()
        self.assertEqual(self.lookup('/old-page').status_code, 404)

    def test_is_read_only(self):
        self.assertEqual(self.client.post(reverse('redirect_lookup')).status_code, 405)


class RedirectInvalidationTests(TestCase):
    def test_saving_and_deleting_clear_the_cache_after_commit(self):
        with patch(INVALIDATE) as invalidate:
            with self.captureOnCommitCallbacks(execute=True):
                redirect = Redirect.add_redirect('/a', 'https://example.com/')
                invalidate.assert_not_called()
            invalidate.assert_called_once_with()
            with self.captureOnCommitCallbacks(execute=True):
                redirect.delete()
            self.assertEqual(invalidate.call_count, 2)

    def test_unpublishing_a_page_clears_the_cache(self):
        home = Site.objects.get(is_default_site=True).root_page
        page = home.add_child(instance=GeneralPage(title='Target', slug='target', body=[]))
        with patch(INVALIDATE) as invalidate, self.captureOnCommitCallbacks(execute=True):
            page.unpublish()
        invalidate.assert_called_once_with()
