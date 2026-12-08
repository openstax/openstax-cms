from django.utils.html import escape

from rest_framework import serializers

from .models import Errata

# Free-text fields a public submitter controls. They hold plain text, but the
# website renders them as raw HTML (dangerouslySetInnerHTML), so an unescaped
# "<img src=x onerror=...>" in a submission executes as stored XSS. Escaping on
# input neutralises the markup; a stray "<" (e.g. "x < 3") survives as "&lt;"
# and renders back to the reader unchanged.
SUBMITTER_TEXT_FIELDS = (
    'detail',
    'location',
    'additional_location_information',
    'error_type_other',
    'resource_other',
)

# Workflow and decision fields only staff may set. They stay readable in GET
# responses (the website shows the status and the HTML-authored resolution
# notes) but are ignored on create, so a submitter cannot self-approve, archive
# their own report, or inject HTML through resolution_notes.
STAFF_ONLY_FIELDS = (
    'status',
    'resolution',
    'resolution_notes',
    'reviewed_date',
    'corrected_date',
    'resolution_date',
    'archived',
    'is_assessment_errata',
)


class ErrataSerializer(serializers.ModelSerializer):

    class Meta:
        model = Errata
        fields = ('id',
                  'created',
                  'modified',
                  'book',
                  'status',
                  'resolution',
                  'reviewed_date',
                  'corrected_date',
                  'archived',
                  'is_assessment_errata',
                  'location',
                  'additional_location_information',
                  'detail',
                  'short_detail',
                  'resolution_date',
                  'resolution_notes',
                  'error_type',
                  'error_type_other',
                  'resource',
                  'resource_other',
                  'submitted_by_account_id',
                  'file_1',
                  'file_2')
        read_only_fields = STAFF_ONLY_FIELDS

    def validate(self, attrs):
        for field in SUBMITTER_TEXT_FIELDS:
            if attrs.get(field):
                attrs[field] = escape(attrs[field])
        return attrs
