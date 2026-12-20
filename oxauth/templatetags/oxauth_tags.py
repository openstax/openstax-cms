from django import template
from django.conf import settings

from oxauth.models import OpenStaxUserProfile
from oxauth.sso import accounts_url

register = template.Library()


@register.simple_tag
def sso_login_enabled():
    return settings.ACCOUNTS_SSO_LOGIN


@register.simple_tag
def sso_help_url():
    return settings.ACCOUNTS_SSO_HELP_URL


def _accounts_context(**extra):
    return {
        'enabled': settings.ACCOUNTS_SSO_LOGIN,
        'app_name': settings.ACCOUNTS_CMS_APP_NAME,
        'recheck_minutes': max(1, settings.ACCOUNTS_ROLE_RECHECK_SECONDS // 60),
        **extra,
    }


@register.inclusion_tag('oxauth/includes/user_roles_notice.html')
def accounts_user_roles_notice(user):
    profile = OpenStaxUserProfile.objects.filter(user=user).first() if user and user.pk else None
    if profile:
        accounts_admin_url = accounts_url(f'admin/users/{profile.openstax_accounts_id}/edit')
    else:
        accounts_admin_url = accounts_url('admin/users')
    return _accounts_context(
        user=user, creating=not (user and user.pk), linked=profile is not None,
        accounts_admin_url=accounts_admin_url)


@register.inclusion_tag('oxauth/includes/group_notice.html')
def accounts_group_notice(group):
    return _accounts_context(group=group if group and group.pk else None)
