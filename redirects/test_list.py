import os
import subprocess
import sys
from datetime import datetime, timezone

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from wagtail.contrib.redirects.models import Redirect


class RedirectListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('admin', 'admin@example.com', 'pw')
        for path in ('/l/Bio', '/l/bio', '/l/chem', '/r/survey', '/old-page'):
            Redirect.add_redirect(path, 'https://example.com/', is_permanent=False)
        Redirect.objects.filter(old_path='/l/chem').update(
            created_at=datetime(2022, 7, 27, 12, tzinfo=timezone.utc)
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def paths(self, url_name='index', **params):
        response = self.client.get(reverse(f'wagtailredirects:{url_name}'), params)
        self.assertEqual(response.status_code, 200)
        return {r.old_path for r in response.context['redirects']}

    def test_filters_by_link_type(self):
        self.assertEqual(self.paths(prefix='/l/'), {'/l/Bio', '/l/bio', '/l/chem'})
        self.assertEqual(self.paths(prefix='/r/'), {'/r/survey'})
        self.assertEqual(self.paths(prefix='other'), {'/old-page'})

    def test_filters_by_created_date(self):
        self.assertEqual(
            self.paths(created_at_from='2022-07-27', created_at_to='2022-07-27'), {'/l/chem'}
        )

    def test_near_duplicates_differ_only_by_case(self):
        self.assertEqual(self.paths(case_variants='yes'), {'/l/Bio', '/l/bio'})

    def test_filters_combine_with_search_on_the_results_url(self):
        self.assertEqual(self.paths('index_results', q='bio', prefix='/l/'), {'/l/Bio', '/l/bio'})

    def test_site_and_type_are_in_the_export_but_not_the_list(self):
        url = reverse('wagtailredirects:index')
        columns = self.client.get(url).context['table'].columns
        self.assertEqual(
            list(columns), ['old_path', 'redirect_page', 'recent_clicks', 'created_at']
        )
        export = self.client.get(url, {'export': 'csv'})
        headings = b''.join(export.streaming_content).decode().splitlines()[0].split(',')
        self.assertIn('Site', headings)
        self.assertIn('Type', headings)

    def test_export_includes_created_date(self):
        response = self.client.get(
            reverse('wagtailredirects:index'), {'export': 'csv', 'prefix': '/r/'}
        )
        lines = b''.join(response.streaming_content).decode().splitlines()
        self.assertTrue(lines[0].endswith('Created'), lines[0])
        self.assertEqual(len(lines), 2)

    def test_wagtail_edit_page_still_resolves(self):
        redirect = Redirect.objects.get(old_path='/old-page')
        response = self.client.get(reverse('wagtailredirects:edit', args=[redirect.pk]))
        self.assertEqual(response.status_code, 200)

    def test_list_needs_redirect_permission(self):
        self.client.force_login(User.objects.create_user('nobody', password='pw'))
        response = self.client.get(reverse('wagtailredirects:index'))
        self.assertEqual(response.status_code, 302)


class WarmUpTests(SimpleTestCase):
    def test_wsgi_import_does_not_touch_the_database(self):
        # A new process, because this one has already loaded hooks and URLs.
        script = (
            'from django.db.backends.base.base import BaseDatabaseWrapper\n'
            'def refuse(self):\n'
            '    raise SystemExit("connected to the database")\n'
            'BaseDatabaseWrapper.connect = refuse\n'
            'import openstax.wsgi\n'
        )
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=120,
            env={**os.environ, 'DJANGO_SETTINGS_MODULE': 'openstax.settings.test'},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
