import requests
from django.conf import settings
from openstax_accounts.functions import get_logged_in_user_uuid

ACCOUNTS_TIMEOUT_SECONDS = 5


class AccountsUnavailable(Exception):
    pass


def fetch_accounts_user(request):
    """Accounts' record of the SSO cookie's owner, or None if there is no valid session.

    Use this when a view needs more than the uuid, such as the account id, which the
    cookie doesn't carry. Forwards only the SSO cookie, so Accounts, not the client,
    vouches for who this is. Raises AccountsUnavailable when Accounts can't answer.
    """
    cookie_uuid = get_logged_in_user_uuid(request)
    if not cookie_uuid:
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
    if not isinstance(data, dict) or str(data.get('uuid', '')).lower() != str(cookie_uuid).lower():
        return None
    return data
