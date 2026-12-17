import logging
import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, login
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from wagtail.admin.views.account import LogoutView as WagtailLogoutView

from . import sso
from .models import OpenStaxUserProfile

logger = logging.getLogger('oxauth')


def _page(request, template, status, **context):
    context['help_url'] = settings.ACCOUNTS_SSO_HELP_URL
    return render(request, template, context, status=status)


def _accounts_login_redirect(request, next_url):
    here = reverse('oxauth_login')
    if next_url:
        here += '?' + urlencode({'next': next_url})
    query = urlencode({'r': sso.absolute_url(request, here)})
    return HttpResponseRedirect(sso.accounts_url('login/') + '?' + query)


def login_view(request):
    if not settings.ACCOUNTS_SSO_LOGIN:
        raise Http404

    next_url = sso.safe_next(request, request.GET.get('next'))
    cookie = sso.get_sso_cookie(request)
    if not cookie:
        return _accounts_login_redirect(request, next_url)

    cookie_uuid = sso.read_sso_uuid(request)
    if not cookie_uuid:
        logger.error('SSO cookie present but could not be decrypted; check the SSO keys for this environment')
        return _page(request, 'oxauth/cookie_error.html', 400)

    try:
        accounts_user = sso.fetch_accounts_user(cookie)
    except sso.AccountsUnavailable:
        logger.warning('Accounts did not respond during login', exc_info=True)
        return _page(request, 'oxauth/unavailable.html', 503)
    if accounts_user is None:
        return _accounts_login_redirect(request, next_url)
    if str(accounts_user.get('uuid', '')).lower() != cookie_uuid:
        logger.error('SSO cookie uuid does not match the Accounts user record')
        return _page(request, 'oxauth/cookie_error.html', 400)

    display_name = ' '.join(filter(None, [accounts_user.get('first_name'), accounts_user.get('last_name')]))
    roles = sso.cms_roles(accounts_user)
    if not roles:
        profile = (OpenStaxUserProfile.objects.select_related('user')
                   .filter(openstax_accounts_uuid=accounts_user['uuid']).first())
        if profile:
            sso.sync_permissions(profile.user, [])
        return _page(request, 'oxauth/no_access.html', 403, display_name=display_name, unmatched_roles=[])

    user = sso.resolve_user(accounts_user)
    if not user.is_active:
        return _page(request, 'oxauth/no_access.html', 403, display_name=display_name, unmatched_roles=[])
    unmatched = sso.sync_permissions(user, roles)
    if not sso.can_access_admin(user):
        return _page(request, 'oxauth/no_access.html', 403,
                     display_name=display_name, unmatched_roles=unmatched)

    login(request, user, backend=sso.BACKEND_PATH)
    request.session[sso.SESSION_UUID_KEY] = cookie_uuid
    request.session[sso.SESSION_CHECKED_KEY] = time.time()
    return HttpResponseRedirect(next_url or reverse('wagtailadmin_home'))


class LogoutView(WagtailLogoutView):
    def dispatch(self, request, *args, **kwargs):
        via_accounts = request.session.get(BACKEND_SESSION_KEY) == sso.BACKEND_PATH
        response = super().dispatch(request, *args, **kwargs)
        if via_accounts and response.status_code in (301, 302):
            target = sso.absolute_url(request, reverse('wagtailadmin_login'))
            response['Location'] = sso.accounts_url('logout/') + '?' + urlencode({'r': target})
        return response
