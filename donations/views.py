import os

from rest_framework import viewsets
from .models import ThankYouNote, DonationPopup, DonationLink, Fundraiser, SiteBanner
from .serializers import (ThankYouNoteSerializer, DonationPopupSerializer, DonationLinkSerializer,
                           FundraiserSerializer, SiteBannerSerializer)
from rest_framework.decorators import action
from django.db.models import Q
from django.utils import timezone
from django.http import JsonResponse

from openstax_accounts.functions import get_logged_in_user_uuid
from shared.analytics import browser_ids, capture as posthog_capture

# The thank-you note form lets people attach a photo or video. The extension
# decides what is accepted, not the content type the browser reports (HEIC often
# arrives as application/octet-stream), and it also decides what type the file
# is stored and served as: S3 keeps whatever content type the upload carries, so
# a client-supplied text/html on a file named photo.jpg would be served from the
# media domain as a page. SVG is left out on purpose, since it can carry script.
ATTACHMENT_TYPES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.gif': 'image/gif', '.webp': 'image/webp', '.heic': 'image/heic',
    '.heif': 'image/heif',
    '.mp4': 'video/mp4', '.mov': 'video/quicktime', '.m4v': 'video/x-m4v',
    '.webm': 'video/webm',
}
ATTACHMENT_MAX_BYTES = 100 * 1024 * 1024


def attachment_extension(upload):
    return os.path.splitext(upload.name)[1].lower()


def attachment_error(upload):
    """ Why `upload` can't be stored, or None if it can. """
    if attachment_extension(upload) not in ATTACHMENT_TYPES:
        return 'Attach a photo or a video (JPG, PNG, GIF, WEBP, HEIC, MP4, MOV, M4V or WEBM).'
    if upload.size > ATTACHMENT_MAX_BYTES:
        return 'The file is too large. The limit is {} MB.'.format(
            ATTACHMENT_MAX_BYTES // (1024 * 1024))
    return None


class ThankYouNoteViewSet(viewsets.ModelViewSet):
    serializer_class = ThankYouNoteSerializer

    @action(methods=['post'], detail=True)
    def post(self, request):
        thank_you_note = str(request.data.get('thank_you_note') or '').strip()
        if not thank_you_note:
            return JsonResponse(status=400, data={'thank_you_note': 'This field is required.'})

        # Checked before anything is saved, so a rejected file doesn't leave a
        # note behind with the attachment missing.
        attachment = request.FILES.get('attachment')
        if attachment:
            error = attachment_error(attachment)
            if error:
                return JsonResponse(status=400, data={'attachment': error})
            # Replace the type the client claimed with one derived from the
            # extension that was just validated.
            attachment.content_type = ATTACHMENT_TYPES[attachment_extension(attachment)]

        # 'institution' is the pre-2025 field name, still posted by stale cached SPA bundles
        institution = request.data.get('school') or request.data.get('institution', '')

        ty_note = ThankYouNote.objects.create(thank_you_note=thank_you_note,
                                              first_name=request.data.get('first_name', ''),
                                              last_name=request.data.get('last_name', ''),
                                              institution=institution,
                                              consent_to_share_or_contact=request.data.get('consent_to_share_or_contact', False),
                                              contact_email_address=request.data.get('contact_email_address', ''),
                                              source=request.data.get('source', ''),
                                              account_uuid=get_logged_in_user_uuid(request),
                                              attachment=attachment)

        # PostHog action 259398 (formerly fed by GTM Tag 2) matches this exact name;
        # any other spelling drops these notes off the dashboard tile silently.
        posthog_capture(
            'thankyou_note_submitted',
            account_uuid=ty_note.account_uuid,
            browser=browser_ids(request),
            properties={'form_type': 'donation_thank_you'},
        )

        return JsonResponse(status=201, data=ThankYouNoteSerializer(ty_note).data)


class DonationPopupViewSet(viewsets.ModelViewSet):
    serializer_class = DonationPopupSerializer
    queryset = DonationPopup.objects.all()
    http_method_names = ['get']


class DonationLinkViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = DonationLinkSerializer

    def get_queryset(self):
        return DonationLink.objects.filter(is_active=True)


class FundraiserViewSet(viewsets.ModelViewSet):
    serializer_class = FundraiserSerializer
    queryset = Fundraiser.objects.all()
    http_method_names = ['get']


class SiteBannerViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = SiteBannerSerializer

    def get_queryset(self):
        now = timezone.now()
        return SiteBanner.objects.filter(is_active=True).filter(
            Q(start_date__isnull=True) | Q(start_date__lte=now)
        ).filter(
            Q(end_date__isnull=True) | Q(end_date__gte=now)
        )