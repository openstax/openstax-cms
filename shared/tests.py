import uuid
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

import requests
from django.test.client import RequestFactory

from shared import analytics
from shared.accounts import AccountsUnavailable, fetch_accounts_user
from shared.test_utilities import (
    SSO_TEST_COOKIE, RequestMock, SSOCookieMixin, accounts_response, capture_with_real_client,
)


class TestMockRequest(TestCase):
    def test_create_mock_request(self):
        req = RequestMock()
        self.assertEqual(req.cookies, {})


SESSION = '0192d1c5-7c5e-7a3b-9a41-0d2c3e4f5a6b'


def request_with(**data):
    return SimpleNamespace(data=data)


class BrowserIdsTest(SimpleTestCase):
    def test_valid_fields_are_returned(self):
        found = analytics.browser_ids(request_with(
            posthog_distinct_id='abc', posthog_session_id=SESSION, page_path='/books'))
        self.assertEqual(found, {
            'distinct_id': 'abc', 'session_id': SESSION, 'page_path': '/books'})

    def test_missing_and_empty_fields_are_ignored(self):
        self.assertEqual(analytics.browser_ids(request_with()), {})
        self.assertEqual(analytics.browser_ids(request_with(
            posthog_distinct_id='', posthog_session_id='', page_path='')), {})

    def test_invalid_distinct_id_is_ignored(self):
        for value in ('', '   ', 'x' * 201, 5, None, ['a']):
            with self.subTest(value=value):
                self.assertNotIn('distinct_id', analytics.browser_ids(
                    request_with(posthog_distinct_id=value)))

    def test_distinct_id_at_the_limit_is_kept(self):
        found = analytics.browser_ids(request_with(posthog_distinct_id='x' * 200))
        self.assertEqual(found['distinct_id'], 'x' * 200)

    def test_invalid_session_id_is_ignored(self):
        for value in ('not-a-uuid', SESSION + 'x', 12, None):
            with self.subTest(value=value):
                self.assertNotIn('session_id', analytics.browser_ids(
                    request_with(posthog_session_id=value)))

    def test_session_id_is_normalised(self):
        found = analytics.browser_ids(request_with(posthog_session_id=SESSION.upper()))
        self.assertEqual(found['session_id'], SESSION)

    def test_invalid_page_path_is_ignored(self):
        for value in ('books', 'https://evil.example/', '/' + 'x' * 255, 7, None):
            with self.subTest(value=value):
                self.assertNotIn('page_path', analytics.browser_ids(
                    request_with(page_path=value)))

    def test_page_path_at_the_limit_is_kept(self):
        path = '/' + 'x' * 254
        self.assertEqual(analytics.browser_ids(request_with(page_path=path))['page_path'], path)

    def test_never_raises(self):
        self.assertEqual(analytics.browser_ids(object()), {})


@override_settings(POSTHOG_API_KEY='phc_test', ENVIRONMENT='test')
class CaptureTest(SimpleTestCase):
    def setUp(self):
        self.events = capture_with_real_client(self)

    def test_account_uuid_identifies_the_event(self):
        account = uuid.uuid4()
        analytics.capture('e', account_uuid=account,
                          browser={'distinct_id': 'anon-1'})
        event = self.events[0]
        self.assertEqual(event['distinct_id'], str(account))
        self.assertEqual(event['options'], {})

    def test_browser_id_is_used_without_a_person_profile(self):
        analytics.capture('e', browser={'distinct_id': 'anon-1'})
        event = self.events[0]
        self.assertEqual(event['distinct_id'], 'anon-1')
        self.assertEqual(event['options'], {'process_person_profile': False})

    def test_sdk_generates_a_personless_id_when_nothing_is_known(self):
        analytics.capture('e')
        event = self.events[0]
        self.assertTrue(event['distinct_id'])
        self.assertEqual(event['options'], {'process_person_profile': False})

    def test_session_and_page_path_are_passed_through(self):
        analytics.capture('e', browser={'session_id': SESSION, 'page_path': '/books'})
        props = self.events[0]['properties']
        self.assertEqual(props['$session_id'], SESSION)
        self.assertEqual(props['page_path'], '/books')

    def test_session_and_page_path_are_absent_when_not_given(self):
        analytics.capture('e', browser={'distinct_id': 'anon-1'})
        props = self.events[0]['properties']
        self.assertNotIn('$session_id', props)
        self.assertNotIn('page_path', props)

    def test_super_properties_and_caller_properties_are_sent(self):
        analytics.capture('e', {'form_type': 'x'})
        props = self.events[0]['properties']
        self.assertEqual(props['source'], 'server')
        self.assertEqual(props['environment'], 'test')
        self.assertEqual(props['form_type'], 'x')

    def test_sdk_errors_never_propagate(self):
        with mock.patch.object(analytics._client, 'capture', side_effect=RuntimeError):
            with self.assertLogs('shared.analytics', level='ERROR'):
                analytics.capture('e')


class ClientTest(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch.multiple(analytics, _client=None, _client_key=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    @override_settings(POSTHOG_API_KEY='')
    def test_no_op_without_an_api_key(self):
        with mock.patch.object(analytics, 'Posthog') as posthog:
            analytics.capture('e')
        posthog.assert_not_called()

    @override_settings(POSTHOG_API_KEY='phc_test', ENVIRONMENT='prod')
    def test_client_is_memoized_and_built_with_super_properties(self):
        with mock.patch.object(analytics, 'Posthog') as posthog:
            analytics.capture('a')
            analytics.capture('b')
        posthog.assert_called_once()
        self.assertEqual(posthog.call_args.kwargs['super_properties'],
                         {'source': 'server', 'environment': 'prod'})
        self.assertEqual(posthog.return_value.capture.call_count, 2)


class FetchAccountsUserTest(SSOCookieMixin, SimpleTestCase):
    UUID = '467cea6c-8159-40b1-90f1-e9b0dc26344c'

    def request_with_cookie(self, value):
        request = RequestFactory().post('/apps/cms/api/errata/')
        if value is not None:
            request.COOKIES[SSO_TEST_COOKIE] = value
        return request

    @mock.patch('shared.accounts.requests.get')
    def test_returns_the_accounts_user_for_a_valid_cookie(self, mock_get):
        cookie = self.sso_cookie_for(self.UUID)
        mock_get.return_value = accounts_response(data={'id': 555, 'uuid': self.UUID})
        self.assertEqual(fetch_accounts_user(self.request_with_cookie(cookie))['id'], 555)
        mock_get.assert_called_once_with(
            'https://accounts.test/api/user',
            headers={'Cookie': f'{SSO_TEST_COOKIE}={cookie}'},
            timeout=5,
        )

    @mock.patch('shared.accounts.requests.get')
    def test_no_cookie_skips_accounts(self, mock_get):
        self.assertIsNone(fetch_accounts_user(self.request_with_cookie(None)))
        mock_get.assert_not_called()

    @mock.patch('shared.accounts.requests.get')
    def test_undecryptable_cookie_skips_accounts(self, mock_get):
        self.assertIsNone(fetch_accounts_user(self.request_with_cookie('forged')))
        mock_get.assert_not_called()

    @mock.patch('shared.accounts.requests.get')
    def test_rejected_session_is_none(self, mock_get):
        mock_get.return_value = accounts_response(status=403)
        request = self.request_with_cookie(self.sso_cookie_for(self.UUID))
        self.assertIsNone(fetch_accounts_user(request))

    @mock.patch('shared.accounts.requests.get')
    def test_uuid_mismatch_is_none(self, mock_get):
        mock_get.return_value = accounts_response(data={'id': 1, 'uuid': str(uuid.uuid4())})
        request = self.request_with_cookie(self.sso_cookie_for(self.UUID))
        self.assertIsNone(fetch_accounts_user(request))

    @mock.patch('shared.accounts.requests.get')
    def test_server_error_raises_unavailable(self, mock_get):
        mock_get.return_value = accounts_response(status=502)
        request = self.request_with_cookie(self.sso_cookie_for(self.UUID))
        with self.assertRaises(AccountsUnavailable):
            fetch_accounts_user(request)

    @mock.patch('shared.accounts.requests.get', side_effect=requests.ConnectionError('down'))
    def test_network_error_raises_unavailable(self, _get):
        request = self.request_with_cookie(self.sso_cookie_for(self.UUID))
        with self.assertRaises(AccountsUnavailable):
            fetch_accounts_user(request)
