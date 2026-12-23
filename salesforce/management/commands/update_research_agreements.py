from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from global_settings.functions import invalidate_cloudfront_caches, request_page_invalidation
from salesforce.models import School
from salesforce.salesforce import Salesforce


def parse_date(value):
    return date.fromisoformat(value) if value else None


class Command(BaseCommand):
    help = "update school research agreement dates from salesforce.com"

    def handle(self, *args, **options):
        with Salesforce() as sf:
            records = sf.query_all(
                "SELECT Id, Research_Agreement_Start_Date__c, Research_Agreement_End_Date__c "
                "FROM Account "
                "WHERE Research_Agreement_Start_Date__c != null OR Research_Agreement_End_Date__c != null"
            )['records']

        agreements = {
            record['Id']: (
                parse_date(record['Research_Agreement_Start_Date__c']),
                parse_date(record['Research_Agreement_End_Date__c']),
            )
            for record in records
        }

        updated = 0
        schools = School.objects.filter(
            Q(salesforce_id__in=agreements)
            | Q(research_agreement_start_date__isnull=False)
            | Q(research_agreement_end_date__isnull=False)
        )
        for school in schools:
            start, end = agreements.get(school.salesforce_id, (None, None))
            if (school.research_agreement_start_date, school.research_agreement_end_date) != (start, end):
                school.research_agreement_start_date = start
                school.research_agreement_end_date = end
                school.save(update_fields=[
                    'research_agreement_start_date', 'research_agreement_end_date', 'updated'])
                updated += 1

        # The API computes research_agreement_active from today's date, so cached
        # responses also go stale on the day an agreement starts or the day after it ends.
        today = timezone.localdate()
        turned_over = School.objects.filter(
            Q(research_agreement_start_date=today)
            | Q(research_agreement_end_date=today - timedelta(days=1))
        ).exists()

        if updated or turned_over:
            invalidate_cloudfront_caches('salesforce/schools')
            # Landing pages embed their school's data.
            request_page_invalidation()

        self.stdout.write(self.style.SUCCESS(
            "Successfully updated research agreements for {} schools.".format(updated)))
