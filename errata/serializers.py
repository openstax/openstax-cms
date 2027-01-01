from rest_framework import serializers

from .models import Errata

# Free-text fields a public submitter controls. They are stored as typed, but the
# website renders most of them as raw HTML (dangerouslySetInnerHTML), so the API
# escapes them on the way out. Only "<" and ">" need it there; escaping quotes
# and "&" too would show up as "&#x27;" where the site renders plain text.
SUBMITTER_TEXT_FIELDS = (
    'detail',
    'short_detail',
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
        # Who sent a report, and what they attached, is for staff only.
        extra_kwargs = {
            'submitted_by_account_id': {'write_only': True},
            'file_1': {'write_only': True},
            'file_2': {'write_only': True},
        }

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get('request')
        # ErrataView takes a public submitter's id from their SSO cookie. Validating
        # the one they sent could reject the post over an id that is never used.
        if request is not None and request.auth is None:
            fields.pop('submitted_by_account_id')
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in SUBMITTER_TEXT_FIELDS:
            if data[field]:
                data[field] = data[field].replace('<', '&lt;').replace('>', '&gt;')
        return data
