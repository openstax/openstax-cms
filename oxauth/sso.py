import logging
import uuid as uuid_lib

import requests
from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from oauthlib.oauth2 import OAuth2Error
from openstax_accounts.functions import decrypt_cookie, get_token

from .models import OpenStaxUserProfile

logger = logging.getLogger('oxauth')

BACKEND_PATH = 'oxauth.backends.AccountsBackend'
SESSION_UUID_KEY = 'oxauth_uuid'
SESSION_CHECKED_KEY = 'oxauth_checked_at'
ADMIN_ROLE = 'admin'
STAFF_ROLE = 'staff'
RESERVED_ROLES = {ADMIN_ROLE, STAFF_ROLE}
ACCOUNTS_TIMEOUT_SECONDS = 5
ACCOUNTS_SEARCH_TIMEOUT_SECONDS = 10


class AccountsUnavailable(Exception):
    pass


def accounts_url(path):
    return f"{settings.ACCOUNTS_URL.rstrip('/')}/{path.lstrip('/')}"


def get_sso_cookie(request):
    return request.COOKIES.get(settings.SSO_COOKIE_NAME)


def read_sso_uuid(request):
    """The uuid in the request's SSO cookie, or None if absent or undecryptable."""
    cookie = get_sso_cookie(request)
    if not cookie:
        return None
    try:
        payload = decrypt_cookie(cookie)
        return str(payload.user_uuid).lower() if payload else None
    except Exception:
        logger.warning('Could not read the SSO cookie', exc_info=True)
        return None


def fetch_accounts_user(sso_cookie_value):
    """Accounts' record of the cookie's owner; None if Accounts rejects the cookie."""
    try:
        response = requests.get(
            accounts_url('api/user'),
            headers={'Cookie': f'{settings.SSO_COOKIE_NAME}={sso_cookie_value}'},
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
    if not isinstance(data, dict):
        raise AccountsUnavailable('Accounts returned an unexpected body')
    return data


def search_accounts(query, token):
    """Accounts users matching a search such as 'uuid:<uuid>', using the CMS app's token."""
    response = requests.get(
        settings.USERS_QUERY.rstrip('?'),
        params={'q': query},
        headers={'Authorization': f'Bearer {token}'},
        timeout=ACCOUNTS_SEARCH_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json().get('items', [])


def find_account_by_uuid(account_uuid):
    """The Accounts user with this uuid, or None if there is none."""
    try:
        items = search_accounts(f'uuid:{account_uuid}', get_token()['access_token'])
    except (requests.RequestException, OAuth2Error, ValueError, KeyError) as exc:
        logger.warning('Could not look up Accounts uuid %s', account_uuid, exc_info=True)
        raise AccountsUnavailable(str(exc)) from exc
    wanted = str(account_uuid).lower()
    return next((item for item in items if str(item.get('uuid', '')).lower() == wanted), None)


def cms_roles(accounts_user):
    wanted = settings.ACCOUNTS_CMS_APP_NAME.strip().casefold()
    roles = []
    for app in accounts_user.get('applications') or []:
        if str(app.get('name', '')).strip().casefold() == wanted:
            roles.extend(str(r).strip() for r in app.get('roles') or [] if str(r).strip())
    return roles


def verified_emails(accounts_user):
    return [
        info['value'].strip()
        for info in accounts_user.get('contact_infos') or []
        if info.get('type') == 'EmailAddress' and info.get('is_verified') and info.get('value')
    ]


def _unique_username(base):
    base = base[:140]
    username, n = base, 1
    while User.objects.filter(username__iexact=username).exists():
        n += 1
        username = f'{base}-{n}'
    return username


def _linked_user(account_uuid, account_id):
    profile = (OpenStaxUserProfile.objects.select_related('user')
               .filter(openstax_accounts_uuid=account_uuid).first())
    if profile is None:
        return None
    if profile.openstax_accounts_id != account_id:
        profile.openstax_accounts_id = account_id
        profile.save(update_fields=['openstax_accounts_id'])
    return profile.user


@transaction.atomic
def resolve_user(accounts_user):
    """Find or create the CMS user for an Accounts user. Never matches on names."""
    account_uuid = uuid_lib.UUID(str(accounts_user['uuid']))
    account_id = accounts_user['id']

    user = _linked_user(account_uuid, account_id)
    if user:
        return user

    emails = verified_emails(accounts_user)
    candidates = {}
    for email in emails:
        for u in User.objects.filter(email__iexact=email, is_active=True,
                                     openstaxuserprofile__isnull=True):
            candidates[u.pk] = u

    try:
        with transaction.atomic():
            if len(candidates) == 1:
                user = next(iter(candidates.values()))
            else:
                if candidates:
                    logger.warning('Several CMS users share the email of Accounts user %s; creating a new user',
                                   account_uuid)
                email = emails[0] if emails else ''
                user = User(
                    username=_unique_username(email or f'accounts-{account_uuid}'),
                    email=email,
                    first_name=(accounts_user.get('first_name') or '')[:150],
                    last_name=(accounts_user.get('last_name') or '')[:150],
                )
                user.set_unusable_password()
                user.save()
            OpenStaxUserProfile.objects.create(
                user=user, openstax_accounts_id=account_id, openstax_accounts_uuid=account_uuid)
    except IntegrityError:
        # A concurrent first login for the same account linked it first.
        user = _linked_user(account_uuid, account_id)
        if user is None:
            raise
    return user


def sync_permissions(user, roles):
    """Set superuser, staff and groups from Accounts roles. Returns roles that matched no group."""
    lowered = {r.casefold() for r in roles}
    is_admin = ADMIN_ROLE in lowered
    user.is_superuser = is_admin
    user.is_staff = is_admin or STAFF_ROLE in lowered
    user.save(update_fields=['is_superuser', 'is_staff'])
    # The 2022 SSO login granted admins this directly; now only roles may let someone in.
    user.user_permissions.remove(*Permission.objects.filter(
        content_type__app_label='wagtailadmin', codename='access_admin'))

    groups = {g.name.casefold(): g for g in Group.objects.all()}
    matched = {}
    unmatched = []
    for role in roles:
        if role.casefold() in RESERVED_ROLES:
            continue
        group = groups.get(role.casefold())
        if group:
            matched[group.pk] = group
        else:
            unmatched.append(role)
    user.groups.set(matched.values())
    if unmatched:
        logger.info('Accounts roles without a matching CMS group for user %s: %s', user.pk, unmatched)
    return unmatched


def admin_home(user):
    """Where the user may go: the Wagtail admin, the Django admin for staff-only users, or None."""
    fresh = User.objects.get(pk=user.pk)
    if not fresh.is_active:
        return None
    if fresh.has_perm('wagtailadmin.access_admin'):
        return reverse('wagtailadmin_home')
    if fresh.is_staff:
        return reverse('admin:index')
    return None


def absolute_url(request, path):
    scheme = request.headers.get('X-Forwarded-Proto', request.scheme).split(',')[0].strip()
    return f'{scheme}://{request.get_host()}{path}'


def safe_next(request, value):
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}):
        return value
    return None
