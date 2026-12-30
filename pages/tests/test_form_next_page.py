import json

from django.test import TestCase
from wagtail.blocks.struct_block import StructBlockValidationError
from wagtail.models import Page, PageViewRestriction, Site

from pages.models import FlexPage, FormHeadings, GeneralPage, RootPage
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
        cls.general = cls.plain.add_child(instance=GeneralPage(title='General', slug='general', body=[]))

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

    def test_non_flex_pages_keep_their_own_address(self):
        self.save(default=self.plain_child, rules=[
            self.rule(self.general, 'role:student'),
            self.rule(self.home, 'role:admin'),
        ])
        self.assertEqual(self.api()['default'], '/plain/child/')
        self.assertEqual([rule['url'] for rule in self.api()['rules']], ['/general', '/'])

    def test_path_stays_relative_with_a_second_site(self):
        Site.objects.create(hostname='other.example.com', root_page=self.thanks)
        self.save(default=self.nested)
        self.assertEqual(self.api()['default'], '/instructors')

    def assert_left_out(self):
        self.save(default=self.nested, rules=[
            self.rule(self.nested, 'role:student'),
            self.rule(self.plain, 'role:admin'),
        ])
        self.assertEqual(self.api(), {
            'default': None, 'rules': [{'conditions': ['role:admin'], 'url': '/plain/'}]})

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

    def test_flex_body_help_mentions_merge_tags(self):
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_superuser('ed', 'ed@example.com', 'pw'))
        response = self.client.get(f'/admin/pages/{self.thanks.pk}/edit/')
        self.assertContains(response, '{{first_name|there}}')
