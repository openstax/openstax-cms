"""Server-side PostHog capture.

Fire-and-forget. A hard no-op unless ``settings.POSTHOG_API_KEY`` is set, so
local development and CI are unaffected. Never lets analytics break a request.
"""
import logging
import uuid
from contextlib import suppress

from django.conf import settings
from posthog import Posthog

logger = logging.getLogger(__name__)

_client = None
_client_key = None

MAX_DISTINCT_ID_LENGTH = 200
MAX_PAGE_PATH_LENGTH = 255


def _get_client():
    global _client, _client_key
    key = getattr(settings, 'POSTHOG_API_KEY', None)
    if not key:
        return None
    if _client is None or _client_key != key:
        _client = Posthog(
            key,
            host=getattr(settings, 'POSTHOG_HOST', 'https://z.openstax.org'),
            super_properties={
                'source': 'server',
                'environment': getattr(settings, 'ENVIRONMENT', None),
            },
        )
        _client_key = key
    return _client


def browser_ids(request):
    """Read the browser's PostHog IDs and page from a POST body.

    CloudFront strips cookies and headers on the API, so the browser sends them
    as form fields. The endpoint is public: anything invalid is dropped.
    """
    try:
        data = request.data
        found = {}

        distinct_id = data.get('posthog_distinct_id')
        if (isinstance(distinct_id, str) and distinct_id.strip()
                and len(distinct_id) <= MAX_DISTINCT_ID_LENGTH):
            found['distinct_id'] = distinct_id

        session_id = data.get('posthog_session_id')
        if isinstance(session_id, str):
            with suppress(ValueError):
                found['session_id'] = str(uuid.UUID(session_id))

        page_path = data.get('page_path')
        if (isinstance(page_path, str) and page_path.startswith('/')
                and len(page_path) <= MAX_PAGE_PATH_LENGTH):
            found['page_path'] = page_path

        return found
    except Exception:  # noqa: BLE001 — analytics must never break a request
        logger.exception('Could not read PostHog fields from the request')
        return {}


def capture(event, properties=None, *, account_uuid=None, browser=None):
    """Capture a server-side event.

    Identity, in order: the signed-in account UUID (identified, so the event
    joins the visitor's PostHog person and the Salesforce pipeline); the
    browser's distinct ID (no person profile); neither, and the SDK generates a
    personless ID. ``browser`` is the dict from ``browser_ids``.
    """
    client = _get_client()
    if client is None:
        return

    browser = browser or {}
    props = dict(properties or {})
    if browser.get('session_id'):
        props['$session_id'] = browser['session_id']
    if browser.get('page_path'):
        props['page_path'] = browser['page_path']

    kwargs = {'event': event, 'properties': props}
    if account_uuid:
        kwargs['distinct_id'] = str(account_uuid)
    elif browser.get('distinct_id'):
        kwargs['distinct_id'] = browser['distinct_id']
        kwargs['options'] = {'process_person_profile': False}

    try:
        client.capture(**kwargs)
    except Exception:  # noqa: BLE001 — analytics must never break a request
        logger.exception('PostHog capture failed for event %s', event)
