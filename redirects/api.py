from urllib.parse import urlsplit

from rest_framework.decorators import api_view
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from wagtail.contrib.redirects.middleware import get_redirect
from wagtail.contrib.redirects.models import Redirect


def points_to_itself(redirect, request):
    host = urlsplit(redirect.link).netloc
    return (
        host in ('', request.get_host())
        and Redirect.normalise_path(redirect.link) == redirect.old_path
    )


@api_view(['GET'])
def redirect_lookup(request):
    """Where the page at ?path= has moved to.

    CloudFront keeps a 200 from this API for a year but a 404 for seconds, so
    "no redirect" has to be a 404 for a new redirect to work right away.
    """
    path = request.query_params.get('path', '')
    if not path.startswith('/'):
        raise NotFound()

    redirect = get_redirect(request, Redirect.normalise_path(path, decode_unicode=False))
    if redirect is None or (redirect.redirect_page and not redirect.redirect_page.live):
        raise NotFound()
    if not redirect.link or points_to_itself(redirect, request):
        raise NotFound()

    return Response({'location': redirect.link})
