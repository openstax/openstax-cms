from io import BytesIO

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook
from wagtail.contrib.redirects.models import Redirect

CALCULO = 'https://openstax.org/details/books/cálculo-volumen-1'
SUBJECTS = 'https://openstax.org/subjects'
ROWS = f'from,to\n/old-calculo,{CALCULO}\n/old-books,{SUBJECTS}\n'


class RedirectImportTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('importer', 'i@openstax.org', 'pw'))

    def upload(self, name='redirects.csv', content=ROWS.encode()):
        response = self.client.post(
            reverse('wagtailredirects:start_import'),
            {'import_file': SimpleUploadedFile(name, content)},
        )
        return response.context['form']

    def confirm(self, form, **data):
        return self.client.post(reverse('wagtailredirects:process_import'), {
            'import_file_name': form['import_file_name'].value(),
            'input_format': form['input_format'].value(),
            'from_index': '0', 'to_index': '1', 'permanent': 'on', **data,
        })

    def test_another_worker_can_finish_the_import(self):
        form = self.upload()
        # Each worker has its own memory cache
        cache.clear()

        self.assertRedirects(self.confirm(form), reverse('wagtailredirects:index'))
        self.assertEqual(
            dict(Redirect.objects.values_list('old_path', 'redirect_link')),
            {'/old-calculo': CALCULO, '/old-books': SUBJECTS},
        )

    def test_columns_are_still_there_after_a_mistake(self):
        form = self.upload()
        cache.clear()

        response = self.confirm(form, to_index='')
        self.assertContains(response, 'cálculo-volumen-1')
        self.assertRedirects(
            self.confirm(response.context['form']), reverse('wagtailredirects:index')
        )

    def test_excel_file(self):
        workbook, content = Workbook(), BytesIO()
        for row in ROWS.splitlines():
            workbook.active.append(row.split(','))
        workbook.save(content)

        form = self.upload('redirects.xlsx', content.getvalue())
        self.assertRedirects(self.confirm(form), reverse('wagtailredirects:index'))
        self.assertEqual(Redirect.objects.count(), 2)
