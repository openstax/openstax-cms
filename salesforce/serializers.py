from datetime import date
from collections import OrderedDict
from .models import School, AdoptionOpportunityRecord, Partner, SalesforceForms, ResourceDownload, SavingsNumber
from rest_framework import serializers
from . import form_test


class SchoolSerializer(serializers.ModelSerializer):
    research_agreement_active = serializers.SerializerMethodField()

    def get_research_agreement_active(self, obj):
        if obj.research_agreement_start_date and obj.research_agreement_end_date:
            return obj.research_agreement_start_date <= date.today() <= obj.research_agreement_end_date
        return False

    class Meta:
        model = School
        fields = ('id',
                  'salesforce_id',
                  'name',
                  'phone',
                  'website',
                  'industry',
                  'type',
                  'location',
                  'adoption_date',
                  'key_institutional_partner',
                  'achieving_the_dream_school',
                  'hbcu',
                  'texas_higher_ed',
                  'undergraduate_enrollment',
                  'pell_grant_recipients',
                  'percent_students_pell_grant',
                  'current_year_students',
                  'all_time_students',
                  'total_school_enrollment',
                  'current_year_savings',
                  'all_time_savings',
                  'physical_country',
                  'physical_street',
                  'physical_city',
                  'physical_state_province',
                  'physical_zip_postal_code',
                  'long',
                  'lat',
                  'research_agreement_start_date',
                  'research_agreement_end_date',
                  'research_agreement_active')
        read_only_fields = ('id',
                              'salesforce_id',
                              'name',
                              'phone',
                              'website',
                              'industry',
                              'type',
                              'location',
                              'adoption_date',
                              'key_institutional_partner',
                              'achieving_the_dream_school',
                              'hbcu',
                              'texas_higher_ed',
                              'undergraduate_enrollment',
                              'pell_grant_recipients',
                              'percent_students_pell_grant',
                              'current_year_students',
                              'all_time_students',
                              'total_school_enrollment',
                              'current_year_savings',
                              'all_time_savings',
                              'physical_country',
                              'physical_street',
                              'physical_city',
                              'physical_state_province',
                              'physical_zip_postal_code',
                              'long',
                              'lat',
                              'research_agreement_start_date',
                              'research_agreement_end_date',
                              'research_agreement_active')


class AdoptionOpportunityRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdoptionOpportunityRecord
        fields = ('id',
                  'opportunity_id',
                  'account_uuid',
                  'book_name',
                  'created')
        read_only_fields = ('id',
                  'opportunity_id',
                  'account_uuid',
                  'book_name',
                  'created',
                  )

class PartnerSerializer(serializers.ModelSerializer):
    # TODO: remove
    reviews = serializers.ReadOnlyField()
    average_rating = serializers.ReadOnlyField()
    rating_count = serializers.ReadOnlyField()

    def __init__(self, *args, **kwargs):
        super(PartnerSerializer, self).__init__(*args, **kwargs)

        for field in self.fields:
            self.fields[field].read_only = True

    def to_representation(self, instance):
        ret = super().to_representation(instance)

        # TODO: remove
        # if looking at an individual partner instance, include the reviews - else, exclude
        if not isinstance(self.instance, Partner):
            ret['reviews'] = False

        # Here we filter the null values and creates a new dictionary
        # We use OrderedDict like in original method
        ret = OrderedDict(filter(lambda x: x[1] is not False, ret.items()))
        return ret

    class Meta:
        model = Partner
        # This feed is public. The rest of the model is internal to the
        # partner program, so a new field stays out until it is listed here.
        fields = ('id',
                  'average_rating',
                  'rating_count',
                  'reviews',
                  'partner_name',
                  'partner_logo',
                  'image_1',
                  'image_2',
                  'image_3',
                  'image_4',
                  'image_5',
                  'video_1',
                  'video_2',
                  'partner_list_label',
                  'visible_on_website',
                  'partner_type',
                  'rich_description',
                  'partner_description',
                  'short_partner_description',
                  'partner_website',
                  'books',
                  'landing_page',
                  'verified_by_instructor',
                  'integrated',
                  'affordability_cost',
                  'app_available',
                  'adaptivity_adaptive_presentation',
                  'adaptivity_affective_state',
                  'adaptivity_breadth_and_depth',
                  'adaptivity_customized_path',
                  'adaptivity_instructor_control',
                  'adaptivity_quantitative_randomization',
                  'adaptivity_varied_level',
                  'admin_calendar_links',
                  'admin_online_submission',
                  'admin_realtime_progress',
                  'admin_shared_students',
                  'admin_syllabus',
                  'assignment_outside_resources',
                  'assignment_editing',
                  'assignment_multimedia',
                  'assignment_multiple_quantitative',
                  'assignment_pretest',
                  'assignment_scientific_structures',
                  'assignment_summative_assessments',
                  'autonomy_digital_badges',
                  'autonomy_on_demand_extras',
                  'autonomy_self_reflection',
                  'autonomy_summative_assessments',
                  'collaboration_peer_feedback',
                  'collaboration_peer_interaction',
                  'collaboration_teacher_learner_contact',
                  'collaboration_tutor',
                  'content_batch_uploads',
                  'content_resource_sharing',
                  'content_sharing_among_courses',
                  'customization_assessement_repository',
                  'customization_content_repository',
                  'customization_create_learning_outcomes',
                  'customization_reorder_content',
                  'customization_reorder_learning_outcomes',
                  'feedback_early_warning',
                  'feedback_individual_and_groups',
                  'feedback_knowledge_gaps',
                  'feedback_learner_progress_tasks',
                  'feedback_multipart',
                  'feedback_understanding',
                  'grading_change_scores',
                  'grading_class_and_student_level',
                  'grading_group_work',
                  'grading_learning_portfolio',
                  'grading_rubric_based',
                  'grading_tolerances_sig_fig',
                  'interactivity_annotate',
                  'interactivity_different_representations',
                  'interactivity_gaming',
                  'interactivity_previous_knowledge',
                  'interactivity_simulations',
                  'interactivity_varying_means',
                  'LMS_analytics',
                  'LMS_sends_grades',
                  'LMS_SSO',
                  'measure_alternate_assessment',
                  'measure_assessments_in_most',
                  'measure_mapping',
                  'reporting_competency',
                  'reporting_student_workload',
                  'scaffolding_hints',
                  'scaffolding_learner_explanations',
                  'scaffolding_mental_practice',
                  'scaffolding_narrative',
                  'scaffolding_social_intervention',
                  'usability_design_orients_users',
                  'usability_glossary',
                  'usability_partial_progress',
                  'accessibility_language_UI',
                  'accessibility_language_content',
                  'accessibility_VPAT',
                  'accessibility_WCAG',
                  'accessibility_universal_design',
                  'instructional_level_k12',
                  'instructional_level_higher_ed',
                  'online_teaching_peer_discussion',
                  'online_teaching_lecture_streaming',
                  'online_teaching_in_lecture',
                  'online_teaching_asynchronous',
                  'online_teaching_audio_video',
                  'online_teaching_academic_integrity',
                  'online_teaching_teaching_labs',
                  'international',
                  'partnership_level',
                  'partner_anniversary_date')


class SalesforceFormsSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        return {**super().to_representation(instance), **form_test.receiver_urls(form_test.SALESFORCE_FORMS)}

    class Meta:
        model = SalesforceForms
        fields = ('oid', 'debug', 'debug_email', 'posting_url', 'adoption_form_posting_url', 'interest_form_posting_url', 'tech_scout_form_posting_url')
        read_only_fields = ('oid', 'debug', 'debug_email', 'posting_url', 'adoption_form_posting_url', 'interest_form_posting_url', 'tech_scout_form_posting_url')


class ResourceDownloadSerializer(serializers.ModelSerializer):
    # A reader coming back to the same thing updates that row's last access;
    # a different resource, format, or page is its own row. Source belongs in
    # the key because the same resource reached from a K12 page and from the
    # book detail page are the two facts we most need to tell apart.
    # Rows duplicated by the pre-fix behaviour are still in the table and
    # nothing constrains against them, so this takes the most recently accessed
    # match rather than get()-ing and raising.
    def create(self, validated_data):
        # An empty string and NULL both mean "not provided", and every one of
        # these is part of the key - so letting the two differ would file one
        # reader's download twice.
        for field in ('book_format', 'resource_name', 'source', 'contact_id', 'role'):
            if validated_data.get(field) == '':
                validated_data[field] = None

        existing = ResourceDownload.objects.filter(
            account_uuid=validated_data.get('account_uuid'),
            book=validated_data.get('book'),
            book_format=validated_data.get('book_format'),
            resource_name=validated_data.get('resource_name'),
            source=validated_data.get('source'),
        ).order_by('-last_access').first()

        if not existing:
            return ResourceDownload.objects.create(**validated_data)

        contact_id = validated_data.get('contact_id')
        role = validated_data.get('role')

        existing.last_access = validated_data.get('last_access', existing.last_access)
        # Signed-in students have no Salesforce contact, so an incoming
        # download without one must not erase a contact we already know.
        if contact_id:
            existing.contact_id = contact_id
        # A student who gets verified keeps the same rows; report the role they
        # hold now rather than the one they held the first time.
        if role:
            existing.role = role
        existing.save()

        return existing

    class Meta:
        model = ResourceDownload
        fields = ('id', 'book', 'book_format', 'account_uuid', 'contact_id', 'last_access', 'resource_name', 'source', 'role', 'created')
        # The view sets account_uuid from the SSO cookie.
        read_only_fields = ('id', 'created', 'last_access', 'account_uuid')
        # create() can return a row recorded earlier, with values this caller
        # did not send.
        extra_kwargs = {
            'contact_id': {'write_only': True},
            'role': {'write_only': True},
        }


class SavingsNumberSerializer(serializers.ModelSerializer):
    class Meta:
        model = SavingsNumber
        fields = ('adoptions_count', 'savings', 'updated')
        read_only_fields = ('adoptions_count', 'savings', 'updated')
