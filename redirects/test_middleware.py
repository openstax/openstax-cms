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


class ShortLinkUtmTests(TestCase):
    def assertDestination(self, target, query, location):
        Redirect.objects.all().delete()
        Redirect.add_redirect('/r/link', target)
        self.assertEqual(self.client.get('/r/link' + query)['Location'], location)

    def test_tags_reach_openstax_pages(self):
        tags = '?utm_source=email&utm_campaign=spring%202027'
        carried = 'utm_source=email&utm_campaign=spring+2027'
        for target, location in (
            ('https://openstax.org/k12', f'https://openstax.org/k12?{carried}'),
            ('/k12', f'/k12?{carried}'),
            ('https://openstax.org/k12?a=1#top', f'https://openstax.org/k12?a=1&{carried}#top'),
        ):
            with self.subTest(target=target):
                self.assertDestination(target, tags, location)

    def test_tags_in_the_destination_win(self):
        self.assertDestination(
            'https://openstax.org/k12?utm_source=flyer', '?utm_source=email&utm_medium=qr',
            'https://openstax.org/k12?utm_source=flyer&utm_medium=qr',
        )

    def test_only_utm_tags_and_only_our_pages(self):
        for target, query in (
            ('https://openstax.org/k12', '?email=a@example.com'),
            ('https://www.youtube.com/watch?v=1', '?utm_source=email'),
            ('https://openstax.org.example.com/', '?utm_source=email'),
        ):
            with self.subTest(target=target):
                self.assertDestination(target, query, target)
