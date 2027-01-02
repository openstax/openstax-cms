import datetime

from django.core.files.base import ContentFile
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from wagtail.documents.models import Document
from wagtail.models import Page, Site

from books.models import Book, BookFacultyResources, BookIndex, BookStudentResources, BookSubjects
from openstax.functions import build_document_url, reuse_default_site
from pages.models import RootPage
from pages.table_sources import resolve_book_resources
from snippets.models import ErrataContent, FacultyResource, StudentResource, Subject

API = '/apps/cms/api/'


class QueryCountTests(TestCase):
    """More books, or more resources on a book, must not mean more queries."""

    @classmethod
    def setUpTestData(cls):
        home = Page.objects.get(title='Root').add_child(instance=RootPage(title='Home', slug='query-home'))
        cls.index = home.add_child(instance=BookIndex(
            title='Books', page_description='-', dev_standard_1_description='-', dev_standard_2_description='-',
            dev_standard_3_description='-', dev_standard_4_description='-'))
        Site.objects.filter(is_default_site=True).update(root_page=home)
        cls.subject = Subject.objects.create(name='Science')
        for state in ('live', 'retired'):
            ErrataContent.objects.create(book_state=state, content='Report errata')
        cls.book = cls.add_book('first')

    @classmethod
    def add_document(cls, name):
        return Document.objects.create(title=name, file=ContentFile(b'x', name=f'{name}.pdf'))

    @classmethod
    def add_book(cls, slug):
        document = cls.add_document(slug)
        book = cls.index.add_child(instance=Book(
            title=slug, slug=slug, cnx_id='031da8d3-b525-429c-80cf-6c8ed997733a', description='-',
            cover=document, title_image=document, pdf=document, publish_date=datetime.date.today(), locale=cls.index.locale,
            license_name='Creative Commons Attribution License', book_state='live'))
        BookSubjects.objects.create(book_subject=book, subject=cls.subject)
        cls.add_resources(book, slug)
        return book

    @classmethod
    def add_resources(cls, book, name):
        BookFacultyResources.objects.create(
            book_faculty_resource=book, link_document=cls.add_document(f'{name}-faculty'),
            resource=FacultyResource.objects.create(heading=f'{name} faculty'))
        BookStudentResources.objects.create(
            book_student_resource=book, link_document=cls.add_document(f'{name}-student'),
            resource=StudentResource.objects.create(heading=f'{name} student'))

    def count(self, call):
        call()  # fills Wagtail's and Django's own caches
        with CaptureQueriesContext(connection) as queries:
            result = call()
        return len(queries), result

    def get(self, url):
        response = self.client.get(API + url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def assert_flat(self, call, grow):
        before, _ = self.count(call)
        grow()
        after, result = self.count(call)
        self.assertEqual(before, after)
        return result

    def add_books(self):
        for slug in ('second', 'third', 'fourth'):
            self.add_book(slug)

    def test_book_listing(self):
        fields = 'title,locale,cover_url,high_resolution_pdf_url,book_subjects,book_faculty_resources'
        data = self.assert_flat(
            lambda: self.get(f'v2/pages/?type=books.Book&fields={fields}'), self.add_books)
        self.assertEqual(len(data['items']), 4)
        self.assertEqual(data['items'][3]['book_subjects'][0]['subject_name'], 'Science')
        self.assertEqual(data['items'][3]['book_faculty_resources'][0]['resource_heading'], 'fourth faculty')

    def test_book_index(self):
        data = self.assert_flat(lambda: self.get(f'v2/pages/{self.index.pk}/'), self.add_books)
        self.assertEqual(len(data['books']), 4)

    def test_book_page(self):
        data = self.assert_flat(
            lambda: self.get(f'v2/pages/{self.book.pk}/'), lambda: self.add_resources(self.book, 'more'))
        self.assertEqual(len(data['book_student_resources']), 2)

    def test_book_page_loads_its_resources_once(self):
        with CaptureQueriesContext(connection) as queries:
            self.get(f'v2/pages/{self.book.pk}/')
        loads = [query for query in queries if 'FROM "books_bookfacultyresources"' in query['sql']]
        self.assertEqual(len(loads), 1)

    def test_book_resources_endpoint(self):
        data = self.assert_flat(
            lambda: self.get('books/resources/?slug=first'), lambda: self.add_resources(self.book, 'more'))
        self.assertEqual(len(data['book_faculty_resources']), 2)

    def test_resources_table(self):
        config = {'columns': [{'field': 'heading'}], 'resource_type': 'all'}
        data = self.assert_flat(lambda: resolve_book_resources(config), self.add_books)
        self.assertEqual(len(data['rows']), 8)


class DefaultSiteTests(TestCase):
    def test_site_is_looked_up_once_inside_the_block(self):
        with self.assertNumQueries(1), reuse_default_site():
            build_document_url('/documents/1/a.pdf')
            build_document_url('/documents/2/b.pdf')

    def test_a_changed_site_shows_up_next_time(self):
        with reuse_default_site():
            build_document_url('/documents/1/a.pdf')
        Site.objects.filter(is_default_site=True).update(hostname='changed.org', port=8000)
        with reuse_default_site():
            self.assertIn('changed.org', build_document_url('/documents/1/a.pdf'))
