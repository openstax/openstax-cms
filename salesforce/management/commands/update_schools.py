from django.core.management.base import BaseCommand

from global_settings.functions import invalidate_cloudfront_caches, request_page_invalidation
from salesforce.models import School
from salesforce.salesforce import Salesforce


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

        deleted_schools = gone.delete()[0]

        # Every run clears both caches, even with no changes: landing pages embed their
        # school's data, and research_agreement_active depends on today's date.
        invalidate_cloudfront_caches('salesforce/schools')
        request_page_invalidation()

        self.stdout.write(self.style.SUCCESS(
            "Successfully updated {} schools, created {} schools, deleted {} schools.".format(
                len(sf_schools) - created_schools, created_schools, deleted_schools)))

    def all_schools(self, sf):
        batches = sf.bulk.Account.query(
            SELECT + " WHERE Industry = 'HE' OR Industry = 'K12' OR Name = 'Find Me A Home'",
            lazy_operation=True)
        return [school for batch in batches for school in batch]
