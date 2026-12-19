from rest_framework import filters, mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from django.http import JsonResponse, Http404
from django.utils import timezone
from django.core.exceptions import MultipleObjectsReturned
from openstax_accounts.functions import get_logged_in_user_uuid

from .models import School, AdoptionOpportunityRecord, Partner, SalesforceForms, ResourceDownload, SavingsNumber
from .serializers import SchoolSerializer, PartnerSerializer, SalesforceFormsSerializer, ResourceDownloadSerializer, SavingsNumberSerializer

from salesforce.salesforce import Salesforce


class SchoolViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = School.objects.all()
    serializer_class = SchoolSerializer
    filter_backends = [filters.SearchFilter]
    search_fields = ['name',]


class PartnerViewSet(viewsets.ReadOnlyModelViewSet):
    # The partners page also hides partners with no level.
    queryset = Partner.objects.filter(
        visible_on_website=True, partnership_level__isnull=False,
    ).exclude(partnership_level='')
    serializer_class = PartnerSerializer


class SalesforceFormsViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = SalesforceForms.objects.all()
    serializer_class = SalesforceFormsSerializer


class ResourceDownloadViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = ResourceDownload.objects.all()
    serializer_class = ResourceDownloadSerializer

    def perform_create(self, serializer):
        account_uuid = get_logged_in_user_uuid(self.request)
        if not account_uuid:
            raise ValidationError({'account_uuid': 'Sign in to record a download.'})
        serializer.save(account_uuid=account_uuid, last_access=timezone.now())


class SavingsNumberViewSet(viewsets.ReadOnlyModelViewSet):
    """
    This endpoint will only ever return one item, the latest updated savings.
    """
    serializer_class = SavingsNumberSerializer

    def list(self, request, *args, **kwargs):
        instance = SavingsNumber.objects.latest('updated')
        serializer = self.get_serializer(instance)
        return Response(serializer.data)


class AdoptionOpportunityRecordViewSet(viewsets.ViewSet):
    @action(methods=['get'], detail=True)
    def list(self, request):
        account_uuid = request.GET.get('account_uuid', False)
        # a user can have many adoption records - one for each book
        # 10/2024 - added new data that can be used on the form, will need coordination with the FE form
        # see https://github.com/openstax/openstax-cms/pull/1585
        queryset = AdoptionOpportunityRecord.objects.filter(account_uuid=account_uuid)
        book_list = []
        for record in queryset:
            book_list.append({"name": record.book_name , "students": str(record.students)})
        data = {"Books": book_list}

        return JsonResponse(data)
