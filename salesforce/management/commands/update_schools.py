from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from sentry_sdk import capture_message
from wagtail.models import Revision

from global_settings.functions import request_page_invalidation
from pages.models import RootPage
from salesforce.models import School
from salesforce.salesforce import Salesforce, surviving_account_id


FIELDS = {
    'name': 'Name',
    'phone': 'Phone',
    'website': 'Website',
    'type': 'Type',
    'industry': 'Industry',
    'location': 'School_Location__c',
    'current_year_students': 'Students_Current_Year__c',
    'total_school_enrollment': 'Total_School_Enrollment__c',
    'physical_country': 'BillingCountry',
    'physical_street': 'BillingStreet',
    'physical_city': 'BillingCity',
    'physical_state_province': 'BillingState',
    'physical_zip_postal_code': 'BillingPostalCode',
    'lat': 'BillingLatitude',
    'long': 'BillingLongitude',
    'research_agreement_start_date': 'Research_Agreement_Start_Date__c',
    'research_agreement_end_date': 'Research_Agreement_End_Date__c',
}
SELECT = 'SELECT Id, {} FROM Account'.format(', '.join(FIELDS.values()))


def update_or_create_school(salesforce_id, defaults):
    school = School.objects.filter(salesforce_id=salesforce_id).order_by('pk').first()
    if school is None:
        return School.objects.create(salesforce_id=salesforce_id, **defaults), True

    for field, value in defaults.items():
        setattr(school, field, value)
    school.save()
    return school, False


def is_school(account):
    return not account['IsDeleted'] and (
        account['Industry'] in ('HE', 'K12') or account['Name'] == 'Find Me A Home')


def move_page_links(sf, gone):
    """Point pages linked to a school that is going away at the school it was merged into."""
    gone = {school.pk: school for school in gone}
    revisions = defaultdict(list)
    for revision in Revision.page_revisions.filter(content__school__in=list(gone)):
        revisions[revision.content['school']].append(revision)
    linked = set(revisions) | set(RootPage.objects.filter(school__in=gone).values_list('school', flat=True))

    for pk in linked:
        school = gone[pk]
        survivor_id = surviving_account_id(sf, school.salesforce_id)
        survivor = survivor_id and School.objects.filter(
            salesforce_id=survivor_id).exclude(pk__in=gone).order_by('pk').first()
        if survivor:
            RootPage.objects.filter(school=school).update(school=survivor)
            for revision in revisions[pk]:
                revision.content['school'] = survivor.pk
            Revision.objects.bulk_update(revisions[pk], ['content'])
            continue

        # Old revisions that will never be published aren't worth reporting.
        scheduled = [revision.object_id for revision in revisions[pk] if revision.approved_go_live_at]
        page_ids = list(RootPage.objects.filter(
            Q(school=school) | Q(latest_revision__in=revisions[pk]) | Q(pk__in=scheduled),
        ).values_list('pk', flat=True))
        if page_ids:
            capture_message('Pages {} lost their school: {} ({}) is no longer a school in Salesforce'.format(
                page_ids, school.name, school.salesforce_id))


class Command(BaseCommand):
    help = "update schools from salesforce.com"

    def add_arguments(self, parser):
        parser.add_argument(
            '--days', type=int,
            help='only sync accounts changed or deleted in the last N days (default: every school)')

    def handle(self, *args, **options):
        days = options['days']
        with Salesforce() as sf:
            if days is None:
                sf_schools = self.all_schools(sf)
                gone = School.objects.exclude(salesforce_id__in={school['Id'] for school in sf_schools})
            else:
                # Includes deleted accounts, so an account merged into another is removed here too.
                accounts = sf.query_all(
                    SELECT.replace(' FROM', ', IsDeleted FROM')
                    + ' WHERE SystemModstamp >= LAST_N_DAYS:{}'.format(days),
                    include_deleted=True,
                )['records']
                sf_schools = [account for account in accounts if is_school(account)]
                gone = School.objects.filter(
                    salesforce_id__in=[account['Id'] for account in accounts if not is_school(account)])

            created_schools = 0
            for sf_school in sf_schools:
                _, created = update_or_create_school(
                    salesforce_id=sf_school['Id'],
                    defaults={field: sf_school[sf_field] for field, sf_field in FIELDS.items()},
                )
                created_schools += created

            gone = list(gone)
            with transaction.atomic():
                move_page_links(sf, gone)
                deleted_schools = School.objects.filter(pk__in=[school.pk for school in gone]).delete()[0]

        # Every run clears the page cache, even with no changes: landing pages embed their
        # school's data, and research_agreement_active depends on today's date.
        request_page_invalidation()

        self.stdout.write(self.style.SUCCESS(
            "Successfully updated {} schools, created {} schools, deleted {} schools.".format(
                len(sf_schools) - created_schools, created_schools, deleted_schools)))

    def all_schools(self, sf):
        batches = sf.bulk.Account.query(
            SELECT + " WHERE Industry = 'HE' OR Industry = 'K12' OR Name = 'Find Me A Home'",
            lazy_operation=True)
        return [school for batch in batches for school in batch]
