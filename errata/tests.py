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
