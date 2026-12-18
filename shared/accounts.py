import logging

import requests
from django.conf import settings
from openstax_accounts.functions import decrypt_cookie

logger = logging.getLogger(__name__)

ACCOUNTS_TIMEOUT_SECONDS = 5


class AccountsUnavailable(Exception):
    pass


def read_sso_uuid(request):
    """The uuid in the request's SSO cookie, or None if absent or undecryptable.

    The cookie carries only name and uuid, never the account id.
    """
    cookie = request.COOKIES.get(settings.SSO_COOKIE_NAME)
    if not cookie:
        return None
    try:
        payload = decrypt_cookie(cookie)
        return str(payload.user_uuid).lower() if payload else None
    except Exception:
        logger.warning('Could not read the SSO cookie', exc_info=True)
        return None


def fetch_accounts_user(request):
    """Accounts' record of the SSO cookie's owner, or None if there is no valid session.

    Forwards only the SSO cookie, so Accounts, not the client, vouches for who this is.
    Raises AccountsUnavailable when Accounts can't answer.
    """
    cookie_uuid = read_sso_uuid(request)
    if cookie_uuid is None:
        return None
    try:
        response = requests.get(
            f"{settings.ACCOUNTS_URL.rstrip('/')}/api/user",
            headers={'Cookie': f'{settings.SSO_COOKIE_NAME}={request.COOKIES[settings.SSO_COOKIE_NAME]}'},
            timeout=ACCOUNTS_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise AccountsUnavailable(str(exc)) from exc
    if response.status_code in (401, 403):
        return None
    if response.status_code != 200:
        raise AccountsUnavailable(f'Accounts returned {response.status_code}')
    try:
        data = response.json()
    except ValueError as exc:
        raise AccountsUnavailable('Accounts returned invalid JSON') from exc
    if not isinstance(data, dict) or str(data.get('uuid', '')).lower() != cookie_uuid:
        return None
    return data
