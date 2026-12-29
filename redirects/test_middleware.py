from django.test import TestCase
from wagtail.contrib.redirects.models import Redirect


class ShortLinkCacheTests(TestCase):
    def test_short_links_are_cached(self):
        Redirect.add_redirect('/l/perm', 'https://example.com/')
        Redirect.add_redirect('/r/temp', 'https://example.com/', is_permanent=False)
        for path, status in (('/l/perm', 301), ('/l/perm/', 301), ('/r/temp', 302)):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response['Location'], 'https://example.com/')
                self.assertEqual(
                    response['Cache-Control'], 'public, max-age=300, s-maxage=31536000'
                )
                self.assertNotIn('Set-Cookie', response)

    def test_nothing_else_is(self):
        Redirect.add_redirect('/old-page', 'https://example.com/')
        self.assertNotIn('Cache-Control', self.client.get('/old-page'))
        missing = self.client.get('/l/missing')
        self.assertEqual(missing.status_code, 404)
        self.assertNotIn('Cache-Control', missing)
