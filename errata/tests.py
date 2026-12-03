from django.test import TestCase
from django.core.cache import cache
from unittest import mock

from django.contrib import admin

from books.constants import RETIRED
from errata.models import Errata, EmailText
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
    def _instance(self, account_id=None):
        return mock.Mock(
            submitted_by_account_id=account_id,
            book_id=1,
            book=mock.Mock(title='Biology 2e'),
            error_type='Typo',
        )

    @mock.patch('errata.models.posthog_capture')
    def test_no_capture_on_update(self, mock_capture):
        from errata.models import capture_errata_submitted
        capture_errata_submitted(sender=None, instance=self._instance(), created=False)
        mock_capture.assert_not_called()

    @mock.patch('errata.models.get_user_info', return_value={'uuid': 'uuid-9', 'email': 'a@b.co'})
    @mock.patch('errata.models.posthog_capture')
    def test_capture_identified_on_create(self, mock_capture, _mock_user):
        from errata.models import capture_errata_submitted
        capture_errata_submitted(sender=None, instance=self._instance(account_id=42), created=True)
        mock_capture.assert_called_once()
        kwargs = mock_capture.call_args.kwargs
        self.assertEqual(kwargs['distinct_id'], 'uuid-9')
        self.assertEqual(kwargs['properties']['form_type'], 'errata')
        self.assertEqual(kwargs['properties']['book'], 'Biology 2e')

    @mock.patch('errata.models.posthog_capture')
    def test_capture_anonymous_when_no_account(self, mock_capture):
        from errata.models import capture_errata_submitted
        capture_errata_submitted(sender=None, instance=self._instance(account_id=None), created=True)
        kwargs = mock_capture.call_args.kwargs
        self.assertIsNone(kwargs['distinct_id'])


class ErrataSubmissionSecurityTest(TestCase):
    """The public submission endpoint is unauthenticated (AllowAny), so it must
    neutralise HTML in submitter text and ignore staff-only workflow fields."""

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

    def test_html_in_detail_is_escaped(self):
        response = self._post(
            detail='Fix this <img src=x onerror="alert(1)"> please.'
        )
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertNotIn('<img', errata.detail)
        self.assertIn('&lt;img', errata.detail)

    def test_inequality_text_round_trips(self):
        # A stray "<" is escaped to "&lt;" so it renders back as "<" for the
        # reader rather than being swallowed as a tag.
        response = self._post(detail='The bound should be x < 3, not x > 3.')
        errata = Errata.objects.get(id=response.data['id'])
        self.assertIn('x &lt; 3', errata.detail)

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

    def _post(self):
        from rest_framework.test import APIClient
        return APIClient().post(
            self.ENDPOINT, {'book': self.book.pk, 'detail': 'A report.'}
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
    @mock.patch('errata.views.get_logged_in_user_id', return_value=555)
    def test_account_id_comes_from_cookie_not_body(self, *_mocks):
        response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertEqual(errata.submitted_by_account_id, 555)

    @mock.patch('errata.views.get_logged_in_user_id', return_value=None)
    def test_anonymous_when_no_cookie(self, _cookie):
        response = self._post(submitted_by_account_id=999999)
        self.assertEqual(response.status_code, 201)
        errata = Errata.objects.get(id=response.data['id'])
        self.assertIsNone(errata.submitted_by_account_id)

    @mock.patch('errata.views.get_logged_in_user_id', return_value=555)
    def test_blocked_cookie_user_is_rejected(self, _cookie):
        from errata.models import BlockedUser
        BlockedUser.objects.create(account_id=555, type='Force Block')
        response = self._post()
        self.assertEqual(response.status_code, 400)
        self.assertIn('privileges', str(response.data['submitted_by_account_id']))
        self.assertFalse(Errata.objects.exists())

    @mock.patch('errata.models.send_mail')
    @mock.patch('errata.models.get_user_info', return_value={'email': 'u@x.co', 'uuid': 'u-1'})
    @mock.patch('errata.views.get_logged_in_user_id', return_value=555)
    def test_token_caller_keeps_body_id(self, mock_cookie, *_mocks):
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
