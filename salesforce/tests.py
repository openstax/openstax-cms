import datetime
import vcr
import json
from unittest.mock import patch

from django.core.management import call_command
from django.test import LiveServerTestCase, TestCase, Client
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.conf import settings
from django.utils import timezone

from books.models import BookIndex, Book
from donations.models import ThankYouNote
from pages.models import FlexPage, RootPage
from salesforce.models import SalesforceSettings, MapBoxDataset, Partner, AdoptionOpportunityRecord, SalesforceForms, School, ResourceDownload
from salesforce.management.commands.update_opportunities import Command as UpdateOpportunitiesCommand
from salesforce.salesforce import Salesforce as SF
from salesforce.serializers import PartnerSerializer
from simple_salesforce.exceptions import SalesforceMalformedRequest

from rest_framework import status
from rest_framework.test import APITestCase

from wagtail.test.utils import WagtailPageTestCase
from wagtail.models import Page, Revision
from wagtail.documents.models import Document


from shared.test_utilities import mock_user_login


def redact_sensitive_info(request):
    # Check if the request has a body
    if request.body:
        # Decode the body to a string for manipulation
        body = request.body.decode('utf-8')

        # Replace the specific sensitive value
        body = body.replace(settings.SALESFORCE['password'], "")
        body = body.replace(settings.SALESFORCE['security_token'], "")
        body = body.replace(settings.SALESFORCE['username'], "")

        # Encode the body back to bytes
        request.body = body.encode('utf-8')

    return request


openstax_vcr = vcr.VCR(
    record_mode='once',
    filter_headers=['Authorization', 'uri', 'body'],
    before_record_request=redact_sensitive_info

)


class PartnerTest(APITestCase, TestCase):

    def setUp(self):
        with openstax_vcr.use_cassette('fixtures/vcr_cassettes/partners.yaml'):
            call_command('update_partners')
        for partner in Partner.objects.all():
            partner.visible_on_website = True
            partner.save()

    def test_did_update_partners(self):
        self.assertGreater(Partner.objects.all().count(), 0)

    def test_partners_api_get_all_partners(self):
        response = self.client.get('/apps/cms/api/salesforce/partners/', format='json')
        partners = Partner.objects.all()
        serializer = PartnerSerializer(partners, many=True)
        self.assertEqual(response.data, serializer.data)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_partners_api_get_one_partner(self):
        random_partner = Partner.objects.order_by("?").first()
        response = self.client.get('/apps/cms/api/salesforce/partners/{}/'.format(random_partner.pk), format='json')
        serializer = PartnerSerializer(random_partner)
        self.assertEqual(response.data, serializer.data)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_partners_api_leaves_out_internal_fields(self):
        partner = Partner.objects.first()
        partner.lead_sharing = True
        partner.partner_status = 'Needs Payment'
        partner.save()
        internal_fields = {
            'salesforce_id', 'account_id', 'partner_sf_account_id',
            'partner_status', 'lead_sharing', 'equity_rating',
        }

        listed = self.client.get('/apps/cms/api/salesforce/partners/', format='json').data
        detail = self.client.get('/apps/cms/api/salesforce/partners/{}/'.format(partner.pk), format='json').data

        for data in (*listed, detail):
            self.assertEqual(set(), internal_fields & set(data))

    def test_partners_api_leaves_out_partners_without_a_level(self):
        partner = Partner.objects.first()

        for level in (None, ''):
            with self.subTest(level=level):
                partner.partnership_level = level
                partner.save()

                listed = self.client.get('/apps/cms/api/salesforce/partners/', format='json').data
                detail = self.client.get('/apps/cms/api/salesforce/partners/{}/'.format(partner.pk), format='json')

                self.assertNotIn(partner.pk, [p['id'] for p in listed])
                self.assertEqual(status.HTTP_404_NOT_FOUND, detail.status_code)

    def test_partners_invalid_partner(self):
        invalid_partner_id = Partner.objects.order_by("id").last().id + 1
        response = self.client.get('/apps/cms/api/salesforce/partners/{}/'.format(invalid_partner_id), format='json')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_sync_clears_the_partners_api_and_page_caches(self):
        command = 'salesforce.management.commands.update_partners'
        with openstax_vcr.use_cassette('fixtures/vcr_cassettes/partners.yaml'), \
                patch(f'{command}.invalidate_cloudfront_caches') as invalidate, \
                patch(f'{command}.request_page_invalidation') as request_page:
            call_command('update_partners')

        invalidate.assert_called_once_with('salesforce/partners')
        request_page.assert_called_once_with()

    def test_sync_populates_renamed_assignment_outside_resources_field(self):
        # Salesforce's own field name (Assignment_outside_resources__c) was always
        # spelled correctly; only the Django field had the typo, now fixed.
        self.assertTrue(Partner.objects.filter(assignment_outside_resources=True).exists())


class SalesforceTest(LiveServerTestCase, WagtailPageTestCase):

    def setUp(self):
        mock_user_login()

    def create_salesforce_setting(self, username="test", password="test", security_token="test",
                                                     sandbox=True):
        return SalesforceSettings.objects.create(username=username, password=password, security_token=security_token,
                                                     sandbox=sandbox)

    def test_salesforce_setting_creation(self):
        setting = self.create_salesforce_setting()
        self.assertTrue(isinstance(setting, SalesforceSettings))
        self.assertEqual(setting.__str__(), setting.username)

    def test_can_only_create_one_instance(self):
        setting1 = self.create_salesforce_setting()
        with self.assertRaises(ValidationError):
            self.create_salesforce_setting(username="test2", password="test2", security_token="test2", sandbox=False)

    def test_database_query(self):
        with openstax_vcr.use_cassette('fixtures/vcr_cassettes/contact.yaml'):
            sf = SF()
            contact_info = sf.query("SELECT Id FROM Contact LIMIT 1")
            self.assertIsNot(contact_info, None)

    def test_salesforce_forms_no_debug(self):
        form = SalesforceForms(oid='thisisanoid', posting_url='https://nowhereto.salesforce.com/nothing')
        form.save()
        response = self.client.get('/apps/cms/api/salesforce/forms/?format=json')
        self.assertIn(b"thisisanoid", response.content)

    def test_salesforce_forms_debug_validation_error(self):
        form = SalesforceForms(oid='thisisanoid', posting_url='https://nowhereto.salesforce.com/nothing', debug=True)
        try:
            form.save()
        except ValidationError as e:
            self.assertTrue('debug_email' in e.message_dict)


class MapboxTest(TestCase):
    def create_mapbox_setting(self, name="test", tileset_id="test", style_url="test"):
        return MapBoxDataset.objects.create(name=name, tileset_id=tileset_id, style_url=style_url)
    
    def test_mapbox_setting_creation(self):
        setting = self.create_mapbox_setting()
        self.assertTrue(isinstance(setting, MapBoxDataset))
        self.assertEqual(setting.__str__(), setting.name)


class UpdateSchoolsCommandTest(TestCase):
    def sf_school(self, **overrides):
        school = {
            'Id': '001duplicate',
            'Name': 'Salesforce School',
            'Phone': '555-1212',
            'Website': 'https://example.edu',
            'Type': 'College',
            'Industry': 'HE',
            'School_Location__c': 'Urban',
            'Students_Current_Year__c': '123',
            'Total_School_Enrollment__c': '4567',
            'BillingCountry': 'United States',
            'BillingStreet': '123 Main St',
            'BillingCity': 'Houston',
            'BillingState': 'TX',
            'BillingPostalCode': '77030',
            'BillingLatitude': '29.720',
            'BillingLongitude': '-95.397',
            'Research_Agreement_Start_Date__c': datetime.date(2026, 1, 1),
            'Research_Agreement_End_Date__c': datetime.date(2026, 12, 31),
        }
        school.update(overrides)
        return school

    def setUp(self):
        module = 'salesforce.management.commands.update_schools.'
        self.salesforce = self.start_patch(module + 'Salesforce')
        self.salesforce.return_value.__exit__.return_value = False
        self.sf = self.salesforce.return_value.__enter__.return_value
        self.invalidate_pages = self.start_patch(module + 'request_page_invalidation')

    def start_patch(self, target):
        patcher = patch(target)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def sync_recent(self, *accounts):
        self.sf.query_all.return_value = {'records': [
            self.sf_school(**{'IsDeleted': False, **account}) for account in accounts]}
        call_command('update_schools', '--days=3')

    def test_recent_sync_reads_changed_and_deleted_accounts(self):
        self.sync_recent()
        query = self.sf.query_all.call_args
        self.assertIn('WHERE SystemModstamp >= LAST_N_DAYS:3', query.args[0])
        self.assertTrue(query.kwargs['include_deleted'])
        self.sf.bulk.Account.query.assert_not_called()

    def test_recent_sync_updates_and_creates_schools_and_leaves_the_rest(self):
        changed = School.objects.create(salesforce_id='001changed', name='Old name')
        untouched = School.objects.create(salesforce_id='001untouched', name='Untouched')

        self.sync_recent(
            {'Id': '001changed', 'Name': 'New name', 'Research_Agreement_Start_Date__c': '2026-12-01',
             'Research_Agreement_End_Date__c': None},
            {'Id': '001new', 'Name': 'New school', 'Industry': 'K12'},
        )

        changed.refresh_from_db()
        self.assertEqual(changed.name, 'New name')
        self.assertEqual(changed.research_agreement_start_date, datetime.date(2026, 12, 1))
        self.assertIsNone(changed.research_agreement_end_date)
        self.assertTrue(School.objects.filter(salesforce_id='001new').exists())
        self.assertTrue(School.objects.filter(pk=untouched.pk).exists())

    def test_recent_sync_removes_deleted_accounts_and_ones_that_are_not_schools(self):
        for salesforce_id in ('001merged', '001company', '001home'):
            School.objects.create(salesforce_id=salesforce_id, name=salesforce_id)

        self.sync_recent(
            {'Id': '001merged', 'IsDeleted': True},
            {'Id': '001company', 'Industry': 'Other'},
            {'Id': '001neverhere', 'Industry': None},
            {'Id': '001home', 'Name': 'Find Me A Home', 'Industry': None},
        )

        self.assertEqual(list(School.objects.values_list('salesforce_id', flat=True)), ['001home'])

    def linked_page(self, school):
        page = FlexPage(title='District portal', slug='district-portal', school=school)
        Page.objects.get(title='Root').add_child(instance=page)
        page.save_revision().publish()
        return page

    def test_page_linked_to_a_merged_school_moves_to_the_surviving_one(self):
        merged = School.objects.create(salesforce_id='001merged', name='Merged')
        page = self.linked_page(merged)
        self.sf.query.side_effect = [
            {'records': [{'IsDeleted': True, 'MasterRecordId': '001survivor'}]},
            {'records': [{'IsDeleted': False, 'MasterRecordId': None}]},
        ]

        self.sync_recent({'Id': '001merged', 'IsDeleted': True}, {'Id': '001survivor'})

        page = FlexPage.objects.get(pk=page.pk)
        self.assertEqual(page.school.salesforce_id, '001survivor')
        self.assertEqual(page.get_latest_revision_as_object().school, page.school)

    def test_draft_only_link_moves_without_changing_the_live_page(self):
        merged = School.objects.create(salesforce_id='001merged', name='Merged')
        survivor = School.objects.create(salesforce_id='001survivor', name='Survivor')
        page = self.linked_page(None)
        page.school = merged
        page.save_revision()
        self.sf.query.side_effect = [
            {'records': [{'IsDeleted': True, 'MasterRecordId': '001survivor'}]},
            {'records': [{'IsDeleted': False, 'MasterRecordId': None}]},
        ]

        self.sync_recent({'Id': '001merged', 'IsDeleted': True})

        page = FlexPage.objects.get(pk=page.pk)
        self.assertIsNone(page.school)
        self.assertEqual(page.get_latest_revision_as_object().school, survivor)

    def scheduled_then_unlinked_page(self, school):
        page = FlexPage.objects.get(pk=self.linked_page(None).pk)
        page.school = school
        page.go_live_at = timezone.now() + datetime.timedelta(days=1)
        scheduled = page.save_revision()
        scheduled.publish()
        page = FlexPage.objects.get(pk=page.pk)
        page.school = None
        page.go_live_at = None
        page.save_revision()
        scheduled.refresh_from_db()
        self.assertIsNotNone(scheduled.approved_go_live_at)
        self.assertIsNone(FlexPage.objects.get(pk=page.pk).school)
        return page, scheduled

    def test_scheduled_revision_behind_an_unlinked_draft_moves(self):
        merged = School.objects.create(salesforce_id='001merged', name='Merged')
        survivor = School.objects.create(salesforce_id='001survivor', name='Survivor')
        page, scheduled = self.scheduled_then_unlinked_page(merged)
        self.sf.query.side_effect = [
            {'records': [{'IsDeleted': True, 'MasterRecordId': '001survivor'}]},
            {'records': [{'IsDeleted': False, 'MasterRecordId': None}]},
        ]

        self.sync_recent({'Id': '001merged', 'IsDeleted': True})

        scheduled.refresh_from_db()
        self.assertEqual(scheduled.as_object().school, survivor)
        self.assertIsNone(FlexPage.objects.get(pk=page.pk).get_latest_revision_as_object().school)

    def test_lost_school_is_reported_for_a_scheduled_revision_but_not_an_old_one(self):
        capture_message = self.start_patch('salesforce.management.commands.update_schools.capture_message')
        for go_live, reported in ((timezone.now(), 1), (None, 0)):
            with self.subTest(scheduled=bool(go_live)):
                capture_message.reset_mock()
                gone = School.objects.create(salesforce_id='001gone', name='Gone')
                page, scheduled = self.scheduled_then_unlinked_page(gone)
                Revision.objects.filter(pk=scheduled.pk).update(approved_go_live_at=go_live)
                self.sf.query.side_effect = [{'records': [{'IsDeleted': True, 'MasterRecordId': None}]}]

                self.sync_recent({'Id': '001gone', 'IsDeleted': True})

                self.assertEqual(capture_message.call_count, reported)
                page.delete()

    def test_linked_school_with_no_survivor_is_reported(self):
        capture_message = self.start_patch('salesforce.management.commands.update_schools.capture_message')
        cases = {
            'deleted outright': ({'IsDeleted': True}, {'IsDeleted': True, 'MasterRecordId': None}),
            'no longer a school': ({'Industry': 'Other'}, {'IsDeleted': False, 'MasterRecordId': None}),
        }
        for case, (account, lookup) in cases.items():
            with self.subTest(case):
                capture_message.reset_mock()
                page = self.linked_page(School.objects.create(salesforce_id='001gone', name='Gone'))
                self.sf.query.side_effect = [{'records': [lookup]}]

                self.sync_recent({'Id': '001gone', **account})

                page = FlexPage.objects.get(pk=page.pk)
                self.assertIsNone(page.school)
                capture_message.assert_called_once()
                self.assertIn(str(page.pk), capture_message.call_args.args[0])
                page.delete()

    def test_every_sync_clears_the_page_cache(self):
        self.sync_recent()
        self.invalidate_pages.assert_called_once_with()

    def test_salesforce_failure_changes_nothing(self):
        School.objects.create(salesforce_id='001school', name='School')
        self.sf.query_all.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            call_command('update_schools', '--days=3')
        self.assertEqual(School.objects.count(), 1)
        self.invalidate_pages.assert_not_called()

    def test_full_sync_removes_schools_missing_from_salesforce(self):
        School.objects.create(salesforce_id='001gone', name='Gone')
        self.sf.bulk.Account.query.return_value = [[self.sf_school(Id='001a')], [self.sf_school(Id='001b')]]
        call_command('update_schools')
        self.assertEqual(
            set(School.objects.values_list('salesforce_id', flat=True)), {'001a', '001b'})

    def test_update_schools_updates_first_duplicate_salesforce_id(self):
        first_school = School.objects.create(salesforce_id='001duplicate', name='First duplicate')
        second_school = School.objects.create(salesforce_id='001duplicate', name='Second duplicate')

        self.sf.bulk.Account.query.return_value = [[self.sf_school()]]

        call_command('update_schools')

        first_school.refresh_from_db()
        second_school.refresh_from_db()
        self.assertEqual(first_school.name, 'Salesforce School')
        self.assertEqual(second_school.name, 'Second duplicate')
        self.assertEqual(School.objects.filter(salesforce_id='001duplicate').count(), 2)


class SyncSalesforceBookNamesCommandTest(TestCase):
    @patch('salesforce.management.commands.sync_salesforce_book_names.Salesforce')
    def test_sync_salesforce_book_names(self, salesforce):
        from salesforce.models import SalesforceBookName
        sf = salesforce.return_value.__enter__.return_value
        sf.query_all.return_value = {'records': [
            {'Id': 'a0Z000001', 'Name': 'University Physics', 'Official_Name__c': 'University Physics (Calculus)'},
            {'Id': 'a0Z000002', 'Name': 'College Algebra', 'Official_Name__c': 'College Algebra'},
        ]}

        call_command('sync_salesforce_book_names')

        self.assertEqual(SalesforceBookName.objects.count(), 2)
        self.assertEqual(
            SalesforceBookName.objects.get(salesforce_id='a0Z000001').official_name,
            'University Physics (Calculus)')

        # Idempotent + updates in place (no duplicates on re-run)
        sf.query_all.return_value = {'records': [
            {'Id': 'a0Z000001', 'Name': 'University Physics', 'Official_Name__c': 'University Physics 2e'},
        ]}
        call_command('sync_salesforce_book_names')
        self.assertEqual(SalesforceBookName.objects.count(), 2)
        self.assertEqual(
            SalesforceBookName.objects.get(salesforce_id='a0Z000001').official_name,
            'University Physics 2e')


class UpdateResourceDownloadsCommandTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        root_page = Page.objects.get(title="Root")
        homepage = RootPage(title="Hello World", slug="hello-world")
        root_page.add_child(instance=homepage)
        book_index = BookIndex(title="Book Index",
                               page_description="Test",
                               dev_standard_1_description="Test",
                               dev_standard_2_description="Test",
                               dev_standard_3_description="Test",
                               dev_standard_4_description="Test",
                               )
        homepage.add_child(instance=book_index)
        with open("pages/static/images/openstax.png", 'rb') as image_file:
            image_content = image_file.read()
        test_image = SimpleUploadedFile(name='openstax.png', content=image_content)
        test_doc = Document.objects.create(title='Test Doc', file=test_image)
        book = Book(title="University Physics",
                    slug="university-physics",
                    cnx_id='031da8d3-b525-429c-80cf-6c8ed997733a',
                    salesforce_book_id='',
                    salesforce_abbreviation='UPhysics',
                    description="Test Book",
                    cover=test_doc,
                    title_image=test_doc,
                    publish_date=datetime.date.today(),
                    locale=root_page.locale
                    )
        book_index.add_child(instance=book)
        cls.book = book

    def make_download(self, account_uuid, **overrides):
        fields = {
            'book': self.book,
            'account_uuid': account_uuid,
            'last_access': timezone.now(),
            'resource_name': 'Instructor Answer Guide',
            'source': '/k12/subjects/math',
        }
        fields.update(overrides)
        return ResourceDownload.objects.create(**fields)

    @patch('salesforce.management.commands.update_resource_downloads.Salesforce')
    def test_sends_the_page_path_and_the_account_uuid(self, salesforce):
        sf = salesforce.return_value.__enter__.return_value
        self.make_download('310bb96b-0df8-4d10-a759-c7d366c1f524', source='/dual-credit')

        call_command('update_resource_downloads')

        sent = sf.bulk.Resource__c.insert.call_args[0][0]
        self.assertEqual(1, len(sent))
        self.assertEqual('/dual-credit', sent[0]['Source__c'])
        # What the Salesforce flow matches a student on.
        self.assertEqual('310bb96b-0df8-4d10-a759-c7d366c1f524', sent[0]['Accounts_UUID__c'])

    @patch('salesforce.management.commands.update_resource_downloads.Salesforce')
    def test_sends_a_student_download_that_has_no_contact(self, salesforce):
        sf = salesforce.return_value.__enter__.return_value
        self.make_download('310bb96b-0df8-4d10-a759-c7d366c1f525', contact_id=None)

        call_command('update_resource_downloads')

        sent = sf.bulk.Resource__c.insert.call_args[0][0]
        self.assertEqual(1, len(sent))
        self.assertIsNone(sent[0]['Contact__c'])

    @patch('salesforce.management.commands.update_resource_downloads.Salesforce')
    def test_sends_the_role_of_the_person_who_downloaded(self, salesforce):
        sf = salesforce.return_value.__enter__.return_value
        self.make_download('310bb96b-0df8-4d10-a759-c7d366c1f527', role='instructor')

        call_command('update_resource_downloads')

        sent = sf.bulk.Resource__c.insert.call_args[0][0]
        self.assertEqual('instructor', sent[0]['Role__c'])

    @patch('salesforce.management.commands.update_resource_downloads.Salesforce')
    def test_needs_no_salesforce_query_to_build_the_batch(self, salesforce):
        sf = salesforce.return_value.__enter__.return_value
        self.make_download('310bb96b-0df8-4d10-a759-c7d366c1f526')

        call_command('update_resource_downloads')

        sf.query_all.assert_not_called()


class SyncThankYouNotesCommandTest(TestCase):
    def setUp(self):
        School.objects.create(name='Find Me A Home', salesforce_id='001findme')

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_unusable_note_messages_are_deleted_without_salesforce_create(self, salesforce, capture_exception):
        short_note = ThankYouNote.objects.create(
            thank_you_note='ty',
            first_name='Jess',
            last_name='Drew',
            institution='Rice University',
            contact_email_address='jess@example.com',
            source='PDF download',
        )
        whitespace_note = ThankYouNote.objects.create(
            thank_you_note='     ',
            first_name='Taylor',
            last_name='Reader',
            institution='Rice University',
            contact_email_address='taylor@example.com',
            source='PDF download',
        )

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.side_effect = SalesforceMalformedRequest(
            'https://example.my.salesforce.com/services/data/v59.0/sobjects/Thank_You_Note__c/',
            400,
            'Thank_You_Note__c',
            b'[{"message":"Message is required","errorCode":"REQUIRED_FIELD_MISSING","fields":["Message__c"]}]',
        )

        call_command('sync_thank_you_notes')

        sf.Thank_You_Note__c.create.assert_not_called()
        capture_exception.assert_not_called()
        self.assertFalse(ThankYouNote.objects.filter(pk=short_note.pk).exists())
        self.assertFalse(ThankYouNote.objects.filter(pk=whitespace_note.pk).exists())

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_short_note_from_known_user_is_kept_and_synced_with_account_uuid(self, salesforce, capture_exception):
        account_uuid = '11111111-1111-1111-1111-111111111111'
        signal_note = ThankYouNote.objects.create(
            thank_you_note='ty',
            first_name='Jess',
            last_name='Drew',
            institution='Rice University',
            contact_email_address='jess@example.com',
            source='PDF download',
            account_uuid=account_uuid,
        )

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.return_value = {'id': 'a01signal'}

        call_command('sync_thank_you_notes')

        sf.Thank_You_Note__c.create.assert_called_once()
        payload = sf.Thank_You_Note__c.create.call_args.args[0]
        self.assertEqual(payload['Accounts_UUID__c'], account_uuid)
        capture_exception.assert_not_called()

        signal_note.refresh_from_db()
        self.assertEqual(signal_note.salesforce_id, 'a01signal')

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_anonymous_note_omits_account_uuid(self, salesforce, capture_exception):
        ThankYouNote.objects.create(
            thank_you_note='OpenStax saved me a fortune, thank you!',
            first_name='Sam',
            last_name='Lee',
            institution='Rice University',
            contact_email_address='sam@example.com',
            source='PDF download',
        )

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.return_value = {'id': 'a01anon'}

        call_command('sync_thank_you_notes')

        sf.Thank_You_Note__c.create.assert_called_once()
        payload = sf.Thank_You_Note__c.create.call_args.args[0]
        self.assertNotIn('Accounts_UUID__c', payload)
        capture_exception.assert_not_called()

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_missing_find_me_a_home_school_does_not_crash_the_batch(self, salesforce, capture_exception):
        # simulates update_schools not having synced the "Find Me A Home" placeholder account
        School.objects.filter(name='Find Me A Home').delete()
        note = ThankYouNote.objects.create(
            thank_you_note='OpenStax saved me a fortune, thank you!',
            first_name='Sam',
            last_name='Lee',
            institution='Some Unmatched School',
            contact_email_address='sam@example.com',
            source='PDF download',
        )

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.return_value = {'id': 'a01nohome'}

        call_command('sync_thank_you_notes')

        sf.Thank_You_Note__c.create.assert_called_once()
        payload = sf.Thank_You_Note__c.create.call_args.args[0]
        self.assertIsNone(payload['Related_Account__c'])
        capture_exception.assert_called()

        note.refresh_from_db()
        self.assertEqual(note.salesforce_id, 'a01nohome')

    def make_note(self, **fields):
        values = {
            'thank_you_note': 'OpenStax saved me a fortune, thank you!',
            'first_name': 'Sam',
            'last_name': 'Lee',
            'institution': 'Rice University',
            'contact_email_address': 'sam@example.com',
            'source': 'PDF download',
        }
        values.update(fields)
        return ThankYouNote.objects.create(**values)

    @staticmethod
    def salesforce_error(error_code, fields):
        return SalesforceMalformedRequest(
            'https://example.my.salesforce.com/services/data/v59.0/sobjects/Thank_You_Note__c/',
            400,
            'Thank_You_Note__c',
            [{'message': 'error', 'errorCode': error_code, 'fields': fields}],
        )

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_long_name_and_message_are_cut_to_salesforce_lengths(self, salesforce, capture_exception):
        note = self.make_note(last_name='(Sorry, I do not feel comfortable giving my last name to anyone)',
                              thank_you_note='Thank you! ' * 4000)

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.return_value = {'id': 'a01long'}

        call_command('sync_thank_you_notes')

        payload = sf.Thank_You_Note__c.create.call_args.args[0]
        self.assertEqual(len(payload['Name']), 80)
        self.assertTrue(payload['Name'].endswith(f' - {note.created}'))
        self.assertEqual(len(payload['Message__c']), 32768)
        capture_exception.assert_not_called()

        note.refresh_from_db()
        self.assertEqual(note.salesforce_id, 'a01long')

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_emoji_message_is_cut_in_utf16_units(self, salesforce, capture_exception):
        self.make_note(thank_you_note='🙏' * 20000)

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.return_value = {'id': 'a01emoji'}

        call_command('sync_thank_you_notes')

        message = sf.Thank_You_Note__c.create.call_args.args[0]['Message__c']
        self.assertEqual(message, '🙏' * 16384)

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_school_merged_in_salesforce_is_replaced_by_the_surviving_account(self, salesforce, capture_exception):
        School.objects.create(name='Rice University', salesforce_id='001merged')
        note = self.make_note()

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.side_effect = [
            self.salesforce_error('ENTITY_IS_DELETED', []),
            {'id': 'a01merged'},
        ]
        sf.query.side_effect = [
            {'records': [{'IsDeleted': True, 'MasterRecordId': '001survivor'}]},
            {'records': [{'IsDeleted': False, 'MasterRecordId': None}]},
        ]

        call_command('sync_thank_you_notes')

        self.assertEqual(sf.Thank_You_Note__c.create.call_count, 2)
        self.assertEqual(sf.Thank_You_Note__c.create.call_args.args[0]['Related_Account__c'], '001survivor')
        self.assertTrue(sf.query.call_args.kwargs['include_deleted'])
        capture_exception.assert_not_called()

        note.refresh_from_db()
        self.assertEqual(note.salesforce_id, 'a01merged')

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_school_deleted_outright_falls_back_to_find_me_a_home(self, salesforce, capture_exception):
        School.objects.create(name='Rice University', salesforce_id='001deleted')
        note = self.make_note()

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.side_effect = [
            self.salesforce_error('ENTITY_IS_DELETED', []),
            {'id': 'a01home'},
        ]
        sf.query.return_value = {'records': [{'IsDeleted': True, 'MasterRecordId': None}]}

        call_command('sync_thank_you_notes')

        self.assertEqual(sf.Thank_You_Note__c.create.call_args.args[0]['Related_Account__c'], '001findme')
        note.refresh_from_db()
        self.assertEqual(note.salesforce_id, 'a01home')

    @patch('salesforce.management.commands.sync_thank_you_notes.capture_exception')
    @patch('salesforce.management.commands.sync_thank_you_notes.Salesforce')
    def test_other_salesforce_errors_reach_sentry_with_the_error_code(self, salesforce, capture_exception):
        note = self.make_note()

        sf = salesforce.return_value.__enter__.return_value
        sf.Thank_You_Note__c.create.side_effect = self.salesforce_error('INVALID_EMAIL_ADDRESS', ['Email_Address__c'])

        with patch('salesforce.management.commands.sync_thank_you_notes.sentry_sdk.new_scope') as new_scope:
            call_command('sync_thank_you_notes')

        scope = new_scope.return_value.__enter__.return_value
        scope.set_tag.assert_called_once_with('salesforce_error', 'INVALID_EMAIL_ADDRESS')
        scope.set_context.assert_called_once_with(
            'salesforce', {'errors': [{'errorCode': 'INVALID_EMAIL_ADDRESS', 'fields': ['Email_Address__c']}]})
        capture_exception.assert_called_once()
        sf.Thank_You_Note__c.create.assert_called_once()

        note.refresh_from_db()
        self.assertEqual(note.salesforce_id, '')


class AdoptionOpportunityTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.opportunity = AdoptionOpportunityRecord(opportunity_id='0066f000015SSy5AAG',
                                                     book_name='US History',
                                                     account_uuid='f826f1b1-ead5-4594-82b3-df9a2753cb43',
                                                     students=123)
        self.opportunity.save()

    def test_query_opportunity_by_account_uuid(self):
        response = self.client.get('/apps/cms/api/salesforce/renewal/?account_uuid=f826f1b1-ead5-4594-82b3-df9a2753cb43')
        self.assertIn(b'"students": "123"', response.content)


class UpdateOpportunitiesCommandTest(TestCase):
    ACCOUNT_A = 'f826f1b1-ead5-4594-82b3-df9a2753cb43'
    ACCOUNT_B = '310bb96b-0df8-4d10-a759-c7d366c1f524'

    def sf_adoption(self, **overrides):
        record = {
            'Id': 'a00Pc00000mPq01AL',
            'Adoption_Type__c': 'Confirmed',
            'Base_Year__c': 2024,
            'Confirmation_Date__c': None,
            'Confirmation_Type__c': 'OpenStax Confirmed Adoption',
            'How_Using__c': 'As the primary textbook',
            'Savings__c': None,
            'Students__c': 50,
            'Opportunity__r': {
                'StageName': 'Confirmed Adoption Won',
                'Book__r': {'Name': 'US History', 'Active__c': True},
                'Contact__r': {'Accounts_UUID__c': self.ACCOUNT_A},
            },
        }
        record.update(overrides)
        return record

    def run_command(self, past_results, current_results):
        with patch('salesforce.management.commands.update_opportunities.invalidate_cloudfront_caches'), \
                patch('salesforce.management.commands.update_opportunities.Salesforce') as salesforce:
            sf = salesforce.return_value.__enter__.return_value
            sf.bulk.Adoption__c.query.side_effect = [past_results, current_results]
            call_command('update_opportunities')

    def test_school_year_base_year_rolls_over_in_july(self):
        command = UpdateOpportunitiesCommand()

        self.assertEqual(command.school_year_base_year(datetime.date(2024, 6, 30)), 2023)
        self.assertEqual(command.school_year_base_year(datetime.date(2024, 7, 1)), 2024)
        self.assertEqual(command.school_year_base_year(datetime.date(2024, 10, 1)), 2024)

    def test_october_sync_queries_previous_then_current_school_year_base_year(self):
        real_datetime = datetime.datetime

        with patch('salesforce.management.commands.update_opportunities.datetime.datetime') as dt, \
                patch('salesforce.management.commands.update_opportunities.invalidate_cloudfront_caches'), \
                patch('salesforce.management.commands.update_opportunities.Salesforce') as salesforce:
            dt.now.return_value = real_datetime(2024, 10, 1)
            sf = salesforce.return_value.__enter__.return_value
            sf.bulk.Adoption__c.query.side_effect = [[], []]

            call_command('update_opportunities')

        past_query = sf.bulk.Adoption__c.query.call_args_list[0].args[0]
        current_query = sf.bulk.Adoption__c.query.call_args_list[1].args[0]
        self.assertIn("Base_Year__c = 2023", past_query)
        self.assertIn("Adoption_Status__c = 'Past Adopter'", past_query)
        self.assertIn("Base_Year__c = 2024", current_query)
        self.assertIn("Adoption_Status__c = 'Current Adopter'", current_query)

    def test_existing_opportunity_is_updated_not_duplicated(self):
        # A row already exists for this Salesforce Adoption Id, but with a stale
        # book name. Previously the multi-field lookup missed and the insert
        # collided on the unique opportunity_id, raising IntegrityError.
        AdoptionOpportunityRecord.objects.create(
            opportunity_id='a00Pc00000mPq01AL',
            book_name='Old Book Name',
            account_uuid=self.ACCOUNT_A,
            students=10,
        )

        self.run_command([self.sf_adoption(Students__c=99)], [])

        records = AdoptionOpportunityRecord.objects.filter(opportunity_id='a00Pc00000mPq01AL')
        self.assertEqual(records.count(), 1)
        self.assertEqual(records.first().book_name, 'US History')
        self.assertEqual(records.first().students, 99)

    def test_opportunity_id_stored_as_plain_string(self):
        self.run_command([self.sf_adoption()], [])
        self.assertTrue(
            AdoptionOpportunityRecord.objects.filter(opportunity_id='a00Pc00000mPq01AL').exists()
        )

    def test_inactive_book_is_skipped(self):
        record = self.sf_adoption()
        record['Opportunity__r']['Book__r']['Active__c'] = False
        self.run_command([record], [])
        self.assertEqual(AdoptionOpportunityRecord.objects.count(), 0)

    def test_current_adopter_replaces_stale_rows(self):
        # Past pass seeds last year's nudge data for account A.
        past = self.sf_adoption(Id='a00past', Base_Year__c=2024)
        # Current pass: account A confirmed this year with a different adoption.
        current = self.sf_adoption(Id='a00current', Base_Year__c=2025, Students__c=75)

        self.run_command([past], [current])

        records = AdoptionOpportunityRecord.objects.filter(account_uuid=self.ACCOUNT_A)
        # The stale last-year row was cleared and replaced by the current one.
        self.assertEqual(records.count(), 1)
        self.assertEqual(records.first().opportunity_id, 'a00current')
        self.assertEqual(records.first().students, 75)

    def test_badly_formatted_uuid_is_skipped(self):
        record = self.sf_adoption()
        record['Opportunity__r']['Contact__r']['Accounts_UUID__c'] = 'not-a-uuid'
        self.run_command([record], [])
        self.assertEqual(AdoptionOpportunityRecord.objects.count(), 0)


class ResourceDownloadTest(TestCase):
    ACCOUNT_UUID = "310bb96b-0df8-4d10-a759-c7d366c1f524"

    def setUp(self):
        self.client = Client()
        signed_in = patch('salesforce.views.get_logged_in_user_uuid', return_value=self.ACCOUNT_UUID)
        self.signed_in_uuid = signed_in.start()
        self.addCleanup(signed_in.stop)

    @classmethod
    def setUpTestData(cls):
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
        with open("pages/static/images/openstax.png", 'rb') as image_file:
            image_content = image_file.read()
        test_image = SimpleUploadedFile(name='openstax.png', content=image_content)
        cls.test_doc = Document.objects.create(title='Test Doc', file=test_image)

    def test_resource_download_post(self):
        book = self.make_book()

        response = self.post_download(
            book=book.pk,
            book_format="PDF",
            resource_name="Book PDF",
            contact_id="0032f00003zYVdSAAZ",
        )

        self.assertEqual("PDF", response.data['book_format'])

    def make_book(self, title="University Physics", slug="university-physics"):
        root_page = Page.objects.get(title="Root")
        book_index = BookIndex.objects.get(title="Book Index")
        book = Book(title=title,
                    slug=slug,
                    cnx_id='031da8d3-b525-429c-80cf-6c8ed997733a',
                    salesforce_book_id='',
                    description="Test Book",
                    cover=self.test_doc,
                    title_image=self.test_doc,
                    publish_date=datetime.date.today(),
                    locale=root_page.locale
                    )
        book_index.add_child(instance=book)
        return book

    def post_download(self, **overrides):
        return self.client.post('/apps/cms/api/salesforce/download-tracking/', overrides, format='json')

    def test_the_account_comes_from_the_cookie_not_the_body(self):
        book = self.make_book()
        self.post_download(book=book.pk, account_uuid="11111111-1111-1111-1111-111111111111")
        self.assertEqual(self.ACCOUNT_UUID, str(ResourceDownload.objects.get().account_uuid))

    def test_a_signed_out_download_is_rejected(self):
        self.signed_in_uuid.return_value = None
        book = self.make_book()
        response = self.post_download(book=book.pk, account_uuid=self.ACCOUNT_UUID)
        self.assertEqual(400, response.status_code)
        self.assertFalse(ResourceDownload.objects.exists())

    def test_each_resource_of_a_book_is_recorded_separately(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Instructor Answer Guide")
        self.post_download(book=book.pk, resource_name="Test Bank")

        self.assertEqual(
            {"Instructor Answer Guide", "Test Bank"},
            set(ResourceDownload.objects.values_list('resource_name', flat=True)),
        )

    def test_each_format_of_a_book_is_recorded_separately(self):
        book = self.make_book()

        self.post_download(book=book.pk, book_format="Online")
        self.post_download(book=book.pk, book_format="PDF")

        self.assertEqual(
            {"Online", "PDF"},
            set(ResourceDownload.objects.values_list('book_format', flat=True)),
        )

    def test_downloading_the_same_resource_again_updates_last_access(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank")
        first = ResourceDownload.objects.get()
        original_access = first.last_access

        self.post_download(book=book.pk, resource_name="Test Bank")

        self.assertEqual(1, ResourceDownload.objects.count())
        self.assertGreater(ResourceDownload.objects.get().last_access, original_access)

    def test_updates_the_newest_of_the_rows_the_old_behaviour_duplicated(self):
        book = self.make_book()
        account_uuid = "310bb96b-0df8-4d10-a759-c7d366c1f524"
        common = dict(account_uuid=account_uuid, book=book, resource_name="Test Bank")
        older = ResourceDownload.objects.create(
            last_access=datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc), **common)
        newer = ResourceDownload.objects.create(
            last_access=datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc), **common)

        self.post_download(book=book.pk, resource_name="Test Bank")

        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc), older.last_access)
        self.assertGreater(newer.last_access, datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc))
        self.assertEqual(2, ResourceDownload.objects.count())

    def test_the_same_resource_from_two_pages_is_recorded_separately(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", source="/k12/subjects/math")
        self.post_download(book=book.pk, resource_name="Test Bank", source="/details/books/university-physics")

        self.assertEqual(
            {"/k12/subjects/math", "/details/books/university-physics"},
            set(ResourceDownload.objects.values_list('source', flat=True)),
        )

    def test_source_is_stored_as_sent(self):
        book = self.make_book()

        response = self.post_download(book=book.pk, resource_name="Test Bank", source="/k12/subjects/math")

        self.assertEqual('/k12/subjects/math', response.data['source'])
        self.assertEqual('/k12/subjects/math', ResourceDownload.objects.get().source)

    def test_updates_the_newest_of_the_rows_the_old_behaviour_duplicated(self):
        book = self.make_book()
        account_uuid = "310bb96b-0df8-4d10-a759-c7d366c1f524"
        common = dict(account_uuid=account_uuid, book=book, resource_name="Test Bank")
        older = ResourceDownload.objects.create(
            last_access=datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc), **common)
        newer = ResourceDownload.objects.create(
            last_access=datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc), **common)

        self.post_download(book=book.pk, resource_name="Test Bank")

        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc), older.last_access)
        self.assertGreater(newer.last_access, datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc))
        self.assertEqual(2, ResourceDownload.objects.count())

    def test_a_blank_source_is_stored_as_null_and_does_not_split_the_row(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", source="")
        self.post_download(book=book.pk, resource_name="Test Bank")

        self.assertEqual(1, ResourceDownload.objects.count())
        self.assertIsNone(ResourceDownload.objects.get().source)

    def test_a_later_download_updates_the_contact_it_carries(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", contact_id="0032f00003zYVdSAAZ")
        self.post_download(book=book.pk, resource_name="Test Bank", contact_id="0032f00003zAnother")

        self.assertEqual(1, ResourceDownload.objects.count())
        self.assertEqual("0032f00003zAnother", ResourceDownload.objects.get().contact_id)

    def test_a_download_without_a_contact_keeps_the_one_already_known(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", contact_id="0032f00003zYVdSAAZ")
        self.post_download(book=book.pk, resource_name="Test Bank")

        self.assertEqual("0032f00003zYVdSAAZ", ResourceDownload.objects.get().contact_id)

    def test_role_is_stored_as_sent(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", role="instructor")

        self.assertEqual("instructor", ResourceDownload.objects.get().role)

    def test_a_verified_student_keeps_one_row_and_reports_the_role_they_hold_now(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", role="student")
        self.post_download(book=book.pk, resource_name="Test Bank", role="instructor")

        self.assertEqual(1, ResourceDownload.objects.count())
        self.assertEqual("instructor", ResourceDownload.objects.get().role)

    def test_a_download_without_a_role_keeps_the_one_already_known(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", role="instructor")
        self.post_download(book=book.pk, resource_name="Test Bank", role="")

        self.assertEqual("instructor", ResourceDownload.objects.get().role)

    def test_response_leaves_out_the_contact_and_role_already_known(self):
        book = self.make_book()

        self.post_download(book=book.pk, resource_name="Test Bank", contact_id="0032f00003zYVdSAAZ", role="instructor")
        response = self.post_download(book=book.pk, resource_name="Test Bank")

        self.assertEqual(status.HTTP_201_CREATED, response.status_code)
        self.assertNotIn('contact_id', response.data)
        self.assertNotIn('role', response.data)

    def test_downloads_cannot_be_listed(self):
        self.post_download(book=self.make_book().pk, resource_name="Test Bank")

        response = self.client.get('/apps/cms/api/salesforce/download-tracking/')

        self.assertEqual(status.HTTP_405_METHOD_NOT_ALLOWED, response.status_code)

    def test_a_recorded_download_cannot_be_read_changed_or_deleted(self):
        self.post_download(book=self.make_book().pk, resource_name="Test Bank")
        download = ResourceDownload.objects.get()
        url = '/apps/cms/api/salesforce/download-tracking/{}/'.format(download.pk)

        for method in ('get', 'put', 'patch', 'delete'):
            with self.subTest(method=method):
                response = getattr(self.client, method)(
                    url, {'resource_name': 'Changed'}, content_type='application/json')
                self.assertEqual(status.HTTP_404_NOT_FOUND, response.status_code)

        download.refresh_from_db()
        self.assertEqual("Test Bank", download.resource_name)
