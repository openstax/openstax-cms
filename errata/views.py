import logging

import django_filters
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from rest_framework.renderers import JSONRenderer
from rest_framework.viewsets import ModelViewSet
from rest_framework.filters import OrderingFilter
from rest_framework.throttling import AnonRateThrottle
from rest_framework.exceptions import ValidationError as DRFValidationError
from django_filters.rest_framework import DjangoFilterBackend, FilterSet, MultipleChoiceFilter
from django.shortcuts import render, redirect
from .models import Errata, ERRATA_STATUS, is_user_blocked
from .serializers import ErrataSerializer
from shared.accounts import AccountsUnavailable, fetch_accounts_user
from shared.analytics import browser_ids, capture as posthog_capture
from wagtail.admin.viewsets.model import ModelViewSet as WagtailModelViewSet

logger = logging.getLogger(__name__)


class JSONResponse(HttpResponse):
    """
    An HttpResponse that renders its content into JSON.
    """
    def __init__(self, data, **kwargs):
        content = JSONRenderer().render(data)
        kwargs['content_type'] = 'application/json'
        super(JSONResponse, self).__init__(content, **kwargs)


class ErrataFilter(FilterSet):
    book_title = django_filters.CharFilter(field_name='book__title')
    book_id = django_filters.CharFilter(field_name='book__id')
    is_assessment_errata__not = django_filters.CharFilter(field_name='is_assessment_errata', exclude=True)
    status__not = MultipleChoiceFilter(field_name='status', choices=ERRATA_STATUS, exclude=True)

    class Meta:
        model = Errata
        fields = ['book_title', 'book_id', 'archived', 'is_assessment_errata', 'is_assessment_errata__not', 'status__not']


class ErrataSubmitThrottle(AnonRateThrottle):
    # Caps anonymous submissions per IP. Token-authenticated callers
    # (get_cache_key returns None for them) are not throttled, so internal
    # integrations posting with a token are unaffected.
    scope = 'errata_submit'


def submitter_account_id(request):
    """The Accounts id of the signed-in submitter, or None to file anonymously."""
    try:
        user = fetch_accounts_user(request)
    except AccountsUnavailable:
        # A blocked user can already submit signed out, so filing anonymously here opens nothing new.
        logger.warning('Accounts unavailable; filing errata without a submitter', exc_info=True)
        return None
    return user.get('id') if user else None


class ErrataView(ModelViewSet):
    queryset = Errata.objects.prefetch_related("book")
    serializer_class = ErrataSerializer
    http_method_names = ['get', 'post', 'head']
    filter_backends = (DjangoFilterBackend, OrderingFilter)
    filterset_class = ErrataFilter
    ordering_fields = ('id', 'resolution_date', 'created', 'modified', )

    def get_throttles(self):
        # Only throttle submissions; public reads of the errata list stay open.
        if self.request.method == 'POST':
            return [ErrataSubmitThrottle()]
        return super().get_throttles()

    def perform_create(self, serializer):
        # Token-authenticated internal callers (e.g. Tutor/Assignable) submit on
        # a user's behalf and send the account id in the body; trust it.
        if self.request.auth is not None:
            errata = serializer.save()
        else:
            # Public submissions derive the submitter from the Accounts SSO
            # cookie rather than the client-supplied field.
            account_id = submitter_account_id(self.request)
            if account_id is not None:
                try:
                    is_user_blocked(account_id)
                except DjangoValidationError as exc:
                    raise DRFValidationError({'submitted_by_account_id': exc.messages})
            errata = serializer.save(submitted_by_account_id=account_id)
        submitter = errata.submitter
        posthog_capture(
            'errata_submitted',
            account_uuid=submitter.get('uuid') if submitter else None,
            browser=browser_ids(self.request),
            properties={
                'form_type': 'errata',
                'book': errata.book.title,
                'error_type': errata.error_type,
            },
        )

class ErrataModelViewSet(WagtailModelViewSet):
    queryset = Errata.objects.prefetch_related("book")
    model = Errata
    icon = "warning"
    list_display = ("id", "book", "created", "modified", 'status', 'error_type', 'resource')
    list_filter = ('created', "book", "status", 'archived', 'junk')
    list_export = ("id", "book", "created", "modified", 'status', 'error_type', 'resource', 'location', 'detail', 'resolution_notes')
    search_fields = ("book__title",)
    menu_label = "Errata (Beta)"
    menu_order = 9000
    add_to_admin_menu = False
    exclude_form_fields = []

errata_viewset = ErrataModelViewSet("errata")

def duplicate(errata):
    errata.pk = None
    errata.save()
    return redirect('/apps/cms/api/errata/admin/edit/{}'.format(errata.pk)) #TODO: Change to use url resolver name
