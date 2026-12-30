from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import RequestFactory, SimpleTestCase, TestCase
from wagtail.models import Page

from pages.merge_tags import FLEX_PAGE_TAGS, FORM_HEADING_TAGS, unusable_tags
from pages.models import FlexPage, FormHeadings, GeneralPage, RootPage


class UnusableTagsTests(SimpleTestCase):
    def test_accepts_what_the_site_fills_in(self):
        text = '<p>{{first_name}} {{ last_name }} {{school|your school}} {{books|Texas A&amp;M}} { x }</p>'
        self.assertEqual(unusable_tags(text, FLEX_PAGE_TAGS), [])

    def test_angle_brackets_in_a_fallback_are_only_text(self):
        self.assertEqual(unusable_tags('<p>{{school|Grades &lt; 12}}</p>', FLEX_PAGE_TAGS), [])
        self.assertEqual(unusable_tags('{{school|Grades < 12 > 6}}', FLEX_PAGE_TAGS), [])
        self.assertEqual(unusable_tags('<p>{{school|a <b>big</b> school}}</p>', FLEX_PAGE_TAGS),
                         ['{{school|a big school}}'])

    def test_reports_typos_split_tags_and_tags_not_offered_here(self):
        text = '{{firstname|there}} {{first<b>_name</b>}} {{books}} {{firstname|there}} {{}}'
        self.assertEqual(
            unusable_tags(text, FORM_HEADING_TAGS), ['{{firstname|there}}', '{{first_name}}', '{{books}}', '{{}}'])

    def test_looks_inside_nested_blocks_but_not_raw_html(self):
        body = [
            {'type': 'html', 'value': '<b>{{mustache}}</b>'},
            {'type': 'section', 'value': {'content': [
                {'type': 'text', 'value': '<p>{{nope}}</p>'}, {'type': 'html', 'value': '{{mustache}}'}]}},
        ]
        self.assertEqual(unusable_tags(body, FLEX_PAGE_TAGS), ['{{nope}}'])


class MergeTagEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = Page.objects.get(title='Root').add_child(instance=RootPage(title='Home', slug='merge-home'))
        cls.flex = cls.root.add_child(instance=FlexPage(title='Thanks', slug='thanks', body=[]))
        cls.user = get_user_model().objects.create_superuser('ed', 'ed@example.com', 'pw')

    def warnings(self, page, method='post'):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from pages.wagtail_hooks import warn_about_merge_tags
        request = getattr(RequestFactory(), method)('/')
        request.session = {}
        request._messages = FallbackStorage(request)
        warn_about_merge_tags(request, page)
        return [str(message) for message in get_messages(request)]

    def test_flex_page_offers_every_tag(self):
        self.client.force_login(self.user)
        response = self.client.get(f'/admin/pages/{self.flex.pk}/edit/')
        self.assertContains(response, 'pages/js/merge_tags.js')
        self.assertContains(response, 'data-merge-tags', count=1)
        self.assertContains(response, '&quot;books&quot;')

    def test_form_headings_leaves_out_books(self):
        headings = self.root.add_child(instance=FormHeadings(
            title='Form Headings', slug='form-headings', adoption_intro_heading='a', adoption_intro_description='a',
            interest_intro_heading='i', interest_intro_description='i'))
        self.client.force_login(self.user)
        response = self.client.get(f'/admin/pages/{headings.pk}/edit/')
        self.assertContains(response, 'data-merge-tags', count=3)
        self.assertNotContains(response, '&quot;books&quot;')
        headings.interest_intro_description = '<p>{{books}}</p>'
        self.assertIn('{{books}}', self.warnings(headings)[0])

    def test_warns_about_a_flex_page_tag_the_site_does_not_know(self):
        page = FlexPage(title='x', body=[('section', {'content': [('text', '<p>{{firstname}}</p>')], 'config': []})])
        [warning] = self.warnings(page)
        self.assertIn("fill in {{firstname}}.", warning)
        self.assertEqual(self.warnings(page, 'get'), [])
        self.assertEqual(self.warnings(self.flex), [])

    def test_ignores_other_page_types(self):
        self.assertEqual(self.warnings(GeneralPage(title='x', body=[('heading', '{{nope}}')])), [])
