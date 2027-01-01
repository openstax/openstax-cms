from django.test import TestCase, override_settings
from django.core.cache import cache
from unittest import mock

from django.contrib import admin

from books.constants import RETIRED
from errata.models import Errata, EmailText
from shared.test_utilities import (
    SSO_TEST_COOKIE, SSOCookieMixin, accounts_response, capture_with_real_client,
)
from books.models import Book, BookIndex
from pages.models import Page, RootPage
from django.core.files.uploadedfile import SimpleUploadedFile
from wagtail.documents.models import Document
import datetime


def create_test_book():
    root_page = Page.objects.get(title="Root")
    homepage = RootPage(title="Hello World", slug="hello-world")
    root_page.add_child(instance=homepage)
    book_index = BookIndex(
        title="Book Index",
        page_description="Test",
        dev_standard_1_description="Test",
        dev_standard_2_description="Test",
        dev_standard_3_description="Test",
        dev_standard_4_description="Test",
    )
    homepage.add_child(instance=book_index)
    test_image = SimpleUploadedFile(
        name='openstax.png',
        content=open("pages/static/images/openstax.png", 'rb').read(),
    )
    test_doc = Document.objects.create(title='Test Doc', file=test_image)
    book = Book(
        cnx_id='d50f6e32-0fda-46ef-a362-9bd36ca7c97d',
        title='University Physics',
        salesforce_abbreviation='University Phys (Calc)',
        salesforce_name='University Physics',
        description="Test Book",
        cover=test_doc,
        title_image=test_doc,
        publish_date=datetime.date.today(),
        locale=root_page.locale,
    )
    book_index.add_child(instance=book)
    return book



class ErrataTest(TestCase):

    def setUp(self):
        # create root page
        root_page = Page.objects.get(title="Root")
        # create homepage
        homepage = RootPage(title="Hello World",
                            slug="hello-world",
                            )
        # add homepage to root page
        root_page.add_child(instance=homepage)
        # create book index page
        book_index = BookIndex(title="Book Index",
                               page_description="Test",
                               dev_standard_1_description="Test",
                               dev_standard_2_description="Test",
                               dev_standard_3_description="Test",
                               dev_standard_4_description="Test",
                               )
        # add book index to homepage
        homepage.add_child(instance=book_index)
        # create book (finally! needed for Errata reports)
        test_image = SimpleUploadedFile(name='openstax.png', content=open("pages/static/images/openstax.png", 'rb').read())
        test_doc = Document.objects.create(title='Test Doc', file=test_image)
        book = Book(cnx_id='d50f6e32-0fda-46ef-a362-9bd36ca7c97d',
                            title='University Physics',
                            salesforce_abbreviation='University Phys (Calc)',
                            salesforce_name='University Physics',
                            description="Test Book",
                            cover=test_doc,
                            title_image=test_doc,
                            publish_date=datetime.date.today(),
                            locale=root_page.locale
                            )
        book_index.add_child(instance=book)

    def test_can_create_errata(self):
        EmailText.objects.create(
            email_case = 'Created in Fall',
            email_subject_text = "test",
            email_body_text = "test",
            notes = "test",
        )
        EmailText.objects.create(
            email_case = 'Created in Spring',
            email_subject_text = "test",
            email_body_text = "test",
            notes = "test",
        )
        errata = Errata.objects.create(
            book=Book.objects.get(cnx_id='d50f6e32-0fda-46ef-a362-9bd36ca7c97d'),
            detail="This is a test.",
        )
        self.assertEqual("New", errata.status)


class ActiveBookListFilterTests(TestCase):
    class FakeBookQuerySet(list):
        def order_by(self, *fields):
            self.ordering = fields
            return self

    class FakeBook:
        def __init__(self, pk, title):
            self.pk = pk
            self.title = title

        def __str__(self):
            return self.title

    def test_filter_choices_hide_retired_books(self):
        from errata.admin import ActiveBookListFilter, ErrataAdmin

        request = mock.Mock()
        errata_admin = ErrataAdmin(Errata, admin.site)
        book_field = Errata._meta.get_field("book")
        active_book = self.FakeBook(1, "Active Book")

        fake_queryset = self.FakeBookQuerySet([active_book])
        with mock.patch.object(Book.objects, "exclude", return_value=fake_queryset) as mock_exclude:
            book_filter = ActiveBookListFilter(
                book_field,
                request,
                {},
                Errata,
                errata_admin,
                "book",
            )

        mock_exclude.assert_called_once_with(book_state=RETIRED)
        self.assertEqual(fake_queryset.ordering, ("title",))
        self.assertEqual(book_filter.lookup_choices, [(1, "Active Book")])

    def test_filter_still_accepts_url_parameter_for_retired_books(self):
        from errata.admin import ActiveBookListFilter, ErrataAdmin

        request = mock.Mock()
        errata_admin = ErrataAdmin(Errata, admin.site)
        book_field = Errata._meta.get_field("book")

        with mock.patch.object(Book.objects, "exclude", return_value=self.FakeBookQuerySet()):
            book_filter = ActiveBookListFilter(
                book_field,
                request,
                {"book__page_ptr__exact": "2"},
                Errata,
                errata_admin,
                "book",
            )

        self.assertEqual(
            book_filter.expected_parameters(),
            ["book__page_ptr__exact", "book__isnull"],
        )
        self.assertEqual(book_filter.lookup_val, "2")


class ErrataPostHogCaptureTest(TestCase):
    ENDPOINT = '/apps/cms/api/errata/'
    SESSION = '0192d1c5-7c5e-7a3b-9a41-0d2c3e4f5a6b'

    def setUp(self):
        self.book = create_test_book()
        for case in ('Created in Fall', 'Created in Spring'):
            EmailText.objects.create(
                email_case=case, email_subject_text='test',
                email_body_text='test', notes='test',
            )

    def _post(self, **extra):
        from rest_framework.test import APIClient
        payload = {'book': self.book.pk, 'detail': 'A plain report.', 'error_type': 'Typo'}
        payload.update(extra)
        return APIClient().post(self.ENDPOINT, payload)

    @mock.patch('errata.views.posthog_capture')
    def test_api_submission_captures_once_with_properties(self, mock_capture):
        response = self._post()
        self.assertEqual(response.status_code, 201)
        mock_capture.assert_called_once()
        self.assertEqual(mock_capture.call_args.args, ('errata_submitted',))
        kwargs = mock_capture.call_args.kwargs
        self.assertIsNone(kwargs['account_uuid'])
        self.assertEqual(kwargs['browser'], {})
        self.assertEqual(kwargs['properties'], {
            'form_type': 'errata', 'book': 'University Physics', 'error_type': 'Typo',
        })

    @mock.patch('errata.views.posthog_capture')
    def test_browser_fields_are_passed_through(self, mock_capture):
        self._post(posthog_distinct_id='anon-1', posthog_session_id=self.SESSION,
                   page_path='/errata/form')
        self.assertEqual(mock_capture.call_args.kwargs['browser'], {
            'distinct_id': 'anon-1', 'session_id': self.SESSION,
            'page_path': '/errata/form',
        })

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'uuid': 'uuid-9', 'email': 'a@b.co'})
    @mock.patch('errata.views.posthog_capture')
    @mock.patch('errata.views.submitter_account_id', return_value=42)
    def test_signed_in_submission_is_identified_with_one_lookup(self, _cookie, mock_capture, mock_user, mock_mail):
        response = self._post(submitted_by_account_id=42)
        self.assertEqual(response.status_code, 201)
        mock_user.assert_called_once_with(42)
        mock_mail.assert_called_once()
        self.assertEqual(mock_mail.call_args.args[3], ['a@b.co'])
        self.assertEqual(mock_capture.call_args.kwargs['account_uuid'], 'uuid-9')

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', side_effect=OSError('accounts down'))
    @mock.patch('errata.views.posthog_capture')
    @mock.patch('errata.views.submitter_account_id', return_value=42)
    def test_failed_lookup_is_logged_and_treated_as_no_user(self, _cookie, mock_capture, mock_user, mock_mail):
        with self.assertLogs('errata.models', level='ERROR'):
            response = self._post(submitted_by_account_id=42)
        self.assertEqual(response.status_code, 201)
        mock_user.assert_called_once_with(42)
        mock_mail.assert_not_called()
        self.assertIsNone(mock_capture.call_args.kwargs['account_uuid'])

    @mock.patch('errata.models.get_user_info')
    @mock.patch('errata.views.posthog_capture')
    def test_no_lookup_without_account_id(self, _mock_capture, mock_user):
        self._post()
        mock_user.assert_not_called()

    @mock.patch('errata.models.send_mail', side_effect=OSError('smtp down'))
    @mock.patch('errata.models.get_user_info', return_value={'uuid': 'uuid-9', 'email': 'a@b.co'})
    @mock.patch('errata.views.posthog_capture')
    @mock.patch('errata.views.submitter_account_id', return_value=42)
    def test_failed_email_still_returns_201_and_captures(self, _cookie, mock_capture, _user, mock_mail):
        with self.assertLogs('errata.models', level='ERROR'):
            response = self._post(submitted_by_account_id=42)
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Errata.objects.filter(id=response.data['id']).exists())
        mock_mail.assert_called_once()
        mock_capture.assert_called_once()

    @mock.patch('errata.views.posthog_capture')
    def test_no_capture_on_admin_style_create_or_update(self, mock_capture):
        errata = Errata.objects.create(book=self.book, detail='From the admin.')
        errata.detail = 'Edited.'
        errata.save()
        mock_capture.assert_not_called()

    @override_settings(POSTHOG_API_KEY='phc_test', ENVIRONMENT='test')
    def test_event_reaches_the_sdk_with_the_expected_shape(self):
        events = capture_with_real_client(self)
        self._post(posthog_distinct_id='anon-1', posthog_session_id=self.SESSION,
                   page_path='/errata/form')
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['event'], 'errata_submitted')
        self.assertEqual(event['distinct_id'], 'anon-1')
        self.assertEqual(event['properties']['$session_id'], self.SESSION)
        self.assertEqual(event['properties']['page_path'], '/errata/form')
        self.assertEqual(event['properties']['source'], 'server')
        self.assertEqual(event['properties']['form_type'], 'errata')


class ErrataSubmissionSecurityTest(TestCase):
    """The public submission endpoint is unauthenticated (AllowAny), so it must
    neutralise HTML in submitter text, ignore staff-only workflow fields, and
    keep submitter details out of its responses."""

    ENDPOINT = '/apps/cms/api/errata/'

    def setUp(self):
        self.book = create_test_book()
        # Creating a 'New' erratum fires an email signal that looks these up.
        for case in ('Created in Fall', 'Created in Spring'):
            EmailText.objects.create(
                email_case=case,
                email_subject_text='test',
                email_body_text='test',
                notes='test',
            )

    def _post(self, **extra):
        from rest_framework.test import APIClient
        payload = {'book': self.book.pk, 'detail': 'A plain report.'}
        payload.update(extra)
        return APIClient().post(self.ENDPOINT, payload)

    def _get(self, errata_id):
        from rest_framework.test import APIClient
        return APIClient().get(f'{self.ENDPOINT}{errata_id}/').data

    def test_html_in_submitter_text_is_escaped_in_responses(self):
        html = '<img src=x onerror="alert(1)">'
        fields = ('detail', 'location', 'additional_location_information',
                  'error_type_other', 'resource_other')
        response = self._post(**{field: html for field in fields})
        self.assertEqual(response.status_code, 201)
        for data in (response.data, self._get(response.data['id'])):
            for field in fields + ('short_detail',):
                with self.subTest(field=field):
                    self.assertEqual(data[field], '&lt;img src=x onerror="alert(1)"&gt;')

    def test_html_stored_before_escaping_is_escaped_in_responses(self):
        errata = Errata.objects.create(book=self.book, detail='<script>alert(1)</script>')
        self.assertEqual(self._get(errata.pk)['detail'], '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_text_is_stored_as_typed(self):
        typed = 'It doesn\'t say "x < 3" & it should.'
        response = self._post(detail=typed)
        self.assertEqual(Errata.objects.get(id=response.data['id']).detail, typed)
        self.assertEqual(response.data['detail'], typed.replace('<', '&lt;'))

    def test_full_length_text_with_markup_characters_is_accepted(self):
        response = self._post(error_type_other='<' * 255)
        self.assertEqual(response.status_code, 201)

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'email': 'u@x.co', 'uuid': 'u-1'})
    @mock.patch('errata.views.submitter_account_id', return_value=42)
    def test_submitter_details_are_saved_but_not_returned(self, *_mocks):
        response = self._post(
            submitted_by_account_id=42,
            file_1=SimpleUploadedFile('screenshot.txt', b'x'),
        )
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.addCleanup(errata.file_1.delete, save=False)
        self.assertEqual(errata.submitted_by_account_id, 42)
        self.assertTrue(errata.file_1)
        for data in (response.data, self._get(errata.pk)):
            for field in ('submitted_by_account_id', 'file_1', 'file_2'):
                self.assertNotIn(field, data)

    def test_staff_fields_ignored_on_create(self):
        response = self._post(
            status='Completed',
            resolution='Approved',
            resolution_notes='<script>alert(1)</script>',
            archived=True,
        )
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertEqual(errata.status, 'New')
        self.assertIsNone(errata.resolution)
        self.assertIsNone(errata.resolution_notes)
        self.assertFalse(errata.archived)


class ErrataSubmissionThrottleTest(TestCase):
    ENDPOINT = '/apps/cms/api/errata/'

    def setUp(self):
        cache.clear()
        self.book = create_test_book()
        for case in ('Created in Fall', 'Created in Spring'):
            EmailText.objects.create(
                email_case=case,
                email_subject_text='test',
                email_body_text='test',
                notes='test',
            )

    def _post(self, **headers):
        from rest_framework.test import APIClient
        return APIClient().post(
            self.ENDPOINT, {'book': self.book.pk, 'detail': 'A report.'}, headers=headers
        )

    def test_submissions_are_rate_limited_per_ip(self):
        # DRF binds THROTTLE_RATES on the class at import, so override_settings
        # does not reach it; patch the shared rates dict instead.
        from errata.views import ErrataSubmitThrottle
        with mock.patch.dict(
            ErrataSubmitThrottle.THROTTLE_RATES, {'errata_submit': '3/hour'}
        ):
            for _ in range(3):
                self.assertEqual(self._post().status_code, 201)
            self.assertEqual(self._post().status_code, 429)

    def test_client_cannot_dodge_the_limit_with_its_own_forwarded_header(self):
        # "<sent by the client>, <client, from CloudFront>, <CloudFront, from the load balancer>"
        from errata.views import ErrataSubmitThrottle
        with mock.patch.dict(
            ErrataSubmitThrottle.THROTTLE_RATES, {'errata_submit': '3/hour'}
        ):
            statuses = [
                self._post(x_forwarded_for=f'10.0.0.{i}, 203.0.113.9, 130.176.0.{i}').status_code
                for i in range(4)
            ]
            self.assertEqual(statuses, [201, 201, 201, 429])
            other_client = self._post(x_forwarded_for='203.0.113.10, 130.176.0.1')
            self.assertEqual(other_client.status_code, 201)

    def test_reads_are_not_throttled(self):
        from rest_framework.test import APIClient
        client = APIClient()
        for _ in range(5):
            self.assertEqual(client.get(self.ENDPOINT).status_code, 200)


class ErrataSubmitterIdentityTest(TestCase):
    """Public submissions must take the submitter id from the Accounts SSO
    cookie, not the client-supplied field, so identity and the block list are
    server-authoritative."""

    ENDPOINT = '/apps/cms/api/errata/'

    def setUp(self):
        cache.clear()
        self.book = create_test_book()
        for case in ('Created in Fall', 'Created in Spring'):
            EmailText.objects.create(
                email_case=case,
                email_subject_text='test',
                email_body_text='test',
                notes='test',
            )

    def _post(self, client=None, **extra):
        from rest_framework.test import APIClient
        payload = {'book': self.book.pk, 'detail': 'A report.'}
        payload.update(extra)
        return (client or APIClient()).post(self.ENDPOINT, payload)

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'email': 'u@x.co', 'uuid': 'u-1'})
    @mock.patch('errata.views.submitter_account_id', return_value=555)
    @mock.patch('errata.views.posthog_capture')
    def test_account_id_comes_from_cookie_not_body(self, mock_capture, *_mocks):
        response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertEqual(errata.submitted_by_account_id, 555)
        self.assertEqual(mock_capture.call_args.kwargs['account_uuid'], 'u-1')

    @mock.patch('errata.views.submitter_account_id', return_value=None)
    def test_anonymous_when_no_cookie(self, _cookie):
        response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertIsNone(errata.submitted_by_account_id)

    @mock.patch('errata.views.submitter_account_id', return_value=None)
    def test_body_id_is_ignored_even_when_blocked_or_malformed(self, _cookie):
        from errata.models import BlockedUser
        BlockedUser.objects.create(account_id=666, type='Force Block')
        for body_id in (666, 'not-a-number', -1):
            with self.subTest(body_id=body_id):
                response = self._post(submitted_by_account_id=body_id)
                self.assertEqual(response.status_code, 201)
                errata = Errata.objects.get(id=response.data['id'])
                self.assertIsNone(errata.submitted_by_account_id)

    @mock.patch('errata.views.submitter_account_id', return_value=555)
    @mock.patch('errata.views.posthog_capture')
    def test_blocked_cookie_user_is_rejected(self, mock_capture, _cookie):
        from errata.models import BlockedUser
        BlockedUser.objects.create(account_id=555, type='Force Block')
        response = self._post()
        self.assertEqual(response.status_code, 400)
        self.assertIn('privileges', str(response.data['submitted_by_account_id']))
        self.assertFalse(Errata.objects.exists())
        mock_capture.assert_not_called()

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'email': 'u@x.co', 'uuid': 'u-1'})
    @mock.patch('errata.views.submitter_account_id', return_value=555)
    @mock.patch('errata.views.posthog_capture')
    def test_token_caller_keeps_body_id(self, mock_capture, mock_cookie, *_mocks):
        from django.contrib.auth.models import User
        from rest_framework.authtoken.models import Token
        from rest_framework.test import APIClient
        user = User.objects.create(username='tutor-service')
        token = Token.objects.create(user=user)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        response = self._post(client=client, submitted_by_account_id=777)
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertEqual(errata.submitted_by_account_id, 777)
        mock_cookie.assert_not_called()
        self.assertEqual(mock_capture.call_args.kwargs['account_uuid'], 'u-1')


class ErrataSubmitterFromAccountsTest(SSOCookieMixin, TestCase):
    """End to end from a real SSO cookie, which carries a uuid and no account id."""

    ENDPOINT = '/apps/cms/api/errata/'
    UUID = '467cea6c-8159-40b1-90f1-e9b0dc26344c'

    def setUp(self):
        cache.clear()
        self.book = create_test_book()
        for case in ('Created in Fall', 'Created in Spring'):
            EmailText.objects.create(
                email_case=case, email_subject_text='test', email_body_text='test', notes='test')

    def _post(self, **extra):
        from rest_framework.test import APIClient
        client = APIClient()
        client.cookies[SSO_TEST_COOKIE] = self.sso_cookie_for(self.UUID)
        payload = {'book': self.book.pk, 'detail': 'A report.'}
        payload.update(extra)
        return client.post(self.ENDPOINT, payload)

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'email': 'u@x.co', 'uuid': UUID})
    @mock.patch('errata.views.posthog_capture')
    @mock.patch('shared.accounts.requests.get')
    def test_account_id_comes_from_accounts(self, mock_get, *_mocks):
        mock_get.return_value = accounts_response(data={'id': 555, 'uuid': self.UUID})
        response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Errata.objects.get(id=response.data['id']).submitted_by_account_id, 555)

    @mock.patch('errata.views.posthog_capture')
    @mock.patch('shared.accounts.requests.get')
    def test_force_blocked_account_is_rejected(self, mock_get, _capture):
        from errata.models import BlockedUser
        BlockedUser.objects.create(account_id=555, type='Force Block')
        mock_get.return_value = accounts_response(data={'id': 555, 'uuid': self.UUID})
        response = self._post()
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Errata.objects.exists())

    @mock.patch('errata.views.posthog_capture')
    @mock.patch('shared.accounts.requests.get', return_value=accounts_response(status=503))
    def test_accounts_outage_files_anonymously(self, *_mocks):
        with self.assertLogs('errata.views', level='WARNING'):
            response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(Errata.objects.get(id=response.data['id']).submitted_by_account_id)
