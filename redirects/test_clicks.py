import tempfile
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Site

from .models import ShortLinkClicks

BROWSER = 'Mozilla/5.0 (Windows NT 10.0) Chrome/143.0 Safari/537.36'


class CountClicksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.temporary = Redirect.add_redirect('/l/temp', 'https://example.com/', is_permanent=False)
        cls.permanent = Redirect.add_redirect('/r/perm', 'https://example.com/')

    def visit(self, path, agent=BROWSER, method='get'):
        return getattr(self.client, method)(path, headers={'User-Agent': agent})

    def counts(self):
        return {(c.redirect.old_path, c.date): c.count for c in ShortLinkClicks.objects.all()}

    def test_each_visit_counts_once(self):
        today = timezone.localdate()
        for path in ('/l/temp', '/l/temp/', '/l/temp?utm_source=email', '/r/perm', '/r/perm/'):
            self.assertIn(self.visit(path).status_code, (301, 302))
        self.assertEqual(self.counts(), {('/l/temp', today): 3, ('/r/perm', today): 2})

    def test_counts_the_redirect_that_was_followed(self):
        today = timezone.localdate()
        Redirect.add_redirect('/l/hash', 'https://example.com/plain')
        Redirect.objects.create(old_path='/l/hash%23tag', redirect_link='https://example.com/tag')
        Redirect.add_redirect('/l/temp?v=2', 'https://example.com/v2')
        self.assertEqual(self.visit('/l/hash%23tag')['Location'], 'https://example.com/tag')
        self.assertEqual(self.visit('/l/temp?v=2')['Location'], 'https://example.com/v2')
        self.assertEqual(self.counts(), {('/l/hash%23tag', today): 1, ('/l/temp?v=2', today): 1})

    def test_bots_and_head_requests_do_not_count(self):
        for agent in ('Googlebot/2.1', 'curl/8.7', 'Slackbot-LinkExpanding 1.0', ''):
            self.visit('/l/temp', agent=agent)
        self.visit('/l/temp', method='head')
        self.assertEqual(self.counts(), {})

    def test_other_redirects_do_not_count(self):
        Redirect.add_redirect('/old-page', 'https://example.com/')
        self.visit('/old-page')
        self.visit('/l/missing')
        self.assertEqual(self.counts(), {})

    def test_a_failed_count_does_not_break_the_link(self):
        with patch('redirects.clicks.add_click', side_effect=DatabaseError):
            with self.assertLogs('redirects.clicks', 'ERROR'):
                response = self.visit('/l/temp')
        self.assertEqual(response['Location'], 'https://example.com/')

    def test_first_click_counted_by_two_workers_at_once(self):
        today = timezone.localdate()
        ShortLinkClicks.objects.create(redirect=self.temporary, date=today, count=1)
        real_update, calls = ShortLinkClicks.objects.none().__class__.update, []

        def update_misses_once(queryset, **kwargs):
            calls.append(1)
            return 0 if len(calls) == 1 else real_update(queryset, **kwargs)

        with patch('django.db.models.query.QuerySet.update', update_misses_once):
            self.visit('/l/temp')
        self.assertEqual(self.counts(), {('/l/temp', today): 2})


class ClickListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('admin', 'admin@example.com', 'pw')
        today = timezone.localdate()
        links = {
            path: Redirect.add_redirect(path, 'https://example.com/')
            for path in ('/l/busy', '/l/stale', '/r/unused', '/old-page')
        }
        for path, days_ago, count in (
            ('/l/busy', 0, 5), ('/l/busy', 89, 7), ('/l/busy', 90, 100), ('/l/stale', 90, 9),
            ('/r/unused', 1, 0),
        ):
            ShortLinkClicks.objects.create(
                redirect=links[path], date=today - timedelta(days=days_ago), count=count
            )

    def setUp(self):
        self.client.force_login(self.admin)

    def listing(self, **params):
        response = self.client.get(reverse('wagtailredirects:index'), params)
        self.assertEqual(response.status_code, 200)
        return response

    def test_shows_90_days_of_clicks_and_sorts_by_them(self):
        redirects = list(self.listing(ordering='-recent_clicks').context['redirects'])
        self.assertEqual(redirects[0].old_path, '/l/busy')
        self.assertEqual(
            {r.old_path: r.recent_clicks for r in redirects},
            {'/l/busy': 12, '/l/stale': 0, '/r/unused': 0, '/old-page': 0},
        )

    def test_filters_unused_short_links(self):
        self.assertEqual(
            {r.old_path for r in self.listing(clicks='none').context['redirects']},
            {'/l/stale', '/r/unused'},
        )

    def test_export_has_clicks(self):
        response = self.listing(export='csv', q='busy')
        lines = b''.join(response.streaming_content).decode().splitlines()
        self.assertIn('"Clicks, last 90 days"', lines[0])
        self.assertIn(',12,', lines[1])

    def test_export_does_not_show_uncounted_redirects_as_unused(self):
        response = self.listing(export='csv', q='old-page')
        lines = b''.join(response.streaming_content).decode().splitlines()
        self.assertIn(',-,', lines[1])


class ImportClicksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.link = Redirect.add_redirect('/l/szkół', 'https://example.com/')
        cls.other = Redirect.add_redirect('/l/bio', 'https://example.com/')

    def run_import(self, text, *args):
        out = StringIO()
        with tempfile.NamedTemporaryFile('w', suffix='.csv', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            call_command('import_short_link_clicks', f.name, *args, stdout=out)
        return out.getvalue()

    CSV = (
        'path,date,clicks\n/l/szk%C3%B3%C5%82,2026-12-01,2\n/l/szkół/,2026-12-01,3\n'
        '/l/bio,2026-12-01,4\n/l/gone,2026-12-01,9\n'
    )

    def test_dry_run_writes_nothing(self):
        out = self.run_import(self.CSV)
        self.assertIn('9 clicks on 2 links, 2 rows. Skipped 9 clicks on 1 addresses', out)
        self.assertFalse(ShortLinkClicks.objects.exists())

    def test_commit_keeps_existing_counts_and_can_run_again(self):
        ShortLinkClicks.objects.create(redirect=self.other, date='2026-12-01', count=50)
        self.assertIn('Added 1 rows. 1 days already', self.run_import(self.CSV, '--commit'))
        self.assertIn('Added 0 rows. 2 days already', self.run_import(self.CSV, '--commit'))
        self.assertEqual(
            dict(ShortLinkClicks.objects.values_list('redirect__old_path', 'count')),
            {'/l/szkół': 5, '/l/bio': 50},
        )

    def test_address_shared_by_two_sites_is_skipped(self):
        home = Site.objects.get(is_default_site=True).root_page
        site = Site.objects.create(hostname='other.example.com', root_page=home)
        Redirect.add_redirect('/l/bio', 'https://example.com/', site=site)
        out = self.run_import(self.CSV, '--commit')
        self.assertIn('Skipped 4 clicks on addresses that more than one site redirects: /l/bio', out)
        self.assertEqual([c.redirect for c in ShortLinkClicks.objects.all()], [self.link])

    def test_wrong_columns(self):
        with self.assertRaises(CommandError):
            self.run_import('a,b\n1,2\n')
