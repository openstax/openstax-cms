import logging
import re
from datetime import timedelta
from urllib.parse import urlparse

from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import F, IntegerField, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from wagtail.contrib.redirects.middleware import get_redirect
from wagtail.contrib.redirects.models import Redirect

from .models import ShortLinkClicks

logger = logging.getLogger(__name__)

SHORT_LINK_PREFIXES = ('/l/', '/r/')
RECENT_DAYS = 90

NOT_A_PERSON = re.compile(
    r'bot|crawl|spider|slurp|preview|facebookexternalhit|slack|whatsapp|headless|python|curl'
    r'|wget|java/|go-http|okhttp|axios|node-fetch|scrapy|monitor|scan',
    re.IGNORECASE,
)


def is_click(request):
    agent = request.headers.get('User-Agent', '')
    return request.method == 'GET' and bool(agent) and not NOT_A_PERSON.search(agent)


def find_redirect(request):
    """The redirect RedirectMiddleware followed, which it doesn't pass on."""
    path = Redirect.normalise_path(request.get_full_path(), decode_unicode=False)
    return get_redirect(request, path) or get_redirect(request, urlparse(path).path)


def record_click(request):
    # A permanent redirect passes through the middleware twice when the address
    # has no trailing slash (CommonMiddlewareAppendSlashWithoutRedirect).
    if getattr(request, 'short_link_click_recorded', False) or not is_click(request):
        return
    request.short_link_click_recorded = True
    try:
        with transaction.atomic():
            redirect = find_redirect(request)
            if redirect:
                add_click(redirect)
    except DatabaseError:
        # The visitor still gets their redirect
        logger.exception('Could not count a click on %s', request.path)


def add_click(redirect):
    today = ShortLinkClicks.objects.filter(redirect=redirect, date=timezone.localdate())
    if today.update(count=F('count') + 1):
        return
    try:
        with transaction.atomic():
            ShortLinkClicks.objects.create(
                redirect=redirect, date=timezone.localdate(), count=1
            )
    except IntegrityError:
        # Another worker counted the day's first click in between
        today.update(count=F('count') + 1)


def recent_clicks():
    return ShortLinkClicks.objects.filter(
        redirect=OuterRef('pk'),
        count__gt=0,
        date__gt=timezone.localdate() - timedelta(days=RECENT_DAYS),
    )


def with_recent_clicks(redirects):
    total = recent_clicks().order_by().values('redirect').annotate(n=Sum('count')).values('n')
    return redirects.annotate(
        recent_clicks=Coalesce(Subquery(total, output_field=IntegerField()), 0)
    )
