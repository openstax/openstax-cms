import csv
import io
from unittest import mock

import requests
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from oxauth.models import OpenStaxUserProfile

UUID_A = '11111111-1111-1111-1111-111111111111'
UUID_B = '22222222-2222-2222-2222-222222222222'


def account(uuid, roles=None, app='OpenStax CMS'):
    apps = [{'id': 1, 'name': app, 'roles': roles}] if roles is not None else []
    return {'uuid': uuid, 'applications': apps}


def response(items):
    r = mock.Mock()
    r.json.return_value = {'items': items}
    r.raise_for_status.return_value = None
    return r


class ReportTests(TestCase):
    def setUp(self):
        patcher = mock.patch('oxauth.management.commands.accounts_sso_report.get_token',
                             return_value={'access_token': 'tok'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.editors = Group.objects.get_or_create(name='Editors')[0]

    def user(self, username, email=None, groups=(), **kw):
        u = User.objects.create_user(username, email if email is not None else f'{username}@example.com', 'pw', **kw)
        for g in groups:
            u.groups.add(g)
        return u

    def run_report(self, by_email=None, **opts):
        by_email = by_email or {}

        def fake_get(url, params, headers, timeout):
            assert timeout == 10
            assert headers['Authorization'] == 'Bearer tok'
            assert 'access_token' not in params
            email = params['q'].split(':', 1)[1]
            result = by_email.get(email, [])
            if isinstance(result, Exception):
                raise result
            return response(result)

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch('oxauth.management.commands.accounts_sso_report.requests.get', side_effect=fake_get) as g:
            call_command('accounts_sso_report', stdout=out, stderr=err, **opts)
        rows = list(csv.DictReader(io.StringIO(out.getvalue())))
        return {r['username']: r for r in rows}, err.getvalue(), g

    def test_ready_and_columns(self):
        u = self.user('ann', groups=[self.editors], first_name='Ann', last_name='Lee')
        u.last_login = timezone.now()
        u.save()
        rows, err, _ = self.run_report({'ann@example.com': [account(UUID_A, ['editors'])]})
        r = rows['ann']
        self.assertEqual(r['status'], 'READY')
        self.assertEqual(r['full_name'], 'Ann Lee')
        self.assertEqual(r['cms_groups'], 'Editors')
        self.assertEqual(r['accounts_uuid'], UUID_A)
        self.assertEqual(r['accounts_cms_roles'], 'editors')
        self.assertEqual(r['suggested_roles'], 'Editors')
        self.assertEqual(r['missing_roles'], '')
        self.assertEqual(r['last_login'], timezone.now().date().isoformat())
        self.assertIn('READY: 1', err)

    def test_needs_roles_for_superuser(self):
        self.user('root', is_superuser=True, groups=[self.editors])
        rows, _, _ = self.run_report({'root@example.com': [account(UUID_A, ['Editors'])]})
        r = rows['root']
        self.assertEqual(r['status'], 'NEEDS_ROLES')
        self.assertEqual(r['suggested_roles'], 'admin;Editors')
        self.assertEqual(r['missing_roles'], 'admin')

    def test_staff_non_superuser_suggests_staff(self):
        self.user('stf', is_staff=True, groups=[self.editors])
        rows, _, _ = self.run_report({'stf@example.com': [account(UUID_A, ['Editors'])]})
        r = rows['stf']
        self.assertEqual(r['is_staff'], 'True')
        self.assertEqual(r['suggested_roles'], 'staff;Editors')
        self.assertEqual(r['missing_roles'], 'staff')
        self.assertEqual(r['status'], 'NEEDS_ROLES')

    def test_role_on_other_app_is_ignored(self):
        self.user('bob', groups=[self.editors])
        rows, _, _ = self.run_report({'bob@example.com': [account(UUID_A, ['Editors'], app='Other')]})
        self.assertEqual(rows['bob']['status'], 'NEEDS_ROLES')
        self.assertEqual(rows['bob']['accounts_cms_roles'], '')

    def test_no_account_multiple_and_no_email(self):
        self.user('none')
        self.user('dup')
        self.user('blank', email='')
        rows, _, _ = self.run_report({'dup@example.com': [account(UUID_A), account(UUID_B)]})
        self.assertEqual(rows['none']['status'], 'NO_ACCOUNT')
        self.assertEqual(rows['dup']['status'], 'MULTIPLE_ACCOUNTS')
        self.assertEqual(rows['blank']['status'], 'NO_EMAIL')

    def test_uuid_mismatch(self):
        u = self.user('mis')
        OpenStaxUserProfile.objects.create(user=u, openstax_accounts_id=1, openstax_accounts_uuid=UUID_A)
        rows, _, _ = self.run_report({'mis@example.com': [account(UUID_B, ['Editors'])]})
        self.assertEqual(rows['mis']['status'], 'UUID_MISMATCH')
        self.assertEqual(rows['mis']['linked_uuid'], UUID_A)

    def test_linked_uuid_matching_is_not_a_mismatch(self):
        u = self.user('same')
        OpenStaxUserProfile.objects.create(user=u, openstax_accounts_id=1, openstax_accounts_uuid=UUID_A)
        rows, _, _ = self.run_report({'same@example.com': [account(UUID_A, ['Editors'])]})
        self.assertEqual(rows['same']['status'], 'READY')

    def test_no_cms_roles_needs_roles_even_with_nothing_suggested(self):
        self.user('plain')
        rows, _, _ = self.run_report({'plain@example.com': [account(UUID_A, [])]})
        self.assertEqual(rows['plain']['suggested_roles'], '')
        self.assertEqual(rows['plain']['status'], 'NEEDS_ROLES')

    def test_email_compare_is_trimmed_and_lowercase_safe(self):
        self.user('caps', email='  Caps@Example.com ')
        rows, _, g = self.run_report({'Caps@example.com': [account(UUID_A, ['Editors'])]})
        self.assertEqual(rows['caps']['status'], 'READY')
        self.assertEqual(rows['caps']['email'], 'Caps@example.com')

    def test_lookup_failure_does_not_stop_run(self):
        self.user('bad')
        self.user('good')
        rows, err, _ = self.run_report({
            'bad@example.com': requests.ConnectionError('boom'),
            'good@example.com': [account(UUID_A, ['Editors'])],
        })
        self.assertEqual(rows['bad']['status'], 'LOOKUP_FAILED')
        self.assertEqual(rows['good']['status'], 'READY')
        self.assertIn('LOOKUP_FAILED: 1', err)

    def test_skip_lookup_makes_no_http_calls(self):
        self.user('ann', groups=[self.editors])
        rows, _, g = self.run_report(skip_lookup=True)
        g.assert_not_called()
        self.assertEqual(rows['ann']['status'], '')
        self.assertEqual(rows['ann']['cms_groups'], 'Editors')

    def test_inactive_excluded_unless_flag(self):
        self.user('gone', is_active=False)
        rows, _, _ = self.run_report(skip_lookup=True)
        self.assertNotIn('gone', rows)
        rows, _, _ = self.run_report(skip_lookup=True, include_inactive=True)
        self.assertIn('gone', rows)

    def test_order_last_login_desc_nulls_last(self):
        old = self.user('old')
        old.last_login = timezone.now() - timezone.timedelta(days=30)
        old.save()
        new = self.user('new')
        new.last_login = timezone.now()
        new.save()
        self.user('never')
        rows, _, _ = self.run_report(skip_lookup=True)
        self.assertEqual(list(rows), ['new', 'old', 'never'])

    def test_output_file(self):
        import os, tempfile
        self.user('ann')
        path = os.path.join(tempfile.mkdtemp(), 'r.csv')
        with mock.patch('oxauth.management.commands.accounts_sso_report.requests.get'):
            call_command('accounts_sso_report', skip_lookup=True, output=path, stderr=io.StringIO())
        with open(path) as f:
            self.assertEqual(next(csv.DictReader(f))['username'], 'ann')
