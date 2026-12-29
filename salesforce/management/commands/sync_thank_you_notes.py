import json

import sentry_sdk
from sentry_sdk import capture_exception
from django.core.management.base import BaseCommand
from salesforce.models import School
from donations.models import ThankYouNote
from salesforce.salesforce import Salesforce
from rapidfuzz import process, fuzz, utils
from simple_salesforce.exceptions import SalesforceMalformedRequest

FIELD_LENGTHS = {
    'Name': 80,
    'Message__c': 32768,
    'First_Name__c': 255,
    'Last_Name__c': 255,
    'Email_Address__c': 255,
    'Institution__c': 255,
    'Source__c': 255,
}


def fit(value, length):
    # Counted in UTF-16 units, never fewer than Python's characters, so the result fits either way.
    if value is None:
        return value
    encoded = value.encode('utf-16-le')
    if len(encoded) <= length * 2:
        return value
    return encoded[:length * 2].decode('utf-16-le', errors='ignore')


def salesforce_errors(error):
    content = error.content
    if isinstance(content, (bytes, str)):
        try:
            content = json.loads(content)
        except ValueError:
            return []
    if not isinstance(content, list):
        return []
    return [{'errorCode': item.get('errorCode'), 'fields': item.get('fields', [])}
            for item in content if isinstance(item, dict)]


def surviving_account_id(sf, account_id):
    """Follow a merged Account to the one it was merged into. None if it was deleted outright."""
    for _ in range(5):
        if not account_id or not account_id.isalnum():
            return None
        records = sf.query(f"SELECT IsDeleted, MasterRecordId FROM Account WHERE Id = '{account_id}'",
                           include_deleted=True)['records']
        if not records:
            return None
        if not records[0]['IsDeleted']:
            return account_id
        account_id = records[0]['MasterRecordId']
    return None


def create_note(sf, note_fields, fallback_account_id):
    try:
        return sf.Thank_You_Note__c.create(note_fields)
    except SalesforceMalformedRequest as error:
        if 'ENTITY_IS_DELETED' not in [e['errorCode'] for e in salesforce_errors(error)]:
            raise
        # The CMS school list refreshes once a day, so it can still hold a school merged since.
        note_fields['Related_Account__c'] = (surviving_account_id(sf, note_fields['Related_Account__c'])
                                             or fallback_account_id)
        return sf.Thank_You_Note__c.create(note_fields)


class Command(BaseCommand):
    help = "update thank you note records with SF"

    def handle(self, *args, **options):
        new_thank_you_notes = ThankYouNote.objects.filter(salesforce_id="")

        # fetch schools to do a fuzzy match on with thank you note manually inputted names
        school_list = {school.name: school.salesforce_id for school in School.objects.all()}

        with Salesforce() as sf:
            num_created = 0
            for note in new_thank_you_notes:
                # junk removal — drop unusable messages, but keep notes tied to a
                # known user as an adoption/usage signal even when the message is small
                if len((note.thank_you_note or "").strip()) < 5:  # we expect at least a 'thank'
                    if not note.account_uuid:
                        note.delete()
                        continue
                # junk school rename
                if note.institution and note.institution.isdigit():  # we expect at least text
                    note.institution = "Find Me A Home"  # Use Find Me A Home
                    note.save()


                account_id = school_list.get("Find Me A Home")
                if account_id is None:
                    capture_exception(Exception('School "Find Me A Home" not found — run update_schools'))

                # If note has a school name, see if we can match it and use that account id when creating
                if note.institution:
                    school_string = note.institution
                    filtered_choices = [name for name in school_list.keys() if name.lower().startswith(school_string.lower())]
                    if filtered_choices:
                        best_match, score, match_key = process.extractOne(school_string, filtered_choices, scorer=fuzz.partial_ratio, processor=utils.default_process)

                        if score > 99:  # found a good match on school name, use that to populate related school in SF
                            account_id = school_list[best_match]
                        else:
                            capture_exception(Exception(f"Could not find a match for {school_string}"))
                            account_id = school_list.get("Find Me A Home")

                message = (note.thank_you_note or "").strip()
                if not message and note.account_uuid:
                    message = "(no message provided)"

                name_suffix = f" - {note.created}"
                note_fields = {
                    'Name': fit(f"{note.first_name} {note.last_name}", FIELD_LENGTHS['Name'] - len(name_suffix)) + name_suffix,
                    'Message__c': message,
                    'First_Name__c': note.first_name,
                    'Last_Name__c': note.last_name,
                    'Email_Address__c': note.contact_email_address,
                    'Institution__c': note.institution,
                    'Source__c': note.source,
                    'Consent_to_Share__c': note.consent_to_share_or_contact,
                    'Submitted_Date__c': note.created.strftime('%Y-%m-%d'),
                    'Related_Account__c': account_id,
                }
                for field, length in FIELD_LENGTHS.items():
                    note_fields[field] = fit(note_fields[field], length)
                if note.account_uuid:
                    note_fields['Accounts_UUID__c'] = str(note.account_uuid)

                try:
                    response = create_note(sf, note_fields, school_list.get("Find Me A Home"))

                    note.salesforce_id = response['id']
                    note.save()
                    num_created += 1
                except SalesforceMalformedRequest as e:
                    errors = salesforce_errors(e)
                    with sentry_sdk.new_scope() as scope:
                        scope.set_tag('salesforce_error', ','.join(sorted({err['errorCode'] or '' for err in errors})) or 'unknown')
                        scope.set_context('salesforce', {'errors': errors})
                        capture_exception(e)

            self.stdout.write(self.style.SUCCESS("{} Salesforce Notes Created.".format(num_created)))
