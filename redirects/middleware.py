from urllib.parse import parse_qsl, urlencode, urlsplit

from django.utils.cache import patch_cache_control
from wagtail.contrib.redirects.middleware import RedirectMiddleware

from .filters import SHORT_LINK_PREFIXES

BROWSER_SECONDS = 300
CLOUDFRONT_SECONDS = 31536000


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
    """Wagtail's redirects, with /l/ and /r/ links cached and their UTM tags kept.

    CloudFront can keep one for a year because saving a redirect invalidates it.
    Nothing can clear a browser, and it keeps a 301 with no lifetime indefinitely.
    """

    def process_response(self, request, response):
        redirect = super().process_response(request, response)
        if redirect is not response and request.path.startswith(SHORT_LINK_PREFIXES):
            redirect['Location'] = add_utm_tags(redirect['Location'], request)
            patch_cache_control(
                redirect, public=True, max_age=BROWSER_SECONDS, s_maxage=CLOUDFRONT_SECONDS
            )
        return redirect
