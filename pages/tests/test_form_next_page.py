import json

from django.test import TestCase
from wagtail.blocks.struct_block import StructBlockValidationError
from wagtail.models import Page, PageViewRestriction, Site

from books.models import Book, BookIndex
from news.models import NewsArticle, NewsIndex
from openstax.frontend_routes import NEXT_PAGE_TYPES
from pages.models import FlexPage, Folder, FormHeadings, GeneralPage, PartnersPage, RootPage
from pages.models.support import public_path
from pages.shared_blocks import ACCOUNT_AUDIENCE_CHOICES

NOTHING = {'default': None, 'rules': []}


class FormNextPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        root = Page.objects.get(title='Root')
        cls.home = root.add_child(instance=RootPage(title='Home', slug='next-page-home'))
        Site.objects.filter(is_default_site=True).update(root_page=cls.home)
        Site.clear_site_root_paths_cache()
        cls.headings = cls.home.add_child(instance=FormHeadings(
            title='Form Headings', slug='form-headings',
            adoption_intro_heading='a', adoption_intro_description='<p>a</p>',
            interest_intro_heading='i', interest_intro_description='<p>i</p>'))
        cls.thanks = cls.home.add_child(instance=FlexPage(title='Thanks', slug='thanks'))
        # nested, so the tree path differs from the public one
        cls.nested = cls.thanks.add_child(instance=FlexPage(title='Instructors', slug='instructors'))
        cls.plain = cls.home.add_child(instance=Page(title='Plain', slug='plain'))
        cls.plain_child = cls.plain.add_child(instance=Page(title='Child', slug='child'))
        cls.general = cls.plain.add_child(instance=GeneralPage(title='Kinetic', slug='kinetic', body=[]))

    def rule(self, page, *audience, level='', assignable_book=False):
        return {'type': 'rule', 'value': {
            'audience': list(audience), 'level': level,
            'assignable_book': assignable_book, 'page': page.pk}}

    def save(self, default=None, rules=(), form='adoption'):
        setattr(self.headings, f'{form}_next_page', default)
        setattr(self.headings, f'{form}_next_page_rules', json.dumps(list(rules)))
        self.headings.save()

    def api(self, field='adoption_next'):
        response = self.client.get(f'/apps/cms/api/v2/pages/{self.headings.pk}/')
        self.assertNotIn(f'{field}_page', response.json())
        self.assertNotIn(f'{field}_page_rules', response.json())
        return response.json()[field]

    def test_nothing_chosen(self):
        self.assertEqual(self.api(), NOTHING)
        self.assertEqual(self.api('interest_next'), NOTHING)

    def test_forms_are_configured_separately(self):
        self.save(default=self.thanks, form='interest')
        self.assertEqual(self.api('interest_next'), {'default': '/thanks', 'rules': []})
        self.assertEqual(self.api(), NOTHING)

    def test_every_filled_condition_is_its_own_group(self):
        self.save(rules=[self.rule(
            self.thanks, 'role:instructor', 'status:verified', level='level:k12', assignable_book=True)])
        self.assertEqual(self.api()['rules'], [{
            'conditions': ['role:instructor,status:verified', 'level:k12', 'book:assignable'],
            'url': '/thanks'}])

    def test_each_condition_works_alone(self):
        self.save(rules=[
            self.rule(self.thanks, 'role:student'),
            self.rule(self.thanks, level='level:higher_ed'),
            self.rule(self.thanks, assignable_book=True),
        ])
        self.assertEqual([rule['conditions'] for rule in self.api()['rules']],
                         [['role:student'], ['level:higher_ed'], ['book:assignable']])

    def test_stored_rule_without_conditions_is_left_out(self):
        self.save(rules=[self.rule(self.thanks)])
        self.assertEqual(self.api(), NOTHING)

    def rule_errors(self, **conditions):
        block = FormHeadings._meta.get_field('adoption_next_page_rules').stream_block.child_blocks['rule']
        value = block.to_python(self.rule(self.thanks, **conditions)['value'])
        try:
            block.clean(value)
        except StructBlockValidationError as error:
            return list(error.non_block_errors)
        return []

    def test_rule_needs_at_least_one_condition(self):
        self.assertIn('Choose an audience or a level', str(self.rule_errors()))
        self.assertEqual(self.rule_errors(level='level:k12'), [])
        self.assertEqual(self.rule_errors(assignable_book=True), [])

    def test_rule_audience_offers_account_choices_only(self):
        block = FormHeadings._meta.get_field('interest_next_page_rules').stream_block.child_blocks['rule']
        offered = [slug for slug, _label in block.child_blocks['audience'].field.choices]
        self.assertEqual(offered, [slug for slug, _label in ACCOUNT_AUDIENCE_CHOICES])

    def test_rules_keep_their_order_and_join_the_audience(self):
        self.save(default=self.thanks, rules=[
            self.rule(self.nested, 'role:instructor', 'status:verified'),
            self.rule(self.thanks, 'role:anonymous'),
        ])
        self.assertEqual(self.api(), {'default': '/thanks', 'rules': [
            {'conditions': ['role:instructor,status:verified'], 'url': '/instructors'},
            {'conditions': ['role:anonymous'], 'url': '/thanks'},
        ]})

    def add_partners(self, parent=None, slug='partners'):
        return (parent or self.home).add_child(instance=PartnersPage(
            title='Partners', slug=slug, heading='h', description='<p>d</p>'))

    def test_every_allowed_type_publishes_a_path_osweb_opens(self):
        books = self.home.add_child(instance=BookIndex(
            title='Books', slug='books-index', page_description='d',
            dev_standard_1_description='d', dev_standard_2_description='d',
            dev_standard_3_description='d', dev_standard_4_description='d'))
        book = books.add_child(instance=Book(
            title='Physics', slug='physics', description='d', publish_date='2026-01-01', locale=books.locale))
        news = self.home.add_child(instance=NewsIndex(title='Blog', slug='openstax-news'))
        article = news.add_child(instance=NewsArticle(
            title='Hello', slug='hello', date='2026-01-01', heading='h', subheading='s', author='a', body=[]))
        k12 = self.thanks.add_child(instance=FlexPage(title='Math', slug='k12-math'))
        press = self.home.add_child(instance=FlexPage(title='Press', slug='news'))
        expected = {
            self.home: '/', self.nested: '/instructors', self.general: '/kinetic', k12: '/k12/math',
            self.add_partners(): '/partners', book: '/details/books/physics', article: '/blog/hello',
            press: '/press',
        }
        for page, path in expected.items():
            with self.subTest(page=page.slug):
                self.assertEqual(public_path(page), path)

    def test_pages_osweb_cannot_open_are_left_out(self):
        unsupported = [
            self.plain, self.plain_child, self.headings,
            # names osweb routes itself
            self.home.add_child(instance=FlexPage(title='Adoption', slug='adoption')),
            self.home.add_child(instance=GeneralPage(title='Press', slug='press', body=[])),
            self.add_partners(slug='other-partners'),
            self.home.add_child(instance=GeneralPage(title='General', slug='general', body=[])),
        ]
        for page in unsupported:
            with self.subTest(page=page.slug):
                self.save(default=page, rules=[self.rule(page, 'role:student')])
                self.assertEqual(self.api(), NOTHING)

    def test_page_in_a_folder_keeps_its_path(self):
        folder = self.home.add_child(instance=Folder(title='Teach', slug='teach-pages'))
        partners = self.add_partners()
        partners.move(folder, pos='last-child')
        self.assertEqual(public_path(Page.objects.get(pk=partners.pk)), '/partners')

    def test_page_on_another_site_is_left_out(self):
        other = Page.objects.get(title='Root').add_child(instance=RootPage(title='Other', slug='other'))
        elsewhere = other.add_child(instance=FlexPage(title='Elsewhere', slug='elsewhere'))
        Site.objects.create(hostname='other.example.com', root_page=other)
        self.save(default=elsewhere, rules=[self.rule(elsewhere, 'role:student')])
        self.assertEqual(self.api(), NOTHING)

    def test_overlapping_site_roots_use_the_requested_site(self):
        partners = self.add_partners()
        Site.objects.create(hostname='partners.example.com', root_page=partners)
        self.save(default=partners)
        self.assertEqual(self.api()['default'], '/partners')

    def test_without_a_request(self):
        self.assertEqual(public_path(self.nested), '/instructors')

    def test_choosers_offer_only_the_allowed_types(self):
        rule = FormHeadings._meta.get_field('adoption_next_page_rules').stream_block.child_blocks['rule']
        self.assertEqual([model._meta.label for model in rule.child_blocks['page'].target_models], NEXT_PAGE_TYPES)
        panels = FormHeadings.get_edit_handler().get_form_class()
        for name in ('adoption_next_page', 'interest_next_page'):
            offered = panels.base_fields[name].widget.target_models
            self.assertEqual([model._meta.label for model in offered], NEXT_PAGE_TYPES)

    def assert_left_out(self):
        self.save(default=self.nested, rules=[
            self.rule(self.nested, 'role:student'),
            self.rule(self.general, 'role:admin'),
        ])
        self.assertEqual(self.api(), {
            'default': None, 'rules': [{'conditions': ['role:admin'], 'url': '/kinetic'}]})

    def test_unpublished_page_is_left_out(self):
        self.nested.unpublish()
        self.nested.refresh_from_db()
        self.assert_left_out()

    def test_restricted_page_is_left_out(self):
        PageViewRestriction.objects.create(page=self.nested, restriction_type=PageViewRestriction.LOGIN)
        self.assert_left_out()

    def test_page_under_a_restricted_parent_is_left_out(self):
        PageViewRestriction.objects.create(page=self.thanks, restriction_type=PageViewRestriction.LOGIN)
        self.assert_left_out()

    def test_deleted_page_is_left_out(self):
        self.save(default=self.nested, rules=[self.rule(self.nested, 'role:student')])
        self.nested.delete()
        self.headings.refresh_from_db()
        self.assertEqual(self.api(), NOTHING)

    def test_page_outside_every_site_is_left_out(self):
        outside = Page.objects.get(title='Root').add_child(instance=Page(title='Outside', slug='outside'))
        self.save(default=outside)
        self.assertEqual(self.api(), NOTHING)

    def test_crawler_copy_of_form_headings_omits_the_rules(self):
        self.save(rules=[self.rule(self.thanks, 'role:student')])
        response = self.client.get('/form-headings/', HTTP_USER_AGENT='Slackbot-LinkExpanding 1.0')
        self.assertContains(response, 'Form Headings')
        self.assertNotContains(response, 'role:student')

    def test_editor_shows_both_panels(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('ed', 'ed@example.com', 'pw'))
        response = self.client.get(f'/admin/pages/{self.headings.pk}/edit/')
        for text in ('After the adoption form', 'After the interest form', 'K12 pages embed'):
            self.assertContains(response, text)
        self.assertContains(response, 'Form audience sizes in PostHog', count=2)

    def test_flex_body_help_mentions_merge_tags(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('ed', 'ed@example.com', 'pw'))
        response = self.client.get(f'/admin/pages/{self.thanks.pk}/edit/')
        self.assertContains(response, '{{first_name|there}}')
