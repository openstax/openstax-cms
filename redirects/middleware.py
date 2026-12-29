from django.utils.cache import patch_cache_control
from wagtail.contrib.redirects.middleware import RedirectMiddleware

from .filters import SHORT_LINK_PREFIXES

BROWSER_SECONDS = 300
CLOUDFRONT_SECONDS = 31536000


class ShortLinkCacheMiddleware(RedirectMiddleware):
    """Wagtail's redirects, with /l/ and /r/ links cached.

    CloudFront can keep one for a year because saving a redirect invalidates it.
    Nothing can clear a browser, and it keeps a 301 with no lifetime indefinitely.
    """

    def process_response(self, request, response):
        redirect = super().process_response(request, response)
        if redirect is not response and request.path.startswith(SHORT_LINK_PREFIXES):
            patch_cache_control(
                redirect, public=True, max_age=BROWSER_SECONDS, s_maxage=CLOUDFRONT_SECONDS
            )
        return redirect
