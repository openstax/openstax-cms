from urllib.parse import parse_qsl, urlencode, urlsplit

from django.utils.cache import patch_cache_control
from wagtail.contrib.redirects.middleware import RedirectMiddleware

from .clicks import SHORT_LINK_PREFIXES, record_click


def add_utm_tags(location, request):
    """Carry the UTM tags on a short link over to an openstax.org page.

    The short link never loads a page, so GA and PostHog only see the
    destination. Other sites don't get our tags, and tags already in the
    destination win.
    """
    url = urlsplit(location)
    if url.netloc not in ('', 'openstax.org', 'www.openstax.org', request.get_host()):
        return location
    existing = {name for name, _ in parse_qsl(url.query, keep_blank_values=True)}
    tags = [
        (name, value) for name, value in request.GET.items()
        if name.startswith('utm_') and name not in existing
    ]
    if not tags:
        return location
    query = '&'.join(filter(None, [url.query, urlencode(tags)]))
    return url._replace(query=query).geturl()


class ShortLinkMiddleware(RedirectMiddleware):
    """Wagtail's redirects, with clicks counted and UTM tags kept for /l/ and /r/ links.

    no-cache makes a browser ask each time. It would otherwise keep a 301
    indefinitely, and we would miss its later clicks and it our edits.
    """

    def process_response(self, request, response):
        redirect = super().process_response(request, response)
        if redirect is not response and request.path.startswith(SHORT_LINK_PREFIXES):
            redirect['Location'] = add_utm_tags(redirect['Location'], request)
            patch_cache_control(redirect, no_cache=True)
            record_click(request)
        return redirect
