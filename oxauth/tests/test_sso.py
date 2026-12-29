import time
import uuid
from unittest import mock
from urllib.parse import parse_qs, urlparse

import jwe
import jwt
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import Group, Permission, User
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from oxauth import sso
from oxauth.models import OpenStaxUserProfile

ACCOUNTS = 'https://accounts.test'
COOKIE = 'oxa_test'
ENC_KEY = 'k' * 32


def make_response(status=200, data=None):
    resp = mock.Mock()
    resp.status_code = status
    resp.json.return_value = data
    return resp


def accounts_payload(account_uuid, roles=('Editors',), emails=(('jo@openstax.org', True),),
                     app='OpenStax CMS', first='Jo', last='Writer', account_id=7):
    return {
        'id': account_id, 'uuid': str(account_uuid), 'first_name': first, 'last_name': last,
        'applications': [{'id': 1, 'name': app, 'roles': list(roles)},
                         {'id': 2, 'name': 'Other', 'roles': ['admin']}],
        'contact_infos': [{'type': 'EmailAddress', 'value': e, 'is_verified': v} for e, v in emails],
    }


class SSOTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.private_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        cls.public_pem = key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        cls._override = override_settings(
            SIGNATURE_PUBLIC_KEY=cls.public_pem, ENCRYPTION_PRIVATE_KEY=ENC_KEY,
            SSO_COOKIE_NAME=COOKIE, ACCOUNTS_URL=ACCOUNTS, ACCOUNTS_SSO_LOGIN=True,
            ACCOUNTS_SSO_HELP_URL='https://help.test/sso', ACCOUNTS_ROLE_RECHECK_SECONDS=600,
            ALLOWED_HOSTS=['testserver'])
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        super().tearDownClass()

    def cookie_for(self, account_uuid):
        token = jwt.encode(
            {'sub': {'name': 'Jo', 'uuid': str(account_uuid), 'id': 7}, 'aud': 'OpenStax',
             'exp': int(time.time()) + 600},
            self.private_pem, algorithm='RS256')
        if isinstance(token, str):
            token = token.encode()
        return jwe.encrypt(token, ENC_KEY.encode()).decode()

    def set_cookie(self, value):
        self.client.cookies[COOKIE] = value

    def make_group(self, name):
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.add(Permission.objects.get(codename='access_admin'))
        return group

    def sign_in(self, account_uuid=None, **payload_kwargs):
        account_uuid = account_uuid or uuid.uuid4()
        self.set_cookie(self.cookie_for(account_uuid))
        payload = accounts_payload(account_uuid, **payload_kwargs)
        with mock.patch('oxauth.sso.requests.get', return_value=make_response(200, payload)):
            resp = self.client.get(reverse('oxauth_login'))
        return account_uuid, resp


class LoginViewTests(SSOTestCase):
    @override_settings(ACCOUNTS_SSO_LOGIN=False)
    def test_flag_off_is_404(self):
        self.assertEqual(self.client.get(reverse('oxauth_login')).status_code, 404)

    def test_no_cookie_redirects_to_accounts_keeping_next(self):
        resp = self.client.get(reverse('oxauth_login'), {'next': '/admin/pages/'})
        self.assertEqual(resp.status_code, 302)
        url = urlparse(resp['Location'])
        self.assertEqual(f'{url.scheme}://{url.netloc}{url.path}', f'{ACCOUNTS}/login/')
        back = urlparse(parse_qs(url.query)['r'][0])
        self.assertEqual(back.path, '/oxauth/login/')
        self.assertEqual(parse_qs(back.query)['next'], ['/admin/pages/'])

    def test_unsafe_next_is_ignored(self):
        resp = self.client.get(reverse('oxauth_login'), {'next': 'https://evil.test/x'})
        self.assertNotIn('evil.test', resp['Location'])
        self.make_group('Editors')
        u = uuid.uuid4()
        self.set_cookie(self.cookie_for(u))
        with mock.patch('oxauth.sso.requests.get',
                        return_value=make_response(200, accounts_payload(u))):
            resp = self.client.get(reverse('oxauth_login'), {'next': 'https://evil.test/x'})
        self.assertEqual(resp['Location'], reverse('wagtailadmin_home'))

    def test_safe_next_is_followed(self):
        self.make_group('Editors')
        u = uuid.uuid4()
        self.set_cookie(self.cookie_for(u))
        with mock.patch('oxauth.sso.requests.get',
                        return_value=make_response(200, accounts_payload(u))):
            resp = self.client.get(reverse('oxauth_login'), {'next': '/admin/pages/'})
        self.assertEqual(resp['Location'], '/admin/pages/')

    def test_bad_cookie_shows_error_not_redirect(self):
        self.set_cookie('garbage')
        resp = self.client.get(reverse('oxauth_login'))
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, "couldn't read your OpenStax login", status_code=400)

    def test_accounts_401_redirects_to_login(self):
        self.set_cookie(self.cookie_for(uuid.uuid4()))
        with mock.patch('oxauth.sso.requests.get', return_value=make_response(401)):
            resp = self.client.get(reverse('oxauth_login'))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp['Location'].startswith(f'{ACCOUNTS}/login/'))

    def test_accounts_down_shows_503(self):
        self.set_cookie(self.cookie_for(uuid.uuid4()))
        with mock.patch('oxauth.sso.requests.get', side_effect=requests.Timeout()):
            resp = self.client.get(reverse('oxauth_login'))
        self.assertEqual(resp.status_code, 503)
        self.assertContains(resp, 'not responding', status_code=503)

    def test_accounts_5xx_shows_503(self):
        self.set_cookie(self.cookie_for(uuid.uuid4()))
        with mock.patch('oxauth.sso.requests.get', return_value=make_response(502)):
            resp = self.client.get(reverse('oxauth_login'))
        self.assertEqual(resp.status_code, 503)

    def test_only_sso_cookie_is_forwarded(self):
        u = uuid.uuid4()
        value = self.cookie_for(u)
        self.set_cookie(value)
        self.client.cookies['sessionid'] = 'secret'
        with mock.patch('oxauth.sso.requests.get',
                        return_value=make_response(401)) as get:
            self.client.get(reverse('oxauth_login'))
        self.assertEqual(get.call_args.kwargs['headers'], {'Cookie': f'{COOKIE}={value}'})
        self.assertEqual(get.call_args.kwargs['timeout'], 5)

    def test_no_roles_is_403(self):
        _, resp = self.sign_in(roles=())
        self.assertEqual(resp.status_code, 403)
        self.assertContains(resp, "doesn't have access to the CMS yet", status_code=403)
        self.assertContains(resp, 'https://help.test/sso', status_code=403)
        self.assertEqual(User.objects.count(), 0)

    def test_other_app_roles_do_not_count(self):
        u = uuid.uuid4()
        _, resp = self.sign_in(u, app='Something Else')
        self.assertEqual(resp.status_code, 403)

    def test_roles_matching_no_group_is_403_and_listed(self):
        u = uuid.uuid4()
        _, resp = self.sign_in(u, roles=('Mystery',))
        self.assertEqual(resp.status_code, 403)
        self.assertContains(resp, 'Mystery', status_code=403)

    def test_login_creates_user_and_session(self):
        self.make_group('Content Managers')
        u = uuid.uuid4()
        _, resp = self.sign_in(u, roles=('content managers',))
        self.assertEqual(resp.status_code, 302)
        user = User.objects.get(email='jo@openstax.org')
        self.assertFalse(user.has_usable_password())
        self.assertEqual((user.first_name, user.last_name), ('Jo', 'Writer'))
        self.assertEqual(list(user.groups.values_list('name', flat=True)), ['Content Managers'])
        self.assertEqual(OpenStaxUserProfile.objects.get(user=user).openstax_accounts_uuid, u)
        self.assertEqual(self.client.session['oxauth_uuid'], str(u))
        self.assertEqual(self.client.get(reverse('wagtailadmin_home')).status_code, 200)

    def test_staff_only_lands_in_django_admin(self):
        _, resp = self.sign_in(roles=('staff',))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], reverse('admin:index'))
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        self.assertNotEqual(self.client.get(reverse('wagtailadmin_home')).status_code, 200)

    def test_legacy_direct_access_perm_does_not_let_unmatched_roles_in(self):
        u = uuid.uuid4()
        user = User.objects.create_user('jo', 'jo@openstax.org')
        user.user_permissions.add(Permission.objects.get(codename='access_admin'))
        OpenStaxUserProfile.objects.create(user=user, openstax_accounts_id=7, openstax_accounts_uuid=u)
        _, resp = self.sign_in(u, roles=('Mystery',))
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(user.user_permissions.exists())

    def test_inactive_linked_user_has_no_access(self):
        self.make_group('Editors')
        u = uuid.uuid4()
        user = User.objects.create_user('jo', 'x@openstax.org', is_active=False)
        OpenStaxUserProfile.objects.create(user=user, openstax_accounts_id=7, openstax_accounts_uuid=u)
        _, resp = self.sign_in(u)
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn('_auth_user_id', self.client.session)


class LinkingTests(SSOTestCase):
    def setUp(self):
        self.make_group('Editors')

    def test_links_existing_user_by_verified_email(self):
        existing = User.objects.create_user('jo', 'Jo@OpenStax.org', 'pw')
        u = uuid.uuid4()
        self.sign_in(u)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(OpenStaxUserProfile.objects.get(openstax_accounts_uuid=u).user, existing)

    def test_does_not_link_by_unverified_email(self):
        existing = User.objects.create_user('jo', 'jo@openstax.org', 'pw')
        u = uuid.uuid4()
        self.sign_in(u, emails=(('jo@openstax.org', False),))
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=existing).exists())

    def test_does_not_link_when_two_users_match(self):
        a = User.objects.create_user('a', 'jo@openstax.org', 'pw')
        b = User.objects.create_user('b', 'JO@openstax.org', 'pw')
        u = uuid.uuid4()
        self.sign_in(u)
        profile = OpenStaxUserProfile.objects.get(openstax_accounts_uuid=u)
        self.assertNotIn(profile.user, (a, b))
        self.assertEqual(User.objects.count(), 3)

    def test_never_links_by_name(self):
        existing = User.objects.create_user('jo', 'other@openstax.org', 'pw',
                                            first_name='Jo', last_name='Writer')
        u = uuid.uuid4()
        self.sign_in(u)
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=existing).exists())

    def test_profile_reused_on_second_login(self):
        u = uuid.uuid4()
        self.sign_in(u)
        self.client.logout()
        self.sign_in(u)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(OpenStaxUserProfile.objects.count(), 1)

    def test_concurrent_first_login_returns_the_user_linked_first(self):
        u = uuid.uuid4()
        winner = User.objects.create_user('winner', 'w@openstax.org')
        OpenStaxUserProfile.objects.create(user=winner, openstax_accounts_id=7, openstax_accounts_uuid=u)
        real = sso._linked_user
        with mock.patch('oxauth.sso._linked_user', side_effect=[None, real(u, 7)]):
            user = sso.resolve_user(accounts_payload(u))
        self.assertEqual(user, winner)
        self.assertEqual(OpenStaxUserProfile.objects.filter(openstax_accounts_uuid=u).count(), 1)
        self.assertFalse(User.objects.filter(email='jo@openstax.org').exists())

    def test_uuid_is_unique(self):
        u = uuid.uuid4()
        OpenStaxUserProfile.objects.create(
            user=User.objects.create_user('a'), openstax_accounts_id=1, openstax_accounts_uuid=u)
        with self.assertRaises(IntegrityError):
            OpenStaxUserProfile.objects.create(
                user=User.objects.create_user('b'), openstax_accounts_id=1, openstax_accounts_uuid=u)

    def test_username_collision_gets_suffix(self):
        User.objects.create_user('jo@openstax.org', 'unrelated@x.org', 'pw')
        u = uuid.uuid4()
        self.sign_in(u)
        self.assertEqual(OpenStaxUserProfile.objects.get(openstax_accounts_uuid=u).user.username,
                         'jo@openstax.org-2')


class SyncPermissionsTests(SSOTestCase):
    def setUp(self):
        self.user = User.objects.create_user('jo', 'jo@openstax.org', 'pw')
        self.editors = self.make_group('Editors')
        self.cms = self.make_group('Content Managers')

    def fresh(self):
        return User.objects.get(pk=self.user.pk)

    def test_groups_case_insensitive_and_unmatched_reported(self):
        unmatched = sso.sync_permissions(self.user, ['EDITORS', 'nope'])
        self.assertEqual(list(self.fresh().groups.all()), [self.editors])
        self.assertEqual(unmatched, ['nope'])

    def test_groups_not_in_roles_are_removed(self):
        self.user.groups.add(self.cms, self.editors)
        sso.sync_permissions(self.user, ['Editors'])
        self.assertEqual(list(self.fresh().groups.all()), [self.editors])

    def test_admin_makes_superuser_and_staff(self):
        sso.sync_permissions(self.user, ['Admin'])
        u = self.fresh()
        self.assertTrue(u.is_superuser and u.is_staff)

    def test_staff_role_is_staff_not_superuser(self):
        sso.sync_permissions(self.user, ['staff', 'Editors'])
        u = self.fresh()
        self.assertTrue(u.is_staff)
        self.assertFalse(u.is_superuser)

    def test_neither_removes_staff(self):
        self.user.is_staff = True
        self.user.save()
        sso.sync_permissions(self.user, ['Editors'])
        self.assertFalse(self.fresh().is_staff)

    def test_admin_removed_but_staff_kept(self):
        self.user.is_superuser = self.user.is_staff = True
        self.user.save()
        sso.sync_permissions(self.user, ['staff'])
        u = self.fresh()
        self.assertFalse(u.is_superuser)
        self.assertTrue(u.is_staff)

    def test_direct_access_admin_perm_is_removed(self):
        self.user.user_permissions.add(Permission.objects.get(codename='access_admin'))
        sso.sync_permissions(self.user, ['Editors'])
        self.assertFalse(self.fresh().user_permissions.filter(codename='access_admin').exists())

    def test_admin_and_staff_never_map_to_groups_or_unmatched(self):
        Group.objects.get_or_create(name='Staff')
        unmatched = sso.sync_permissions(self.user, ['admin', 'staff'])
        self.assertEqual(unmatched, [])
        self.assertEqual(self.fresh().groups.count(), 0)


class MiddlewareTests(SSOTestCase):
    def setUp(self):
        self.make_group('Editors')
        self.uuid = uuid.uuid4()
        self.sign_in(self.uuid)
        self.assertIn('_auth_user_id', self.client.session)

    def get_admin(self, response):
        with mock.patch('oxauth.sso.requests.get', return_value=response) as get:
            resp = self.client.get(reverse('wagtailadmin_home'))
        return resp, get

    def expire(self):
        s = self.client.session
        s['oxauth_checked_at'] = time.time() - 10_000
        s.save()

    def test_fresh_session_makes_no_http_call(self):
        resp, get = self.get_admin(make_response(200, accounts_payload(self.uuid)))
        self.assertEqual(resp.status_code, 200)
        get.assert_not_called()

    def test_cookie_gone_logs_out(self):
        del self.client.cookies[COOKIE]
        resp, _ = self.get_admin(None)
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp['Location'])
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_different_uuid_logs_out(self):
        self.set_cookie(self.cookie_for(uuid.uuid4()))
        resp, _ = self.get_admin(None)
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_recheck_revokes_when_roles_removed(self):
        self.expire()
        resp, get = self.get_admin(make_response(200, accounts_payload(self.uuid, roles=())))
        get.assert_called_once()
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_recheck_revokes_despite_direct_access_perm(self):
        user = User.objects.get(openstaxuserprofile__openstax_accounts_uuid=self.uuid)
        user.user_permissions.add(Permission.objects.get(codename='access_admin'))
        self.expire()
        resp, _ = self.get_admin(make_response(200, accounts_payload(self.uuid, roles=())))
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_recheck_keeps_staff_only_session(self):
        self.expire()
        with mock.patch('oxauth.sso.requests.get',
                        return_value=make_response(200, accounts_payload(self.uuid, roles=('staff',)))):
            resp = self.client.get(reverse('admin:index'))
        self.assertEqual(resp.status_code, 200)
        self.assertIn('_auth_user_id', self.client.session)

    def test_unlinking_logs_out_at_next_recheck(self):
        OpenStaxUserProfile.objects.filter(openstax_accounts_uuid=self.uuid).delete()
        self.expire()
        resp, _ = self.get_admin(make_response(200, accounts_payload(self.uuid)))
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_recheck_revokes_when_rejected(self):
        self.expire()
        resp, _ = self.get_admin(make_response(401))
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_recheck_keeps_session_and_syncs(self):
        self.make_group('Blog Approver')
        self.expire()
        resp, _ = self.get_admin(make_response(200, accounts_payload(self.uuid, roles=('Editors', 'Blog Approver'))))
        self.assertEqual(resp.status_code, 200)
        user = User.objects.get(openstaxuserprofile__openstax_accounts_uuid=self.uuid)
        self.assertEqual(user.groups.count(), 2)

    def test_accounts_down_keeps_session_and_delays_next_check(self):
        self.expire()
        with mock.patch('oxauth.sso.requests.get', side_effect=requests.ConnectionError()) as get:
            resp = self.client.get(reverse('wagtailadmin_home'))
            self.assertEqual(resp.status_code, 200)
            self.client.get(reverse('wagtailadmin_home'))
        self.assertEqual(get.call_count, 1)
        self.assertIn('_auth_user_id', self.client.session)

    def test_password_session_untouched(self):
        self.client.logout()
        User.objects.create_superuser('pw', 'pw@x.org', 'pw')
        self.client.login(username='pw', password='pw')
        with mock.patch('oxauth.sso.decrypt_cookie') as dec, \
                mock.patch('oxauth.sso.requests.get') as get:
            resp = self.client.get(reverse('wagtailadmin_home'))
        self.assertEqual(resp.status_code, 200)
        dec.assert_not_called()
        get.assert_not_called()


class LogoutTests(SSOTestCase):
    def test_sso_session_logs_out_via_accounts(self):
        self.make_group('Editors')
        self.sign_in()
        resp = self.client.post(reverse('wagtailadmin_logout'))
        self.assertEqual(resp.status_code, 302)
        url = urlparse(resp['Location'])
        self.assertEqual(f'{url.scheme}://{url.netloc}{url.path}', f'{ACCOUNTS}/logout/')
        self.assertEqual(urlparse(parse_qs(url.query)['r'][0]).path, reverse('wagtailadmin_login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_password_session_logout_unchanged(self):
        User.objects.create_superuser('pw', 'pw@x.org', 'pw')
        self.client.login(username='pw', password='pw')
        resp = self.client.post(reverse('wagtailadmin_logout'))
        self.assertEqual(resp['Location'], reverse('wagtailadmin_login'))


class LoginPageTests(SSOTestCase):
    def test_button_shown_when_flag_on(self):
        resp = self.client.get(reverse('wagtailadmin_login'))
        self.assertContains(resp, 'Log in with your OpenStax account')
        self.assertContains(resp, 'https://help.test/sso')
        self.assertContains(resp, 'name="password"')

    @override_settings(ACCOUNTS_SSO_LOGIN=False)
    def test_button_hidden_when_flag_off(self):
        resp = self.client.get(reverse('wagtailadmin_login'))
        self.assertNotContains(resp, 'Log in with your OpenStax account')
        self.assertContains(resp, 'name="password"')

    def test_django_admin_login_offers_accounts_button(self):
        resp = self.client.get(reverse('admin:login'), {'next': '/django-admin/errata/'})
        self.assertContains(resp, 'Log in with your OpenStax account')
        self.assertContains(resp, '/oxauth/login/?next=/django-admin/errata/')
        self.assertContains(resp, 'name="password"')


class RolesNoticeTests(SSOTestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('root', 'root@openstax.org', 'pw'))
        self.person = User.objects.create_user('jo', 'jo@openstax.org')
        self.group = self.make_group('Editors')

    def test_linked_user_links_to_their_accounts_record(self):
        OpenStaxUserProfile.objects.create(
            user=self.person, openstax_accounts_id=42, openstax_accounts_uuid=uuid.uuid4())
        resp = self.client.get(reverse('wagtailusers_users:edit', args=[self.person.pk]))
        self.assertContains(resp, 'their roles are set in OpenStax Accounts')
        self.assertContains(resp, 'name="accounts_uuid"')
        self.assertContains(resp, f'{ACCOUNTS}/admin/users/42/edit')
        self.assertContains(resp, 'every 10 minutes')

    def test_unlinked_user_explains_first_login(self):
        resp = self.client.get(reverse('wagtailusers_users:edit', args=[self.person.pk]))
        self.assertContains(resp, "hasn't logged in with an OpenStax account yet")
        self.assertContains(resp, f'{ACCOUNTS}/admin/users')

    def test_create_page_points_to_accounts(self):
        resp = self.client.get(reverse('wagtailusers_users:add'))
        self.assertContains(resp, "You don't need to add people here")

    def test_group_edit_names_the_role(self):
        resp = self.client.get(reverse('wagtailusers_groups:edit', args=[self.group.pk]))
        self.assertContains(resp, 'the role "Editors"')
        self.assertContains(resp, 'If you rename this group')

    def test_group_create_explains_role_names(self):
        resp = self.client.get(reverse('wagtailusers_groups:add'))
        self.assertContains(resp, 'a role with the same name as this group')

    @override_settings(ACCOUNTS_SSO_LOGIN=False)
    def test_no_notices_when_flag_off(self):
        resp = self.client.get(reverse('wagtailusers_users:edit', args=[self.person.pk]))
        self.assertNotContains(resp, "hasn't logged in with an OpenStax account yet")
        self.assertContains(resp, 'name="accounts_uuid"')
        resp = self.client.get(reverse('wagtailusers_groups:edit', args=[self.group.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Who is in it is set in OpenStax Accounts')


class AccountsUuidFieldTests(SSOTestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('root', 'root@openstax.org', 'pw')
        self.client.force_login(self.admin)
        self.person = User.objects.create_user('jo', 'old-address@openstax.org')
        self.uuid = uuid.uuid4()
        token = mock.patch('oxauth.sso.get_token', return_value={'access_token': 'tok'})
        token.start()
        self.addCleanup(token.stop)

    def accounts_search(self, items=(), **kwargs):
        resp = mock.Mock()
        resp.json.return_value = {'items': list(items)}
        resp.raise_for_status.return_value = None
        return mock.patch('oxauth.sso.requests.get', return_value=resp, **kwargs)

    def post_edit(self, **overrides):
        data = {'username': self.person.username, 'email': self.person.email, 'first_name': 'Jo',
                'last_name': 'Writer', 'is_active': 'on', 'password1': '', 'password2': ''}
        data.update(overrides)
        return self.client.post(reverse('wagtailusers_users:edit', args=[self.person.pk]), data)

    def link(self, user, account_uuid, account_id=7):
        return OpenStaxUserProfile.objects.create(
            user=user, openstax_accounts_id=account_id, openstax_accounts_uuid=account_uuid)

    def test_linked_uuid_routes_first_login_to_this_user(self):
        with self.accounts_search([{'id': 42, 'uuid': str(self.uuid)}]) as get:
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(get.call_args.kwargs['params'], {'q': f'uuid:{self.uuid}'})
        self.assertEqual(get.call_args.kwargs['headers'], {'Authorization': 'Bearer tok'})
        self.assertEqual(OpenStaxUserProfile.objects.get(user=self.person).openstax_accounts_id, 42)

        self.client.logout()
        self.make_group('Editors')
        users_before = User.objects.count()
        _, resp = self.sign_in(self.uuid)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.person.pk))
        self.assertEqual(User.objects.count(), users_before)

    def test_uuid_linked_to_another_user_is_refused(self):
        self.link(User.objects.create_user('other'), self.uuid)
        with self.accounts_search() as get:
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertContains(resp, 'already linked to the CMS user')
        get.assert_not_called()
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=self.person).exists())

    def test_unknown_uuid_is_refused(self):
        with self.accounts_search([]):
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertContains(resp, 'No OpenStax account has this UUID')
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=self.person).exists())

    def test_accounts_down_is_refused(self):
        with self.accounts_search(side_effect=requests.ConnectionError()):
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertContains(resp, 'reach OpenStax Accounts to check this UUID')
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=self.person).exists())

    def test_blank_unlinks(self):
        self.link(self.person, self.uuid)
        with self.accounts_search() as get:
            resp = self.post_edit(accounts_uuid='')
        self.assertEqual(resp.status_code, 302)
        get.assert_not_called()
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=self.person).exists())

    def test_unchanged_uuid_skips_lookup(self):
        self.link(self.person, self.uuid)
        with self.accounts_search() as get:
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertEqual(resp.status_code, 302)
        get.assert_not_called()

    def test_non_superuser_cannot_change_link(self):
        editor = User.objects.create_user('editor', 'ed@openstax.org')
        editor.user_permissions.add(Permission.objects.get(codename='access_admin'),
                                    Permission.objects.get(codename='change_user'))
        self.client.force_login(editor)
        with self.accounts_search() as get:
            resp = self.post_edit(accounts_uuid=str(self.uuid))
        self.assertEqual(resp.status_code, 302)
        get.assert_not_called()
        self.assertFalse(OpenStaxUserProfile.objects.filter(user=self.person).exists())
