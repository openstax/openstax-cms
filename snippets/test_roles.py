from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Locale
from wagtail.test.utils import WagtailTestUtils
from wagtail_transfer.locators import get_locator_for_model

from snippets.models import Role


class RoleTests(WagtailTestUtils, TestCase):
    def role(self, display_name, **fields):
        fields.setdefault('salesforce_name', 'Instructor')
        role = Role(display_name=display_name, **fields)
        role.full_clean()
        role.save()
        return role

    def test_api_publishes_the_level_or_an_empty_string(self):
        teacher = self.role('K12 Teacher', level='k12')
        other = self.role('Other', salesforce_name='Other')
        response = self.client.get('/apps/cms/api/snippets/roles/?format=json')
        self.assertEqual(response.json(), [
            {'id': teacher.pk, 'display_name': 'K12 Teacher', 'salesforce_name': 'Instructor', 'level': 'k12'},
            {'id': other.pk, 'display_name': 'Other', 'salesforce_name': 'Other', 'level': ''},
        ])

    def test_two_roles_can_share_a_salesforce_name(self):
        self.role('Higher Education Instructor', level='higher_ed')
        self.role('K12 Teacher', level='k12')
        self.assertEqual(Role.objects.filter(salesforce_name='Instructor').count(), 2)

    def test_display_name_is_unique_within_a_locale(self):
        role = self.role('K12 Teacher')
        with self.assertRaisesMessage(ValidationError, 'already has this display name'):
            self.role('K12 Teacher')
        role.full_clean()
        spanish, _created = Locale.objects.get_or_create(language_code='es')
        self.role('K12 Teacher', locale=spanish)

    def test_transfer_tells_apart_roles_that_share_a_salesforce_name(self):
        self.role('Higher Education Instructor')
        teacher = self.role('K12 Teacher')
        locator = get_locator_for_model(Role)
        uid = locator.get_uid_for_local_id(teacher.pk)
        self.assertEqual(uid, ('K12 Teacher', settings.LANGUAGE_CODE[:2]))
        self.assertEqual(locator.find(uid), teacher)

    def test_admin_rejects_a_repeated_display_name_and_lists_the_level(self):
        self.login()
        self.role('K12 Teacher', level='k12')
        response = self.client.post(reverse('wagtailsnippets_snippets_role:add'), {
            'display_name': 'K12 Teacher', 'salesforce_name': 'Instructor', 'level': ''})
        self.assertContains(response, 'already has this display name')
        self.assertEqual(Role.objects.count(), 1)
        listing = self.client.get(reverse('wagtailsnippets_snippets_role:list')).content.decode()
        self.assertRegex(listing, r'<td[^>]*>\s*K12\s*</td>')
