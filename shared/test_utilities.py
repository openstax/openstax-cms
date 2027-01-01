import time
from unittest import mock

import jwe
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.urls import resolve, Resolver404
from django.core.handlers.base import BaseHandler
from django.test import override_settings
from django.test.client import RequestFactory
from django.http.response import HttpResponsePermanentRedirect
from django.contrib.auth.models import User


def assertPathDoesNotRedirectToTrailingSlash(test, path):
    try:
        resolve(path)
    except Resolver404:
        test.fail('The path {} cannot be found'.format(path))

    response = test.client.get(path)

    if isinstance(response, HttpResponsePermanentRedirect):
        test.assertNotEqual(response.url, path + "/")


def mock_user_login():
    user, _ = User.objects.get_or_create(
        username='test',
        first_name='Test',
        last_name='User',
        email='test@openstax.org'
    )

    return user


class RequestMock(RequestFactory):
    def request(self, **request):
        """Construct a generic request object."""
        request = RequestFactory.request(self, **request)
        handler = BaseHandler()
        handler.load_middleware()
        for middleware_method in handler._request_middleware:
            if middleware_method(request):
                raise Exception("Couldn't create request mock object - request middleware returned a response")
        return request


def capture_with_real_client(test):
    """Route shared.analytics through a real Posthog client that collects events.

    Returns the list that before_send fills, so a wrong SDK argument fails the
    test. Nothing is sent over the network. Needs POSTHOG_API_KEY set.
    """
    from posthog import Posthog
    from shared import analytics

    events = []

    def before_send(event):
        events.append(event)
        return event

    client = Posthog(
        settings.POSTHOG_API_KEY, send=False, before_send=before_send,
        super_properties={'source': 'server', 'environment': settings.ENVIRONMENT},
    )
    patcher = mock.patch.multiple(
        analytics, _client=client, _client_key=settings.POSTHOG_API_KEY)
    patcher.start()
    test.addCleanup(patcher.stop)
    return events


SSO_TEST_COOKIE = 'oxa_test'
SSO_TEST_ENCRYPTION_KEY = 'k' * 32


class SSOCookieMixin:
    """Signs real Accounts-style SSO cookies with a throwaway key pair.

    Subclasses get settings pointing decrypt_cookie at that key pair and at ACCOUNTS_URL.
    """
    ACCOUNTS_URL = 'https://accounts.test'

    @classmethod
    def setUpClass(cls):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.sso_private_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        public_pem = key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        cls._sso_settings = override_settings(
            SIGNATURE_PUBLIC_KEY=public_pem, ENCRYPTION_PRIVATE_KEY=SSO_TEST_ENCRYPTION_KEY,
            SSO_COOKIE_NAME=SSO_TEST_COOKIE, ACCOUNTS_URL=cls.ACCOUNTS_URL)
        cls._sso_settings.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._sso_settings.disable()

    def sso_cookie_for(self, account_uuid):
        token = jwt.encode(
            {'sub': {'name': 'Jo Writer', 'uuid': str(account_uuid)}, 'aud': 'OpenStax',
             'iss': 'OpenStax Accounts', 'exp': int(time.time()) + 600},
            self.sso_private_pem, algorithm='RS256')
        if isinstance(token, str):
            token = token.encode()
        return jwe.encrypt(token, SSO_TEST_ENCRYPTION_KEY.encode()).decode()


def accounts_response(status=200, data=None):
    response = mock.Mock()
    response.status_code = status
    response.json.return_value = data
    return response
