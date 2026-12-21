import logging
import time

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, SESSION_KEY, logout
from django.contrib.auth.models import User

from . import sso

logger = logging.getLogger('oxauth')


class AccountsSessionMiddleware:
    """Keeps Accounts-backed admin sessions in step with the Accounts login and roles."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.session.get(BACKEND_SESSION_KEY) == sso.BACKEND_PATH:
            self.check(request)
        return self.get_response(request)

    def check(self, request):
        session_uuid = request.session.get(sso.SESSION_UUID_KEY)
        if not session_uuid or sso.read_sso_uuid(request) != session_uuid:
            logout(request)
            return

        now = time.time()
        if now - request.session.get(sso.SESSION_CHECKED_KEY, 0) < settings.ACCOUNTS_ROLE_RECHECK_SECONDS:
            return

        try:
            accounts_user = sso.fetch_accounts_user(sso.get_sso_cookie(request))
        except sso.AccountsUnavailable:
            logger.warning('Accounts did not respond to a role recheck; keeping the session', exc_info=True)
            request.session[sso.SESSION_CHECKED_KEY] = now
            return

        if accounts_user is None or str(accounts_user.get('uuid', '')).lower() != session_uuid:
            logout(request)
            return

        user = User.objects.filter(pk=request.session.get(SESSION_KEY),
                                   openstaxuserprofile__openstax_accounts_uuid=session_uuid).first()
        if user is None:
            logout(request)
            return
        sso.sync_permissions(user, sso.cms_roles(accounts_user))
        if not sso.admin_home(user):
            logout(request)
            return
        request.user = User.objects.get(pk=user.pk)
        request.session[sso.SESSION_CHECKED_KEY] = now
