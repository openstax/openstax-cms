from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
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

    def test_database_rejects_a_repeated_display_name(self):
        self.role('K12 Teacher')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Role.objects.create(display_name='K12 Teacher', salesforce_name='Faculty')

    def test_migration_renames_all_but_the_oldest_duplicate(self):
        migration = import_module('snippets.migrations.0052_role_unique_role_display_name_per_locale')
        spanish, _created = Locale.objects.get_or_create(language_code='es')
        with connection.schema_editor() as editor:
            editor.remove_constraint(Role, Role._meta.constraints[0])
        long_name = 'x' * 255
        first, second = [Role.objects.create(display_name='Teacher', salesforce_name='Other') for _ in range(2)]
        other_locale = Role.objects.create(display_name='Teacher', salesforce_name='Other', locale=spanish)
        _long, long_copy = [Role.objects.create(display_name=long_name, salesforce_name='Other') for _ in range(2)]
        migration.rename_duplicate_display_names(apps, None)
        for role in (first, second, other_locale, long_copy):
            role.refresh_from_db()
        self.assertEqual(first.display_name, 'Teacher')
        self.assertEqual(second.display_name, f'Teacher (dup {second.pk})')
        self.assertEqual(other_locale.display_name, 'Teacher')
        self.assertEqual(len(long_copy.display_name), 255)
        self.assertTrue(long_copy.display_name.endswith(f'(dup {long_copy.pk})'))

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
