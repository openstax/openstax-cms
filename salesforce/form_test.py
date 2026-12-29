"""
Stand-in for Pardot and Zapier, on only where settings.FORM_TEST_RECEIVER is.

The website learns where to post each form from the CMS API, so that API publishes receiver_urls over
whatever is saved in the database. receive() records the post
(Django admin, "Form test submissions") and answers the way Pardot does.
"""
from urllib.parse import urlsplit

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_exempt
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .models import FormTestSubmission

# The keys the website reads form addresses from, and the form that posts to each
WEBVIEW_SETTINGS = {
    'renewalEndpoint': 'renewal',
    'gatedContentEndpoint': 'gated-content',
    # Not saved anywhere: osweb's own live address applies unless this overrides it
    'contactEndpoint': 'contact',
}
SALESFORCE_FORMS = {
    'adoption_form_posting_url': 'adoption',
    'interest_form_posting_url': 'interest',
    'tech_scout_form_posting_url': 'partner-info',
}
FORMS = {*WEBVIEW_SETTINGS.values(), *SALESFORCE_FORMS.values()}
# Anyone can post here, so cap what is kept
MAX_SUBMISSIONS = 500
MAX_FIELDS = 100
MAX_LENGTH = 5000


def receiver_urls(forms):
    """The receiver's address for each key in forms, or nothing where it is off."""
    if not settings.FORM_TEST_RECEIVER:
        return {}
    return {key: f"{settings.HOST_LINK}{reverse('form-test', args=[form])}" for key, form in forms.items()}


def _sent_fields(data):
    fields = {}
    for name in list(data)[:MAX_FIELDS]:
        # Postgres can't store a NUL in JSON
        values = [value.replace('\x00', '')[:MAX_LENGTH] for value in data.getlist(name)[:MAX_FIELDS]]
        fields[name.replace('\x00', '')[:MAX_LENGTH]] = values[0] if len(values) == 1 else values
    return fields


def _is_our_site(url):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
    except ValueError:
        return False
    if parts.scheme == 'https':
        return host == 'openstax.org' or host.endswith('.openstax.org')
    return parts.scheme == 'http' and host == 'localhost'


@csrf_exempt
@xframe_options_exempt  # osweb posts most of these forms into a hidden iframe
@never_cache
@require_http_methods(['GET', 'POST'])  # the gated content form submits with GET
def receive(request, form):
    if not settings.FORM_TEST_RECEIVER or form not in FORMS:
        raise Http404

    data = request.POST if request.method == 'POST' else request.GET
    fields = _sent_fields(data)
    FormTestSubmission.objects.create(form=form, fields=fields)
    oldest = FormTestSubmission.objects.order_by('-id').values('id')[MAX_SUBMISSIONS:]
    FormTestSubmission.objects.filter(id__in=oldest).delete()

    return_to = data.get('success_location', '')
    # Django matches hosts exactly, so _is_our_site decides the host. Django's check then
    # rejects URLs a browser reads differently, such as https://evil.com\@openstax.org
    if _is_our_site(return_to) and url_has_allowed_host_and_scheme(
        return_to, allowed_hosts={urlsplit(return_to).netloc}
    ):
        return HttpResponseRedirect(return_to)
    return HttpResponse(format_html(
        '<!doctype html><title>Test form received</title>'
        '<h1>Test {} form received</h1><p>Nothing was sent to Pardot, Zapier or Salesforce.</p><dl>{}</dl>',
        form, format_html_join('', '<dt>{}</dt><dd>{}</dd>', fields.items()),
    ))
